"""Unit tests for storage module."""
import pytest
import tempfile
import sqlite3
from pathlib import Path
from datetime import datetime, date
import sys
sys.path.insert(0, str(Path(__file__).parent.parent.parent / "src"))

from src.storage import Storage, ProfileLog


class TestStorage:
    """Test Storage class."""

    @pytest.fixture
    def temp_dir(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            yield Path(tmpdir)

    @pytest.fixture
    def storage(self, temp_dir):
        return Storage(temp_dir)

    def test_database_created(self, storage, temp_dir):
        """Database file should be created."""
        db_path = temp_dir / "history.db"
        assert db_path.exists()

    def test_table_created(self, storage):
        """Profile logs table should exist with correct schema."""
        with storage._conn() as conn:
            cursor = conn.execute("""
                SELECT sql FROM sqlite_master 
                WHERE type='table' AND name='profile_logs'
            """)
            row = cursor.fetchone()
            assert row is not None
            schema = row[0]
            assert "timestamp" in schema
            assert "profile_hash" in schema
            assert "user_action" in schema

    def test_indexes_created(self, storage):
        """Indexes should be created."""
        with storage._conn() as conn:
            cursor = conn.execute("""
                SELECT name FROM sqlite_master 
                WHERE type='index' AND tbl_name='profile_logs'
            """)
            indexes = [row[0] for row in cursor.fetchall()]
            assert "idx_profile_hash" in indexes
            assert "idx_timestamp" in indexes
            assert "idx_app_date" in indexes

    def test_log_profile_returns_id(self, storage):
        """log_profile should return row ID."""
        row_id = storage.log_profile(
            app="hinge",
            mode="copilot",
            profile_hash="abc123",
            fit_score=8,
            ai_decision="like",
            user_action="like",
            hook_used="travel",
            chosen_opener="Great opener",
            latency_ms=1500,
            raw_texts=["text1", "text2"]
        )
        
        assert isinstance(row_id, int)
        assert row_id > 0

    def test_has_seen_profile_counts_only_like_pass(self, storage):
        """has_seen_profile should only count like/pass actions."""
        # Log dry_run and skip - should NOT be seen
        storage.log_profile("hinge", "copilot", "hash_dry", 8, "like", "dry_run", "hook", "", 100, ["text"])
        storage.log_profile("hinge", "copilot", "hash_skip", 3, "pass", "skip", "hook", "", 100, ["text"])
        
        assert storage.has_seen_profile("hash_dry") is False
        assert storage.has_seen_profile("hash_skip") is False
        
        # Log actual like - should be seen
        storage.log_profile("hinge", "copilot", "hash_real", 8, "like", "like", "hook", "opener", 100, ["text"])
        
        assert storage.has_seen_profile("hash_real") is True

    def test_get_today_action_count_only_like_pass(self, storage):
        """get_today_action_count should only count like/pass."""
        today = date.today().isoformat()
        
        # Log various actions
        storage.log_profile("hinge", "copilot", "h1", 8, "like", "like", "hook", "opener", 100, ["text"])
        storage.log_profile("hinge", "copilot", "h2", 3, "pass", "pass", "hook", "", 100, ["text"])
        storage.log_profile("hinge", "copilot", "h3", 5, "like", "skip", "hook", "", 100, ["text"])
        storage.log_profile("hinge", "copilot", "h4", 5, "like", "dry_run", "hook", "", 100, ["text"])
        storage.log_profile("hinge", "copilot", "h5", 5, "like", "failed", "hook", "", 100, ["text"])
        
        count = storage.get_today_action_count("hinge")
        assert count == 2  # Only like + pass

    def test_different_apps_separate_counts(self, storage):
        """Daily limit should be per app."""
        storage.log_profile("hinge", "copilot", "h1", 8, "like", "like", "hook", "opener", 100, ["text"])
        storage.log_profile("hinge", "copilot", "h2", 3, "pass", "pass", "hook", "", 100, ["text"])
        storage.log_profile("bumble", "copilot", "b1", 8, "like", "like", "hook", "opener", 100, ["text"])
        
        assert storage.get_today_action_count("hinge") == 2
        assert storage.get_today_action_count("bumble") == 1

    def test_log_stores_raw_texts_as_json(self, storage):
        """Raw texts should be stored as JSON."""
        texts = ["Prompt 1", "Answer 1", "Prompt 2", "Answer 2"]
        
        storage.log_profile(
            "hinge", "copilot", "hash1", 8, "like", "like",
            "hook", "opener", 100, texts
        )
        
        with storage._conn() as conn:
            cursor = conn.execute(
                "SELECT raw_text_json FROM profile_logs WHERE profile_hash = ?",
                ("hash1",)
            )
            row = cursor.fetchone()
            import json
            stored = json.loads(row[0])
            assert stored == texts

    def test_render_stats_no_error(self, storage, capsys):
        """render_stats should not raise even with empty database."""
        storage.render_stats()
        # Just verify it runs without error
        captured = capsys.readouterr()
        assert "Overall Statistics" in captured.out

    def test_render_stats_shows_data(self, storage, capsys):
        """render_stats should show data when present."""
        storage.log_profile("hinge", "copilot", "h1", 8, "like", "like", "hook", "opener", 100, ["text"])
        storage.log_profile("hinge", "copilot", "h2", 3, "pass", "pass", "hook", "", 100, ["text"])
        
        storage.render_stats()
        captured = capsys.readouterr()
        assert "Total Profiles" in captured.out
        assert "2" in captured.out  # Total count
        assert "Likes" in captured.out
        assert "Passes" in captured.out
    
    def test_render_stats_shows_match_funnel(self, storage, capsys):
        """render_stats should show match funnel when match data exists."""
        from src.match_tracker import MatchTracker
        
        storage.log_profile("hinge", "copilot", "h1", 8, "like", "like", "travel hook", "Love to travel!", 100, ["text"])
        
        tracker = MatchTracker(storage)
        match_id = tracker.record_match("hinge", "h1", hook_used="travel hook", chosen_opener="Love to travel!")
        tracker.update_match_status(match_id, "replied")
        
        storage.render_stats()
        captured = capsys.readouterr()
        assert "Match Funnel" in captured.out

    def test_timestamp_format(self, storage):
        """Timestamp should be ISO format."""
        storage.log_profile("hinge", "copilot", "h1", 8, "like", "like", "hook", "opener", 100, ["text"])
        
        with storage._conn() as conn:
            cursor = conn.execute("SELECT timestamp FROM profile_logs WHERE profile_hash = ?", ("h1",))
            row = cursor.fetchone()
            timestamp = row[0]
            
            # Should be valid ISO format
            dt = datetime.fromisoformat(timestamp)
            assert isinstance(dt, datetime)

    def test_multiple_modes_tracked(self, storage):
        """Different modes should be tracked separately."""
        storage.log_profile("hinge", "copilot", "h1", 8, "like", "like", "hook", "opener", 100, ["text"])
        storage.log_profile("hinge", "auto", "h2", 3, "pass", "pass", "hook", "", 100, ["text"])
        
        with storage._conn() as conn:
            cursor = conn.execute("SELECT mode, COUNT(*) FROM profile_logs GROUP BY mode")
            rows = cursor.fetchall()
            modes = {row[0]: row[1] for row in rows}
            
            assert modes.get("copilot") == 1
            assert modes.get("auto") == 1

    def test_has_seen_profile_cross_app(self, storage):
        """Profile hash should be checked per app (same hash, different apps)."""
        # Same hash for different apps
        storage.log_profile("hinge", "copilot", "same_hash", 8, "like", "like", "hook", "opener", 100, ["text"])
        
        # Should be seen for hinge
        assert storage.has_seen_profile("same_hash") is True
        
        # But storage.has_seen_profile doesn't filter by app
        # This is the current behavior - hash is globally unique
        # If we want per-app, we'd need to change the query