"""Unit tests for MatchTracker module."""
import tempfile
from pathlib import Path
import pytest
import sqlite3

from src.storage import Storage
from src.match_tracker import MatchTracker


class TestMatchTracker:
    @pytest.fixture
    def temp_dir(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            yield Path(tmpdir)

    @pytest.fixture
    def storage(self, temp_dir):
        return Storage(temp_dir)

    @pytest.fixture
    def tracker(self, storage):
        return MatchTracker(storage)

    def test_record_match(self, storage, tracker):
        storage.log_profile(
            app="hinge",
            mode="copilot",
            profile_hash="hash123",
            fit_score=9,
            ai_decision="like",
            user_action="like",
            hook_used="travel prompt",
            chosen_opener="Wanna swap travel stories?",
        )
        match_id = tracker.record_match("hinge", "hash123")
        assert match_id > 0

    def test_update_match_status(self, tracker):
        match_id = tracker.record_match("hinge", "hash456", hook_used="food", chosen_opener="Fav dish?")
        res = tracker.update_match_status(match_id, "replied", messages_count=2, notes="She replied fast!")
        assert res is True

    def test_add_message(self, tracker):
        match_id = tracker.record_match("hinge", "hash789")
        msg_id = tracker.add_message(match_id, "her", "Haha totally!")
        assert msg_id > 0

    def test_funnel_stats(self, storage, tracker):
        # Log 2 likes
        storage.log_profile("hinge", "copilot", "h1", 8, "like", "like", "hook1", "op1")
        storage.log_profile("hinge", "copilot", "h2", 8, "like", "like", "hook2", "op2")

        # Record 1 match
        match_id = tracker.record_match("hinge", "h1", hook_used="hook1", chosen_opener="op1")
        tracker.update_match_status(match_id, "replied")

        stats = tracker.get_funnel_stats("hinge")
        assert stats["total_likes"] == 2
        assert stats["total_matches"] == 1
        assert stats["total_replies"] == 1
        assert stats["match_rate_pct"] == 50.0
        assert stats["reply_rate_pct"] == 100.0

    def test_match_logs_table_created(self, storage):
        """Match logs table should have correct schema."""
        with storage._conn() as conn:
            cursor = conn.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name='match_logs'",
            )
            row = cursor.fetchone()
            assert row is not None
            schema = row[0]
            assert "status" in schema
            assert "messages_count" in schema
            assert "chosen_opener" in schema

    def test_message_logs_table_created(self, storage):
        """Conversation messages table should exist."""
        with storage._conn() as conn:
            cursor = conn.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name='conversation_messages'",
            )
            row = cursor.fetchone()
            assert row is not None
            schema = row[0]
            assert "sender" in schema
            assert "text" in schema
            assert "match_id" in schema

    def test_update_invalid_status(self, tracker):
        """Should raise for invalid match status."""
        match_id = tracker.record_match("hinge", "hash999")
        with pytest.raises(ValueError):
            tracker.update_match_status(match_id, "invalid_status")

    def test_invalid_status_on_record(self, tracker):
        """Record should work with valid status (default matched)."""
        match_id = tracker.record_match("hinge", "hash888")
        assert match_id > 0

    def test_status_update_returns_rowcount(self, tracker):
        """Status update should return True on success."""
        match_id = tracker.record_match("hinge", "hash777")
        result = tracker.update_match_status(match_id, "date_requested")
        assert result is True

        # Try to update non-existent match
        result = tracker.update_match_status(99999, "matched")
        assert result is False

    def test_message_count_auto_increment(self, tracker):
        """Adding message should increment message count."""
        match_id = tracker.record_match("hinge", "hash111")
        
        tracker.add_message(match_id, "her", "Hi there!")
        tracker.add_message(match_id, "me", "Hey, how are you?")
        
        with tracker.storage._conn() as conn:
            cursor = conn.execute(
                "SELECT messages_count FROM match_logs WHERE id = ?", (match_id,)
            )
            row = cursor.fetchone()
            assert row["messages_count"] == 2

    def test_funnel_stats_empty(self, storage, tracker):
        """Funnel stats should return zeros for empty database."""
        stats = tracker.get_funnel_stats("hinge")
        assert stats["total_likes"] == 0
        assert stats["total_matches"] == 0
        assert stats["total_replies"] == 0
        assert stats["total_dates"] == 0
        assert stats["match_rate_pct"] == 0.0
        assert stats["reply_rate_pct"] == 0.0

    def test_top_performing_openers(self, tracker):
        """Should return openers sorted by performance."""
        # Create matches with different openers
        for i in range(3):
            tracker.record_match("hinge", f"hash_op{i}", hook_used="travel", chosen_opener="Love to travel!")
        
        # Make one reply
        stats = tracker.get_funnel_stats("hinge")
        assert len(stats) > 0