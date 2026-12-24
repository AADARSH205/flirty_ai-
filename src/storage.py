"""SQLite storage for profile history, deduplication, and stats."""
from __future__ import annotations

import json
import sqlite3
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, date
from pathlib import Path
from typing import Any, Optional, Union

from rich.console import Console
from rich.table import Table


@dataclass
class ProfileLog:
    id: Optional[int]
    timestamp: str
    app: str
    mode: str
    profile_hash: str
    fit_score: int
    ai_decision: str
    user_action: str
    hook_used: str
    chosen_opener: str
    latency_ms: int
    raw_text_json: str


class Storage:
    """Manages SQLite database for profile logs and statistics."""

    def __init__(self, data_dir: Union[str, Path]):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.data_dir / "history.db"
        self._init_db()

    def _init_db(self) -> None:
        """Initialize database schema."""
        with self._conn() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS profile_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    app TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    profile_hash TEXT NOT NULL,
                    fit_score INTEGER NOT NULL,
                    ai_decision TEXT NOT NULL,
                    user_action TEXT NOT NULL,
                    hook_used TEXT,
                    chosen_opener TEXT,
                    latency_ms INTEGER,
                    raw_text_json TEXT
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS match_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    app TEXT NOT NULL,
                    profile_hash TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'matched',
                    messages_count INTEGER NOT NULL DEFAULT 0,
                    hook_used TEXT,
                    chosen_opener TEXT,
                    notes TEXT,
                    updated_at TEXT NOT NULL
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS conversation_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    match_id INTEGER NOT NULL,
                    timestamp TEXT NOT NULL,
                    sender TEXT NOT NULL,
                    text TEXT NOT NULL,
                    FOREIGN KEY (match_id) REFERENCES match_logs(id)
                )
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_profile_hash ON profile_logs(profile_hash)
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_timestamp ON profile_logs(timestamp)
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_app_date ON profile_logs(app, date(timestamp))
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_match_profile_hash ON match_logs(profile_hash)
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_match_status ON match_logs(status)
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS ab_test_results (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    test_name TEXT NOT NULL,
                    variant_name TEXT NOT NULL,
                    profile_hash TEXT NOT NULL,
                    opener_used TEXT,
                    user_action TEXT,
                    latency_ms INTEGER,
                    hook_used TEXT,
                    timestamp TEXT NOT NULL,
                    fit_score INTEGER,
                    ai_decision TEXT,
                    success INTEGER DEFAULT 0
                )
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_ab_test_name ON ab_test_results(test_name)
            """)
            conn.commit()

    @contextmanager
    def _conn(self):
        """Get database connection."""
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    def has_seen_profile(self, profile_hash: str) -> bool:
        """Check if profile was already processed (only counts actual likes/passes, not dry_run/skip/failed)."""
        with self._conn() as conn:
            cursor = conn.execute(
                "SELECT 1 FROM profile_logs WHERE profile_hash = ? AND user_action IN ('like', 'pass') LIMIT 1",
                (profile_hash,)
            )
            return cursor.fetchone() is not None

    def get_today_action_count(self, app: str) -> int:
        """Get count of actions taken today for app."""
        today = date.today().isoformat()
        with self._conn() as conn:
            cursor = conn.execute(
                "SELECT COUNT(*) FROM profile_logs WHERE app = ? AND date(timestamp) = ? AND user_action IN ('like', 'pass')",
                (app, today)
            )
            return cursor.fetchone()[0]

    def log_profile(
        self,
        app: str,
        mode: str,
        profile_hash: str,
        fit_score: int,
        ai_decision: str,
        user_action: str,
        hook_used: str = "",
        chosen_opener: str = "",
        latency_ms: int = 0,
        raw_texts: list[str] = None,
    ) -> int:
        """Log a profile interaction."""
        timestamp = datetime.now().isoformat()
        raw_text_json = json.dumps(raw_texts or [])

        with self._conn() as conn:
            cursor = conn.execute("""
                INSERT INTO profile_logs
                (timestamp, app, mode, profile_hash, fit_score, ai_decision, user_action,
                 hook_used, chosen_opener, latency_ms, raw_text_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (timestamp, app, mode, profile_hash, fit_score, ai_decision, user_action,
                  hook_used, chosen_opener, latency_ms, raw_text_json))
            conn.commit()
            return cursor.lastrowid

    def reset(self) -> int:
        """Delete every logged profile/match/message/ab-test row.

        Returns the number of profile log rows removed. Schema and indices are
        kept, so the database stays usable immediately after a reset.
        """
        with self._conn() as conn:
            cursor = conn.execute("DELETE FROM profile_logs")
            removed = cursor.rowcount
            conn.execute("DELETE FROM match_logs")
            conn.execute("DELETE FROM conversation_messages")
            conn.execute("DELETE FROM ab_test_results")
            conn.commit()
            return removed

    def render_stats(self) -> None:
        """Display statistics summary with match tracking funnel."""
        console = Console()

        with self._conn() as conn:
            # Overall stats
            cursor = conn.execute("""
                SELECT
                    COUNT(*) as total,
                    SUM(CASE WHEN user_action = 'like' THEN 1 ELSE 0 END) as likes,
                    SUM(CASE WHEN user_action = 'pass' THEN 1 ELSE 0 END) as passes,
                    SUM(CASE WHEN user_action = 'skip' THEN 1 ELSE 0 END) as skips,
                    AVG(fit_score) as avg_score
                FROM profile_logs
            """)
            overall = cursor.fetchone()

            # Match funnel stats
            cursor = conn.execute("""
                SELECT
                    COUNT(*) as total_matches,
                    SUM(CASE WHEN status IN ('replied', 'date_requested', 'date_scheduled') THEN 1 ELSE 0 END) as replies,
                    SUM(CASE WHEN status IN ('date_requested', 'date_scheduled') THEN 1 ELSE 0 END) as dates
                FROM match_logs
            """)
            matches = cursor.fetchone()

            # Today stats
            today = date.today().isoformat()
            cursor = conn.execute("""
                SELECT
                    COUNT(*) as total,
                    SUM(CASE WHEN user_action = 'like' THEN 1 ELSE 0 END) as likes,
                    SUM(CASE WHEN user_action = 'pass' THEN 1 ELSE 0 END) as passes,
                    app
                FROM profile_logs
                WHERE date(timestamp) = ?
                GROUP BY app
            """, (today,))
            today_stats = cursor.fetchall()

            # By app
            cursor = conn.execute("""
                SELECT
                    app,
                    COUNT(*) as total,
                    SUM(CASE WHEN user_action = 'like' THEN 1 ELSE 0 END) as likes,
                    SUM(CASE WHEN user_action = 'pass' THEN 1 ELSE 0 END) as passes,
                    AVG(fit_score) as avg_score
                FROM profile_logs
                GROUP BY app
            """)
            by_app = cursor.fetchall()

            # Top performing openers
            cursor = conn.execute("""
                SELECT 
                    chosen_opener,
                    COUNT(*) as match_count,
                    SUM(CASE WHEN status IN ('replied', 'date_requested', 'date_scheduled') THEN 1 ELSE 0 END) as reply_count
                FROM match_logs
                WHERE chosen_opener IS NOT NULL AND chosen_opener != ''
                GROUP BY chosen_opener
                ORDER BY match_count DESC, reply_count DESC
                LIMIT 5
            """)
            top_openers = cursor.fetchall()

            # Recent activity (last 10)
            cursor = conn.execute("""
                SELECT timestamp, app, mode, fit_score, ai_decision, user_action, hook_used
                FROM profile_logs
                ORDER BY timestamp DESC
                LIMIT 10
            """)
            recent = cursor.fetchall()

        # Overall table
        table = Table(title="📊 Overall Statistics", show_header=True, header_style="bold magenta")
        table.add_column("Metric", style="cyan")
        table.add_column("Value", style="green")
        table.add_row("Total Profiles", str(overall["total"] or 0))
        table.add_row("Likes", str(overall["likes"] or 0))
        table.add_row("Passes", str(overall["passes"] or 0))
        table.add_row("Skips", str(overall["skips"] or 0))
        table.add_row("Avg Fit Score", f"{overall['avg_score']:.1f}" if overall["avg_score"] else "N/A")
        console.print(table)

        # Match funnel table
        if matches:
            total_likes = overall["likes"] or 0
            total_matches = matches["total_matches"] or 0
            total_replies = matches["replies"] or 0
            total_dates = matches["dates"] or 0
            
            match_rate = (total_matches / total_likes * 100) if total_likes > 0 else 0
            reply_rate = (total_replies / total_matches * 100) if total_matches > 0 else 0
            date_rate = (total_dates / total_replies * 100) if total_replies > 0 else 0

            funnel = Table(title="💘 Match Funnel", show_header=True, header_style="bold red")
            funnel.add_column("Stage", style="cyan")
            funnel.add_column("Count", style="green")
            funnel.add_column("Conversion %", style="yellow")
            funnel.add_row("Likes Sent", str(total_likes), "100%")
            funnel.add_row("Matches", str(total_matches), f"{match_rate:.1f}%")
            funnel.add_row("Replies", str(total_replies), f"{reply_rate:.1f}%")
            funnel.add_row("Dates", str(total_dates), f"{date_rate:.1f}%")
            console.print(funnel)

        # Today table
        if today_stats:
            table = Table(title=f"📅 Today ({today})", show_header=True, header_style="bold blue")
            table.add_column("App", style="cyan")
            table.add_column("Total", style="white")
            table.add_column("Likes", style="green")
            table.add_column("Passes", style="red")
            for row in today_stats:
                table.add_row(row["app"], str(row["total"]), str(row["likes"]), str(row["passes"]))
            console.print(table)

        # By app table
        if by_app:
            table = Table(title="📱 By App", show_header=True, header_style="bold yellow")
            table.add_column("App", style="cyan")
            table.add_column("Total", style="white")
            table.add_column("Likes", style="green")
            table.add_column("Passes", style="red")
            table.add_column("Avg Score", style="magenta")
            for row in by_app:
                table.add_row(
                    row["app"],
                    str(row["total"]),
                    str(row["likes"]),
                    str(row["passes"]),
                    f"{row['avg_score']:.1f}" if row["avg_score"] else "N/A"
                )
            console.print(table)

        # Top openers table
        if top_openers:
            table = Table(title="🏆 Top Performing Openers", show_header=True, header_style="bold cyan")
            table.add_column("Opener", style="white", max_width=35)
            table.add_column("Matches", style="green")
            table.add_column("Replies", style="magenta")
            for row in top_openers:
                opener = row["chosen_opener"]
                if len(opener) > 32:
                    opener = opener[:29] + "..."
                table.add_row(
                    opener,
                    str(row["match_count"] or 0),
                    str(row["reply_count"] or 0)
                )
            console.print(table)

        # Recent activity
        if recent:
            table = Table(title="🕐 Recent Activity (Last 10)", show_header=True, header_style="bold green")
            table.add_column("Time", style="dim")
            table.add_column("App", style="cyan")
            table.add_column("Mode", style="blue")
            table.add_column("Score", style="magenta")
            table.add_column("AI", style="yellow")
            table.add_column("Action", style="green")
            table.add_column("Hook", style="white", max_width=40)
            for row in recent:
                dt = datetime.fromisoformat(row["timestamp"]).strftime("%m/%d %H:%M")
                table.add_row(
                    dt, row["app"], row["mode"], str(row["fit_score"]),
                    row["ai_decision"], row["user_action"],
                    row["hook_used"][:38] + ".." if len(row["hook_used"]) > 40 else row["hook_used"]
                )
            console.print(table)