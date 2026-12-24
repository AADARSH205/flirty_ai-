"""Match outcome tracking and funnel performance analytics module."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, List, Optional

from .storage import Storage


@dataclass
class MatchLog:
    id: Optional[int]
    timestamp: str
    app: str
    profile_hash: str
    status: str  # 'matched', 'replied', 'date_requested', 'date_scheduled', 'ghosted', 'unmatched'
    messages_count: int
    hook_used: str
    chosen_opener: str
    notes: str
    updated_at: str


class MatchTracker:
    """Tracks match outcomes and computes conversion funnel analytics."""

    VALID_STATUSES = {
        "matched",
        "replied",
        "date_requested",
        "date_scheduled",
        "ghosted",
        "unmatched",
    }

    def __init__(self, storage: Storage):
        self.storage = storage

    def record_match(
        self,
        app: str,
        profile_hash: str,
        hook_used: str = "",
        chosen_opener: str = "",
        notes: str = "",
    ) -> int:
        """Record a new match outcome in database."""
        now = datetime.now().isoformat()

        # Try looking up hook and opener from profile_logs if not provided
        if not hook_used or not chosen_opener:
            with self.storage._conn() as conn:
                row = conn.execute(
                    "SELECT hook_used, chosen_opener FROM profile_logs WHERE profile_hash = ? ORDER BY id DESC LIMIT 1",
                    (profile_hash,),
                ).fetchone()
                if row:
                    hook_used = hook_used or (row["hook_used"] or "")
                    chosen_opener = chosen_opener or (row["chosen_opener"] or "")

        with self.storage._conn() as conn:
            cursor = conn.execute(
                """
                INSERT INTO match_logs
                (timestamp, app, profile_hash, status, messages_count, hook_used, chosen_opener, notes, updated_at)
                VALUES (?, ?, ?, 'matched', 0, ?, ?, ?, ?)
            """,
                (now, app, profile_hash, hook_used, chosen_opener, notes, now),
            )
            conn.commit()
            return cursor.lastrowid

    def update_match_status(
        self,
        match_id: int,
        status: str,
        messages_count: Optional[int] = None,
        notes: Optional[str] = None,
    ) -> bool:
        """Update match status and message counts."""
        if status not in self.VALID_STATUSES:
            raise ValueError(f"Invalid status: {status}. Must be one of {self.VALID_STATUSES}")

        now = datetime.now().isoformat()
        with self.storage._conn() as conn:
            updates = ["status = ?", "updated_at = ?"]
            params: List[Any] = [status, now]

            if messages_count is not None:
                updates.append("messages_count = ?")
                params.append(messages_count)

            if notes is not None:
                updates.append("notes = ?")
                params.append(notes)

            params.append(match_id)
            query = f"UPDATE match_logs SET {', '.join(updates)} WHERE id = ?"
            cursor = conn.execute(query, params)
            conn.commit()
            return cursor.rowcount > 0

    def add_message(self, match_id: int, sender: str, text: str) -> int:
        """Log a message in a conversation and auto-increment message count."""
        now = datetime.now().isoformat()
        with self.storage._conn() as conn:
            cursor = conn.execute(
                """
                INSERT INTO conversation_messages (match_id, timestamp, sender, text)
                VALUES (?, ?, ?, ?)
            """,
                (match_id, now, sender, text),
            )
            conn.execute(
                """
                UPDATE match_logs 
                SET messages_count = messages_count + 1, updated_at = ?
                WHERE id = ?
            """,
                (now, match_id),
            )
            conn.commit()
            return cursor.lastrowid

    def get_funnel_stats(self, app: Optional[str] = None) -> Dict[str, Any]:
        """Compute complete conversion funnel metrics."""
        with self.storage._conn() as conn:
            app_filter = "WHERE app = ?" if app else ""
            params = (app,) if app else ()

            # Total likes
            likes_query = f"SELECT COUNT(*) FROM profile_logs {app_filter + (' AND' if app_filter else 'WHERE')} user_action = 'like'"
            total_likes = conn.execute(likes_query, params).fetchone()[0]

            # Matches
            matches_query = f"SELECT COUNT(*) FROM match_logs {app_filter}"
            total_matches = conn.execute(matches_query, params).fetchone()[0]

            # Replies
            replies_query = f"SELECT COUNT(*) FROM match_logs {app_filter + (' AND' if app_filter else 'WHERE')} status IN ('replied', 'date_requested', 'date_scheduled')"
            total_replies = conn.execute(replies_query, params).fetchone()[0]

            # Dates
            dates_query = f"SELECT COUNT(*) FROM match_logs {app_filter + (' AND' if app_filter else 'WHERE')} status IN ('date_requested', 'date_scheduled')"
            total_dates = conn.execute(dates_query, params).fetchone()[0]

            match_rate = (total_matches / total_likes * 100.0) if total_likes > 0 else 0.0
            reply_rate = (total_replies / total_matches * 100.0) if total_matches > 0 else 0.0
            date_rate = (total_dates / total_replies * 100.0) if total_replies > 0 else 0.0

            return {
                "total_likes": total_likes,
                "total_matches": total_matches,
                "total_replies": total_replies,
                "total_dates": total_dates,
                "match_rate_pct": round(match_rate, 2),
                "reply_rate_pct": round(reply_rate, 2),
                "date_conversion_rate_pct": round(date_rate, 2),
            }

    def get_top_performing_openers(self, limit: int = 5) -> List[Dict[str, Any]]:
        """Get openers sorted by match and reply conversion rates."""
        with self.storage._conn() as conn:
            cursor = conn.execute(
                """
                SELECT 
                    chosen_opener,
                    COUNT(*) as matches_count,
                    SUM(CASE WHEN status IN ('replied', 'date_requested', 'date_scheduled') THEN 1 ELSE 0 END) as replies_count
                FROM match_logs
                WHERE chosen_opener IS NOT NULL AND chosen_opener != ''
                GROUP BY chosen_opener
                ORDER BY matches_count DESC, replies_count DESC
                LIMIT ?
            """,
                (limit,),
            )
            return [dict(row) for row in cursor.fetchall()]
