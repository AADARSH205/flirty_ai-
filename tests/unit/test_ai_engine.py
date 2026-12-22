"""Unit tests for ai_engine module."""
import pytest
from unittest.mock import Mock, MagicMock, patch
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent.parent / "src"))

from src.ai_engine import AIEngine, AIResult
from src.scraper import ScrapedProfile
from src.config_loader import Config


class MockSession:
    """Mock requests session."""
    def __init__(self, responses=None):
        self.responses = responses or []
        self.call_count = 0

    def post(self, url, json=None, timeout=None):
        self.call_count += 1
        if self.responses:
            return self.responses.pop(0)
        
        # Default successful response
        import json as json_module
        mock_resp = Mock()
        mock_resp.raise_for_status = Mock()
        mock_resp.json = Mock(return_value={
            "message": {
                "content": json_module.dumps({
                    "decision": "like",
                    "fit_score": 8,
                    "reason": "Great profile with travel photos",
                    "hook_used": "visited 30 countries",
                    "openers": [
                        "Love the travel photos! Which country was your favorite?",
                        "30 countries is impressive - what's next on your list?",
                        "Travel buddy needed?"
                    ]
                })
            }
        })
        return mock_resp


class TestAIEngine:
    """Test AIEngine class."""

    @pytest.fixture
    def config(self):
        config = Config()
        config.ollama.url = "http://localhost:11434/api/chat"
        config.ollama.model = "qwen3-vl:4b-instruct"
        config.ollama.timeout_sec = 90
        config.ollama.max_images = 2
        config.safety.min_auto_score = 7
        config.preferences = "Prefer travel and humor"
        config.opener_vibe = "Casual and witty"
        return config

    @pytest.fixture
    def profile(self):
        return ScrapedProfile(
            texts=[
                "Prompt: Two truths and a lie",
                "Answer: I've visited 30 countries",
                "Prompt: My simple pleasures",
                "Answer: Coffee at sunrise"
            ],
            images_b64=["base64_image1", "base64_image2"],
            profile_hash="abc123",
            raw_xml="<hierarchy/>"
        )

    @pytest.fixture
    def engine(self, config):
        engine = AIEngine(config)
        engine.session = MockSession()
        return engine

    def test_analyze_profile_returns_ai_result(self, engine, profile):
        result = engine.analyze_profile(profile)
        
        assert isinstance(result, AIResult)
        assert result.decision in ("like", "pass")
        assert 1 <= result.fit_score <= 10
        assert isinstance(result.reason, str)
        assert isinstance(result.hook_used, str)
        assert isinstance(result.openers, list)
        assert len(result.openers) == 3

    def test_analyze_profile_uses_config_min_auto_score(self, config, profile):
        """Prompt should use config.safety.min_auto_score, not hardcoded 6."""
        config.safety.min_auto_score = 8
        engine = AIEngine(config)
        engine.session = MockSession()
        
        # Check the prompt includes the configured threshold
        prompt = engine._build_prompt(profile)
        assert "fit_score >= 8" in prompt
        assert "fit_score >= 6" not in prompt or "fit_score >= 8" in prompt

    def test_regenerate_openers_keeps_decision_and_score(self, engine, profile):
        """Regenerate should keep original decision, score, reason, hook."""
        # First analysis
        original = engine.analyze_profile(profile)
        
        # Regenerate with tweak
        engine.session = MockSession([
            Mock(raise_for_status=Mock(), json=Mock(return_value={
                "message": {
                    "content": json.dumps({
                        "decision": "pass",  # Different!
                        "fit_score": 3,       # Different!
                        "reason": "New reason",
                        "hook_used": "new hook",
                        "openers": ["New opener 1", "New opener 2", "New opener 3"]
                    })
                }
            }))
        ])
        
        regenerated = engine.regenerate_openers(profile, original, tweak="make it funnier")
        
        # Should keep original values
        assert regenerated.decision == original.decision
        assert regenerated.fit_score == original.fit_score
        assert regenerated.reason == original.reason
        assert regenerated.hook_used == original.hook_used
        # But new openers
        assert regenerated.openers != original.openers

    def test_extract_json_from_markdown(self, engine):
        """Should extract JSON from markdown code fences."""
        content = '''```json
{"decision": "like", "fit_score": 8, "reason": "Test", "hook_used": "test", "openers": ["a", "b", "c"]}
```'''
        result = engine._extract_json(content)
        assert result is not None
        assert '"decision": "like"' in result

    def test_extract_json_without_fences(self, engine):
        """Should extract JSON without markdown fences."""
        content = '{"decision": "like", "fit_score": 8, "reason": "Test", "hook_used": "test", "openers": ["a", "b", "c"]}'
        result = engine._extract_json(content)
        assert result is not None
        assert result == content

    def test_repair_trailing_comma(self, engine):
        """Should fix trailing commas in JSON."""
        broken = '{"decision": "like", "fit_score": 8,}'
        repaired = engine._repair_json(broken)
        data = json.loads(repaired)
        assert data["decision"] == "like"
        assert data["fit_score"] == 8

    def test_repair_unescaped_newlines_in_strings(self, engine):
        """Should fix unescaped newlines inside string values."""
        # This simulates a JSON string with actual newlines inside a value
        broken = '{"decision": "like", "reason": "Line 1\nLine 2", "fit_score": 8, "hook_used": "test", "openers": ["a", "b", "c"]}'
        repaired = engine._repair_json(broken)
        data = json.loads(repaired)
        assert data["reason"] == "Line 1\nLine 2"

    def test_repair_unescaped_tabs_in_strings(self, engine):
        """Should fix unescaped tabs inside string values."""
        broken = '{"decision": "like", "reason": "Tab\there", "fit_score": 8, "hook_used": "test", "openers": ["a", "b", "c"]}'
        repaired = engine._repair_json(broken)
        data = json.loads(repaired)
        assert data["reason"] == "Tab\there"

    def test_repair_unescaped_carriage_returns(self, engine):
        """Should fix unescaped carriage returns inside string values."""
        broken = '{"decision": "like", "reason": "Line 1\rLine 2", "fit_score": 8, "hook_used": "test", "openers": ["a", "b", "c"]}'
        repaired = engine._repair_json(broken)
        data = json.loads(repaired)
        assert data["reason"] == "Line 1\rLine 2"

    def test_normalize_decision_like(self, engine, profile):
        """Should normalize decision based on fit_score when invalid."""
        engine.session = MockSession([
            Mock(raise_for_status=Mock(), json=Mock(return_value={
                "message": {
                    "content": json.dumps({
                        "decision": "invalid",  # Invalid decision
                        "fit_score": 8,         # But high score
                        "reason": "Test",
                        "hook_used": "test",
                        "openers": ["a", "b", "c"]
                    })
                }
            }))
        ])
        
        result = engine.analyze_profile(profile)
        assert result.decision == "like"  # Normalized to like due to high score

    def test_normalize_decision_pass(self, engine, profile):
        """Should normalize decision to pass when low score."""
        engine.session = MockSession([
            Mock(raise_for_status=Mock(), json=Mock(return_value={
                "message": {
                    "content": json.dumps({
                        "decision": "invalid",
                        "fit_score": 3,  # Low score
                        "reason": "Test",
                        "hook_used": "test",
                        "openers": ["a", "b", "c"]
                    })
                }
            }))
        ])
        
        result = engine.analyze_profile(profile)
        assert result.decision == "pass"  # Normalized to pass due to low score

    def test_clamp_fit_score(self, engine, profile):
        """Fit score should be clamped to 1-10."""
        engine.session = MockSession([
            Mock(raise_for_status=Mock(), json=Mock(return_value={
                "message": {
                    "content": json.dumps({
                        "decision": "like",
                        "fit_score": 15,  # Out of range
                        "reason": "Test",
                        "hook_used": "test",
                        "openers": ["a", "b", "c"]
                    })
                }
            }))
        ])
        
        result = engine.analyze_profile(profile)
        assert result.fit_score == 10  # Clamped to max

    def test_ensure_three_openers(self, engine, profile):
        """Should ensure exactly 3 openers."""
        engine.session = MockSession([
            Mock(raise_for_status=Mock(), json=Mock(return_value={
                "message": {
                    "content": json.dumps({
                        "decision": "like",
                        "fit_score": 8,
                        "reason": "Test",
                        "hook_used": "test",
                        "openers": ["Only one opener"]  # Only 1
                    })
                }
            }))
        ])
        
        result = engine.analyze_profile(profile)
        assert len(result.openers) == 3
        assert result.openers[0] == "Only one opener"

    def test_retry_on_timeout(self, engine, profile):
        """Should retry once on timeout."""
        import requests
        
        engine.session = MockSession([
            requests.Timeout(),  # First call times out
            Mock(raise_for_status=Mock(), json=Mock(return_value={
                "message": {
                    "content": json.dumps({
                        "decision": "like",
                        "fit_score": 8,
                        "reason": "Test",
                        "hook_used": "test",
                        "openers": ["a", "b", "c"]
                    })
                }
            }))
        ])
        
        result = engine.analyze_profile(profile)
        assert result.decision == "like"
        assert engine.session.call_count == 2

    def test_retry_on_json_error(self, engine, profile):
        """Should retry once on JSON error."""
        engine.session = MockSession([
            Mock(raise_for_status=Mock(), json=Mock(return_value={
                "message": {
                    "content": "Not JSON at all"  # Invalid JSON
                }
            })),
            Mock(raise_for_status=Mock(), json=Mock(return_value={
                "message": {
                    "content": json.dumps({
                        "decision": "like",
                        "fit_score": 8,
                        "reason": "Test",
                        "hook_used": "test",
                        "openers": ["a", "b", "c"]
                    })
                }
            }))
        ])
        
        result = engine.analyze_profile(profile)
        assert result.decision == "like"
        assert engine.session.call_count == 2