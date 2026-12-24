"""Unit tests for A/B Testing Framework."""
import tempfile
from pathlib import Path
import pytest
import json
import os

from src.storage import Storage
from src.ab_testing import (
    ABTestingFramework,
    ABTestVariant,
    ABTestResult,
    create_opener_style_test,
    create_hook_focus_test,
    OPENER_STRATEGIES,
)


class TestABTestingFramework:
    @pytest.fixture
    def temp_dir(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            yield Path(tmpdir)

    @pytest.fixture
    def storage(self, temp_dir):
        return Storage(temp_dir)

    @pytest.fixture
    def ab_framework(self, storage):
        return ABTestingFramework(storage)

    def test_register_test(self, ab_framework):
        """Should register test with variants."""
        variants = [
            ABTestVariant(name="variant_a", weight=0.5),
            ABTestVariant(name="variant_b", weight=0.5),
        ]
        ab_framework.register_test("test1", variants)
        assert "test1" in ab_framework.active_tests

    def test_select_variant_weights(self, ab_framework):
        """Variant selection should respect weights."""
        variants = [
            ABTestVariant(name="a", weight=0.7),
            ABTestVariant(name="b", weight=0.3),
        ]
        ab_framework.register_test("weight_test", variants)
        
        counts = {"a": 0, "b": 0}
        for _ in range(1000):
            v = ab_framework.select_variant("weight_test")
            counts[v.name] += 1
        
        # Should be roughly 70/30 (with tolerance)
        assert 650 < counts["a"] < 750
        assert 250 < counts["b"] < 350

    def test_record_result(self, ab_framework):
        """Should record test results."""
        result = ABTestResult(
            variant_name="test_variant",
            profile_hash="hash123",
            opener_used="Hey, travel?",
            user_action="like",
            latency_ms=1200,
            hook_used="travel",
            timestamp="2024-01-01T00:00:00",
            fit_score=8,
            ai_decision="like"
        )
        ab_framework.record_result("test1", result)
        
        assert len(ab_framework.results["test1"]) == 1
        assert ab_framework.results["test1"][0].variant_name == "test_variant"

    def test_get_stats_empty(self, ab_framework):
        """Stats should return zeros for empty test."""
        ab_framework.register_test("empty_test", [ABTestVariant(name="a", weight=1.0)])
        stats = ab_framework.get_stats("empty_test")
        
        assert stats["test_name"] == "empty_test"
        assert stats["total_actions"] == 0

    def test_get_stats_with_results(self, ab_framework):
        """Stats should calculate correctly with results."""
        ab_framework.register_test("stats_test", [
            ABTestVariant(name="variant_a", weight=0.5),
            ABTestVariant(name="variant_b", weight=0.5),
        ])
        
        # Add results
        ab_framework.record_result("stats_test", ABTestResult(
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
        ab_framework.record_result("stats_test", ABTestResult(
            variant_name="variant_b",
            profile_hash="h2",
            opener_used="opener2",
            user_action="like",
            latency_ms=1200,
            hook_used="hook2",
            timestamp="2024-01-01",
            fit_score=7,
            ai_decision="like"
        ))
        
        stats = ab_framework.get_stats("stats_test")
        assert stats["total_actions"] == 2
        assert len(stats["variants"]) == 2

    def test_winner_determination(self, ab_framework):
        """Should determine winner based on success rate."""
        ab_framework.register_test("winner_test", [
            ABTestVariant(name="good_variant", weight=0.5),
            ABTestVariant(name="bad_variant", weight=0.5),
        ])
        
        # Good variant: 90% success
        for i in range(10):
            ab_framework.record_result("winner_test", ABTestResult(
                variant_name="good_variant",
                profile_hash=f"h{i}",
                opener_used="opener",
                user_action="like",
                latency_ms=1000,
                hook_used="hook",
                timestamp="2024-01-01",
                fit_score=8,
                ai_decision="like"
            ))
        
        # Bad variant: 10% success
        for i in range(10):
            ab_framework.record_result("winner_test", ABTestResult(
                variant_name="bad_variant",
                profile_hash=f"h20{i}",
                opener_used="opener",
                user_action="pass",
                latency_ms=1000,
                hook_used="hook",
                timestamp="2024-01-01",
                fit_score=3,
                ai_decision="pass"
            ))
        
        stats = ab_framework.get_stats("winner_test")
        assert stats["winner"] == "good_variant"

    def test_export_results(self, ab_framework, temp_dir):
        """Should export results to JSON file."""
        ab_framework.register_test("export_test", [ABTestVariant(name="a", weight=1.0)])
        ab_framework.record_result("export_test", ABTestResult(
            variant_name="a",
            profile_hash="h1",
            opener_used="opener",
            user_action="like",
            latency_ms=1000,
            hook_used="hook",
            timestamp="2024-01-01",
            fit_score=8,
            ai_decision="like"
        ))
        
        export_path = temp_dir / "test_results.json"
        ab_framework.export_results("export_test", str(export_path))
        assert export_path.exists()


class TestOpenerStrategies:
    def test_get_strategy_name(self):
        """Should generate strategy name from config."""
        config = {"style": "playful", "focus": "prompt", "max_words": 15}
        name = OPENER_STRATEGIES.get_strategy_name(config)
        assert "prompt" in name
        assert "playful" in name

    def test_generate_opener_playful(self):
        """Should generate playful opener."""
        text_data = ["Love to travel", " hiking on weekends"]
        opener = OPENER_STRATEGIES.generate_opener(text_data, {"style": "playful", "max_words": 15})
        assert len(opener) <= 15

    def test_generate_opener_observational(self):
        """Should generate observational opener."""
        text_data = ["Visited Japan last year"]
        opener = OPENER_STRATEGIES.generate_opener(text_data, {"style": "observational", "max_words": 15})
        assert "Interesting" in opener or "travel" in opener.lower()

    def test_generate_opener_empty_text(self):
        """Should fallback for empty text data."""
        opener = OPENER_STRATEGIES.generate_opener([], {"style": "default", "max_words": 15})
        assert len(opener) > 0

    def test_generate_opener_focus_prompt(self):
        """Should focus on prompt content."""
        text_data = ["My favorite food is Italian", "Love cooking pasta"]
        opener = OPENER_STRATEGIES.generate_opener(text_data, {"style": "default", "focus": "prompt", "max_words": 20})
        assert "favorite" in opener or "food" in opener or "cooking" in opener

    def test_generate_opener_focus_photo(self):
        """Should focus on photo-related content."""
        text_data = ["Hiking in the mountains", "Beautiful dogs"]
        opener = OPENER_STRATEGIES.generate_opener(text_data, {"style": "default", "focus": "photo", "max_words": 20})
        assert len(opener) > 0


class TestPreconfiguredTests:
    @pytest.fixture
    def temp_dir(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            yield Path(tmpdir)

    @pytest.fixture
    def storage(self, temp_dir):
        return Storage(temp_dir)

    def test_create_opener_style_test(self, storage):
        """Should create opener style test with proper variants."""
        ab = create_opener_style_test(storage)
        
        stats = ab.get_stats("opener_styles")
        assert stats["test_name"] == "opener_styles"

    def test_create_hook_focus_test(self, storage):
        """Should create hook focus test with proper variants."""
        ab = create_hook_focus_test(storage)
        
        stats = ab.get_stats("hook_focus")
        assert stats["test_name"] == "hook_focus"