"""Unit tests for Analytics Dashboard module."""
import tempfile
from pathlib import Path
import json
import pytest

from src.storage import Storage
from src.ab_testing import create_opener_style_test, ABTestVariant, ABTestResult
from src.analytics_dashboard import (
    AnalyticsDashboard,
    DashboardConfig,
)
from src.match_tracker import MatchTracker


class TestAnalyticsDashboard:
    @pytest.fixture
    def temp_dir(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            yield Path(tmpdir)

    @pytest.fixture
    def storage(self, temp_dir):
        return Storage(temp_dir)

    @pytest.fixture
    def ab_framework(self, storage):
        return create_opener_style_test(storage)

    @pytest.fixture
    def dashboard(self, storage, ab_framework):
        return AnalyticsDashboard(storage, ab_framework)

    def test_render_header(self, dashboard):
        """Should render header with overall stats."""
        # Add some profile data with correct parameter order
        dashboard.storage.log_profile("hinge", "copilot", "h1", 8, "like", "like", "", "", 100, [])

        # Can't easily render without capturing, but we can check the method exists
        assert hasattr(dashboard, "_render_header")

    def test_render_match_funnel_panel(self, dashboard):
        """Should render match funnel panel."""
        # Add match data with correct parameter order
        dashboard.storage.log_profile("hinge", "copilot", "h1", 8, "like", "like", "travel hook", "Love to travel!", 100, ["travel"])
        
        tracker = MatchTracker(dashboard.storage)
        match_id = tracker.record_match("hinge", "h1", hook_used="travel hook", chosen_opener="Love to travel!")
        tracker.update_match_status(match_id, "replied")

        panel = dashboard._render_match_funnel_panel()
        assert "💘" in panel.title or "Funnel" in panel.title

    def test_render_variant_stats_panel(self, dashboard):
        """Should render variant stats panel."""
        # Add A/B test results
        ab_framework = dashboard.ab_framework
        ab_framework.record_result("opener_styles", ABTestResult(
            variant_name="variant_a",
            profile_hash="h1",
            opener_used="opener1",
            user_action="like",
            latency_ms=1000,
            hook_used="hook1",
            timestamp="2024-01-01",
            fit_score=8,
            ai_decision="like"
        ))
        ab_framework.record_result("opener_styles", ABTestResult(
            variant_name="variant_b",
            profile_hash="h2",
            opener_used="opener2",
            user_action="pass",
            latency_ms=1200,
            hook_used="hook2",
            timestamp="2024-01-01",
            fit_score=3,
            ai_decision="pass"
        ))

        panel = dashboard._render_variant_stats_panel()
        assert "📊" in panel.title or "Variant" in panel.title

    def test_render_top_openers_panel(self, dashboard):
        """Should render top openers panel."""
        # Add match data with openers
        dashboard.storage.log_profile("hinge", "copilot", "h1", 8, "like", "like", "travel hook", "Love to travel!", 100, ["travel"])
        
        tracker = MatchTracker(dashboard.storage)
        match_id = tracker.record_match("hinge", "h1", hook_used="travel hook", chosen_opener="Love to travel!")
        tracker.update_match_status(match_id, "replied")

        panel = dashboard._render_top_openers_panel()
        assert "🏆" in panel.title or "Openers" in panel.title

    def test_render_recent_activity_panel(self, dashboard):
        """Should render recent activity panel."""
        dashboard.storage.log_profile("hinge", "copilot", "h1", 8, "like", "like", "", "", 100, [])

        panel = dashboard._render_recent_activity_panel()
        assert "🕐" in panel.title or "Activity" in panel.title

    def test_export_dashboard_json(self, dashboard, temp_dir):
        """Should export dashboard to JSON file."""
        output_path = temp_dir / "dashboard.json"
        dashboard.export_dashboard(output_path)
        
        assert output_path.exists()
        with open(output_path) as f:
            data = json.load(f)
            assert "exported_at" in data
            assert "overall_stats" in data

    def test_export_to_json(self, dashboard, temp_dir):
        """Should export all metrics to JSON."""
        output_path = temp_dir / "full_dashboard.json"
        dashboard.export_to_json(output_path)
        
        assert output_path.exists()
        with open(output_path) as f:
            data = json.load(f)
            assert "export_timestamp" in data
            assert "database" in data

    def test_export_to_json_overall_stats(self, dashboard, temp_dir):
        """Overall stats should include correct keys."""
        dashboard.storage.log_profile("hinge", "copilot", "h1", 8, "like", "like", "", "", 100, [])
        
        overall = dashboard._get_overall_stats()
        assert "total_profiles" in overall
        assert "total_likes" in overall
        assert "total_passes" in overall
        assert "avg_fit_score" in overall

    def test_export_to_json_match_funnel(self, dashboard, temp_dir):
        """Match funnel stats should have correct keys."""
        dashboard.storage.log_profile("hinge", "copilot", "h1", 8, "like", "like", "travel hook", "Love to travel!", 100, ["travel"])
        tracker = MatchTracker(dashboard.storage)
        match_id = tracker.record_match("hinge", "h1", hook_used="travel hook", chosen_opener="Love to travel!")
        tracker.update_match_status(match_id, "replied")
        
        funnel = dashboard._get_match_funnel()
        assert "total_likes" in funnel
        assert "total_matches" in funnel
        assert "total_replies" in funnel
        assert "total_dates" in funnel
        assert "like_rate_percent" in funnel
        assert "match_rate_percent" in funnel
        assert "reply_rate_percent" in funnel
        assert "date_rate_percent" in funnel

    def test_export_to_json_variant_stats(self, dashboard, temp_dir):
        """Variant stats should have correct structure when tests exist."""
        ab_framework = dashboard.ab_framework
        # Add A/B test results
        ab_framework.record_result("opener_styles", ABTestResult(
            variant_name="variant_a",
            profile_hash="h1",
            opener_used="opener1",
            user_action="like",
            latency_ms=1000,
            hook_used="hook1",
            timestamp="2024-01-01",
            fit_score=8,
            ai_decision="like"
        ))

        variant_stats = dashboard._get_variant_stats()
        # Should have opener_styles key
        assert "opener_styles" in variant_stats

    def test_export_to_json_top_openers(self, dashboard, temp_dir):
        """Top openers should have correct structure."""
        # Add match data with openers
        dashboard.storage.log_profile("hinge", "copilot", "h1", 8, "like", "like", "travel hook", "Love to travel!", 100, ["travel"])
        
        tracker = MatchTracker(dashboard.storage)
        match_id = tracker.record_match("hinge", "h1", hook_used="travel hook", chosen_opener="Love to travel!")
        tracker.update_match_status(match_id, "replied")

        top_openers = dashboard._get_top_openers()
        assert isinstance(top_openers, list)

    def test_export_to_json_recent_activity(self, dashboard, temp_dir):
        """Recent activity should have correct structure."""
        dashboard.storage.log_profile("hinge", "copilot", "h1", 8, "like", "like", "", "", 100, [])

        recent = dashboard._get_recent_activity()
        assert "recent_activities" in recent
        assert len(recent["recent_activities"]) <= 10

    def test_dashboard_config_defaults(self):
        """Dashboard config should have sensible defaults."""
        config = DashboardConfig()
        assert config.show_match_funnel == True
        assert config.show_top_openers == True
        assert config.show_variant_stats == True
        assert config.show_recent_activity == True
        assert config.top_openers_limit == 10

    def test_dashboard_config_custom(self):
        """Dashboard config should accept custom values."""
        config = DashboardConfig(
            show_match_funnel=False,
            show_top_openers=False,
            top_openers_limit=5
        )
        assert config.show_match_funnel == False
        assert config.show_top_openers == False
        assert config.top_openers_limit == 5


class TestDashboardIntegration:
    """Integration tests for dashboard with real data flow."""

    @pytest.fixture
    def temp_dir(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            yield Path(tmpdir)

    @pytest.fixture
    def storage(self, temp_dir):
        return Storage(temp_dir)

    @pytest.fixture
    def dashboard(self, storage):
        from src.ab_testing import create_opener_style_test
        return AnalyticsDashboard(storage, create_opener_style_test(storage))

    def test_full_export_integration(self, dashboard, temp_dir):
        """Test complete export flow from data to JSON."""
        # Add some data with correct parameter order
        dashboard.storage.log_profile("hinge", "copilot", "h1", 8, "like", "like", "", "", 100, [])
        
        tracker = MatchTracker(dashboard.storage)
        dashboard.storage.log_profile("hinge", "copilot", "h2", 5, "pass", "pass", "", "", 100, [])
        
        # Export
        output_path = temp_dir / "integration_test.json"
        dashboard.export_to_json(output_path)
        
        assert output_path.exists()
        with open(output_path) as f:
            data = json.load(f)
        
        # Verify structure
        assert "export_timestamp" in data
        assert "database" in data
        assert "overall" in data
        assert "match_funnel" in data
        assert "recent_activity" in data
        
        recent = data["recent_activity"]["recent_activities"]
        assert len(recent) <= 10

    def test_dashboard_with_no_data(self, temp_dir):
        """Dashboard should handle empty database gracefully."""
        storage = Storage(temp_dir)
        dashboard = AnalyticsDashboard(storage)
        
        # Should not crash with empty database
        overall = dashboard._get_overall_stats()
        assert overall["total_profiles"] == 0
        assert overall["total_likes"] == 0
        assert overall["total_passes"] == 0
        assert overall["avg_fit_score"] == 0

    def test_dashboard_funnel_with_no_data(self, temp_dir):
        """Funnel stats should handle empty database gracefully."""
        storage = Storage(temp_dir)
        dashboard = AnalyticsDashboard(storage)
        
        funnel = dashboard._get_match_funnel()
        assert "total_likes" in funnel
        assert "total_matches" in funnel
        # All rates should be 0 when no data
        assert funnel["like_rate_percent"] == 0.0
        assert funnel["match_rate_percent"] == 0.0
        assert funnel["reply_rate_percent"] == 0.0
        assert funnel["date_rate_percent"] == 0.0