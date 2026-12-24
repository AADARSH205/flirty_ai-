"""Unit tests for config_loader module."""
import pytest
import tempfile
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).parent.parent.parent / "src"))

from src.config_loader import (
    Config, OllamaConfig, ScrapingConfig, SafetyConfig,
    load_config, get_app_selectors
)


class TestConfigDataclasses:
    """Test configuration dataclasses."""

    def test_default_config(self):
        config = Config()
        assert config.app == "hinge"
        assert isinstance(config.ollama, OllamaConfig)
        assert isinstance(config.scraping, ScrapingConfig)
        assert isinstance(config.safety, SafetyConfig)

    def test_ollama_config_defaults(self):
        ollama = OllamaConfig()
        assert ollama.url == "http://localhost:11434/api/chat"
        assert ollama.model == "qwen3-vl:4b-instruct"
        assert ollama.timeout_sec == 90
        assert ollama.max_images == 2
        assert ollama.image_max_width == 720
        assert ollama.image_jpeg_quality == 75

    def test_scraping_config_defaults(self):
        scraping = ScrapingConfig()
        assert scraping.scroll_steps == 3
        assert scraping.scroll_dwell_min_sec == 1.2
        assert scraping.scroll_dwell_max_sec == 2.5

    def test_safety_config_defaults(self):
        safety = SafetyConfig()
        assert safety.daily_action_limit == 25
        assert safety.min_auto_score == 7
        assert safety.tap_jitter_px == 18
        assert safety.between_profile_min_sec == 8.0
        assert safety.between_profile_max_sec == 20.0
        assert safety.break_every_n_actions == 10
        assert safety.break_duration_sec == 120


class TestLoadConfig:
    """Test load_config function."""

    def test_load_valid_config(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = Path(tmpdir) / "config.yaml"
            selectors_path = Path(tmpdir) / "selectors.yaml"

            config_path.write_text("""
app: "bumble"
ollama:
  model: "test-model"
  timeout_sec: 60
safety:
  daily_action_limit: 50
preferences: "test preferences"
opener_vibe: "test vibe"
""")

            selectors_path.write_text("""
hinge:
  like_button:
    - resource_id: "test"
  pass_button:
    - resource_id: "test"
  comment_input:
    - resource_id: "test"
  send_button:
    - resource_id: "test"
  ignore_texts: []
bumble:
  like_button:
    - resource_id: "test"
  pass_button:
    - resource_id: "test"
  comment_input:
    - resource_id: "test"
  send_button:
    - resource_id: "test"
  ignore_texts: []
tinder:
  like_button:
    - resource_id: "test"
  pass_button:
    - resource_id: "test"
  comment_input:
    - resource_id: "test"
  send_button:
    - resource_id: "test"
  ignore_texts: []
""")

            config, selectors = load_config(config_path, selectors_path)

            assert config.app == "bumble"
            assert config.ollama.model == "test-model"
            assert config.ollama.timeout_sec == 60
            assert config.safety.daily_action_limit == 50
            assert config.preferences == "test preferences"
            assert config.opener_vibe == "test vibe"
            assert "hinge" in selectors
            assert "bumble" in selectors
            assert "tinder" in selectors

    def test_load_tinder_config(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = Path(tmpdir) / "config.yaml"
            selectors_path = Path(tmpdir) / "selectors.yaml"

            config_path.write_text("""
app: "tinder"
ollama:
  model: "test-model"
safety:
  daily_action_limit: 30
""")

            selectors_path.write_text("""
hinge:
  like_button:
    - resource_id: "test"
  pass_button:
    - resource_id: "test"
  comment_input:
    - resource_id: "test"
  send_button:
    - resource_id: "test"
  ignore_texts: []
bumble:
  like_button:
    - resource_id: "test"
  pass_button:
    - resource_id: "test"
  comment_input:
    - resource_id: "test"
  send_button:
    - resource_id: "test"
  ignore_texts: []
tinder:
  like_button:
    - resource_id: "test"
  pass_button:
    - resource_id: "test"
  comment_input:
    - resource_id: "test"
  send_button:
    - resource_id: "test"
  ignore_texts: []
""")

            config, selectors = load_config(config_path, selectors_path)

            assert config.app == "tinder"
            assert config.ollama.model == "test-model"
            assert config.safety.daily_action_limit == 30
            assert "tinder" in selectors

    def test_invalid_app_raises(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = Path(tmpdir) / "config.yaml"
            selectors_path = Path(tmpdir) / "selectors.yaml"

            config_path.write_text("app: 'invalid'")
            selectors_path.write_text("hinge: {}")

            with pytest.raises(ValueError, match="Invalid app"):
                load_config(config_path, selectors_path)

    def test_missing_selectors_raises(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = Path(tmpdir) / "config.yaml"
            selectors_path = Path(tmpdir) / "selectors.yaml"

            config_path.write_text("app: 'hinge'")
            selectors_path.write_text("bumble: {}")

            with pytest.raises(ValueError, match="No selectors found for app"):
                load_config(config_path, selectors_path)

    def test_missing_selector_keys_raises(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = Path(tmpdir) / "config.yaml"
            selectors_path = Path(tmpdir) / "selectors.yaml"

            config_path.write_text("app: 'hinge'")
            selectors_path.write_text("hinge: {like_button: []}")  # missing keys

            with pytest.raises(ValueError, match="Missing required selector key"):
                load_config(config_path, selectors_path)


class TestGetAppSelectors:
    """Test get_app_selectors function."""

    def test_get_valid_selectors(self):
        selectors = {
            "hinge": {
                "like_button": [{"resource_id": "test"}],
                "pass_button": [{"resource_id": "test"}],
                "comment_input": [{"resource_id": "test"}],
                "send_button": [{"resource_id": "test"}],
                "ignore_texts": ["test"]
            }
        }
        result = get_app_selectors(selectors, "hinge")
        assert "like_button" in result
        assert "pass_button" in result
        assert "comment_input" in result
        assert "send_button" in result
        assert "ignore_texts" in result

    def test_missing_key_raises(self):
        selectors = {"hinge": {"like_button": []}}  # missing other keys
        with pytest.raises(ValueError, match="Missing required selector key"):
            get_app_selectors(selectors, "hinge")