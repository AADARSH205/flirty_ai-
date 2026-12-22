"""Test suite for dating-copilot covering selector priority, scraper order, JSON repair, storage caps."""
import unittest
import tempfile
import os
import sys
from pathlib import Path

# Add src to path
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from src.device import DeviceManager
from src.scraper import ProfileScraper
from src.ai_engine import AIEngine
from src.storage import Storage
from src.config_loader import Config, OllamaConfig, ScrapingConfig, SafetyConfig


class MockDevice:
    """Mock device for testing without ADB."""
    def __init__(self, hierarchy_xml: str = ""):
        self._hierarchy = hierarchy_xml
        self._window_size = (1080, 1920)
        
    def dump_hierarchy(self, compressed=False):
        return self._hierarchy
    
    def window_size(self):
        return self._window_size
    
    def ensure_agent_responsive(self):
        return True
    
    def find_element(self, selector_cfg, require_clickable=True):
        # Simple mock - returns first match
        return None
    
    def human_tap(self, bounds, jitter_px=None):
        return True
    
    def type_text_safe(self, text):
        return True
    
    def press_back(self):
        pass
    
    def screenshot(self):
        from PIL import Image
        return Image.new('RGB', (720, 1280), color='white')


class TestFindElementPriority(unittest.TestCase):
    """Test find_element() priority ordering & ignoring non-clickable bio text."""

    def setUp(self):
        # XML with bio text "I like dogs" (non-clickable) above actual Like button (clickable)
        self.hierarchy = """<?xml version="1.0" encoding="UTF-8"?>
<hierarchy>
  <node class="android.widget.TextView" text="I like dogs" clickable="false" bounds="[100,100][500,200]" resource-id="" content-desc=""/>
  <node class="android.widget.Button" text="Like" clickable="true" bounds="[100,500][300,600]" resource-id="co.hinge.app:id/like_button" content-desc="Like button"/>
  <node class="android.widget.Button" text="Pass" clickable="true" bounds="[400,500][600,600]" resource-id="co.hinge.app:id/pass_button" content-desc="Pass button"/>
</hierarchy>"""
        self.device = DeviceManager(Config())
        self.device.d = MockDevice(self.hierarchy)

    def test_priority_resource_id_over_text(self):
        """Resource ID match should win over text_contains match."""
        selectors = [
            {"resource_id": "co.hinge.app:id/like_button"},
            {"text_contains": "Like"},
        ]
        result = self.device.find_element(selectors, require_clickable=True)
        self.assertIsNotNone(result)
        self.assertEqual(result["resource_id"], "co.hinge.app:id/like_button")

    def test_ignores_non_clickable_bio_text(self):
        """Should not match 'I like dogs' because clickable=false."""
        selectors = [
            {"text_contains": "like"},  # Would match bio if not filtered by clickable
        ]
        result = self.device.find_element(selectors, require_clickable=True)
        # Should find the actual Like button, not the bio text
        self.assertIsNotNone(result)
        self.assertEqual(result["text"], "Like")
        self.assertNotEqual(result["text"], "I like dogs")

    def test_content_desc_priority(self):
        """Content description should work as fallback."""
        selectors = [
            {"resource_id": "nonexistent"},
            {"content_desc_contains": "Like"},
        ]
        result = self.device.find_element(selectors, require_clickable=True)
        self.assertIsNotNone(result)
        self.assertIn("Like", result["content_desc"])


class TestProfileScraperOrder(unittest.TestCase):
    """Test ProfileScraper text order preservation & deduplication."""

    def setUp(self):
        self.hierarchy = """<?xml version="1.0" encoding="UTF-8"?>
<hierarchy>
  <node class="android.widget.TextView" text="Prompt 1: Two truths and a lie" clickable="false" bounds="[100,100][500,200]"/>
  <node class="android.widget.TextView" text="Answer: I've been to 30 countries" clickable="false" bounds="[100,250][500,350]"/>
  <node class="android.widget.TextView" text="Prompt 2: My simple pleasures" clickable="false" bounds="[100,400][500,500]"/>
  <node class="android.widget.TextView" text="Answer: Coffee at sunrise" clickable="false" bounds="[100,550][500,650]"/>
</hierarchy>"""
        self.device = DeviceManager(Config())
        self.device.d = MockDevice(self.hierarchy)
        
        config = Config()
        config.ollama.max_images = 2
        config.ollama.image_max_width = 720
        config.ollama.image_jpeg_quality = 75
        config.scraping = ScrapingConfig()
        
        self.scraper = ProfileScraper(self.device, config, {"ignore_texts": []})

    def test_preserves_visual_order(self):
        """Texts should be in top-to-bottom order, not alphabetical."""
        profile = self.scraper.scrape_profile()
        texts = profile.texts
        
        # Should appear in visual order
        self.assertEqual(texts[0], "Prompt 1: Two truths and a lie")
        self.assertEqual(texts[1], "Answer: I've been to 30 countries")
        self.assertEqual(texts[2], "Prompt 2: My simple pleasures")
        self.assertEqual(texts[3], "Answer: Coffee at sunrise")
        
        # NOT alphabetical (which would put "Answer: Coffee..." first)

    def test_deduplication_preserves_first_occurrence(self):
        """Duplicate texts should keep first occurrence position."""
        # Add duplicate hierarchy
        dup_hierarchy = """<?xml version="1.0" encoding="UTF-8"?>
<hierarchy>
  <node class="android.widget.TextView" text="Unique first" clickable="false" bounds="[100,100][500,200]"/>
  <node class="android.widget.TextView" text="Duplicate" clickable="false" bounds="[100,250][500,350]"/>
  <node class="android.widget.TextView" text="Duplicate" clickable="false" bounds="[100,400][500,500]"/>
  <node class="android.widget.TextView" text="Unique last" clickable="false" bounds="[100,550][500,650]"/>
</hierarchy>"""
        self.device.d = MockDevice(dup_hierarchy)
        profile = self.scraper.scrape_profile()
        texts = profile.texts
        
        # Should have 3 unique texts, with "Duplicate" appearing only once at its first position
        self.assertEqual(len(texts), 3)
        self.assertEqual(texts[0], "Unique first")
        self.assertEqual(texts[1], "Duplicate")
        self.assertEqual(texts[2], "Unique last")


class TestAIEngineJSONRepair(unittest.TestCase):
    """Test AIEngine JSON extraction & repair."""

    def setUp(self):
        config = Config()
        self.engine = AIEngine(config)

    def test_extract_json_from_markdown(self):
        """Should extract JSON from markdown code fences."""
        content = '''```json
{"decision": "like", "fit_score": 8, "reason": "Great profile", "hook_used": "travel", "openers": ["Hi"]}
```'''
        result = self.engine._extract_json(content)
        self.assertIsNotNone(result)
        self.assertIn('"decision": "like"', result)

    def test_repair_trailing_comma(self):
        """Should fix trailing commas in JSON."""
        broken = '{"decision": "like", "fit_score": 8,}'
        repaired = self.engine._repair_json(broken)
        # Should parse without error
        import json
        data = json.loads(repaired)
        self.assertEqual(data["decision"], "like")

    def test_repair_unescaped_newlines_in_strings(self):
        """Should fix unescaped newlines inside string values."""
        # This simulates a JSON string with actual newlines inside a value
        broken = '{"decision": "like", "reason": "Line 1\nLine 2"}'
        repaired = self.engine._repair_json(broken)
        import json
        data = json.loads(repaired)
        self.assertEqual(data["reason"], "Line 1\nLine 2")  # Should be properly escaped now

    def test_repair_unescaped_tabs_in_strings(self):
        """Should fix unescaped tabs inside string values."""
        broken = '{"decision": "like", "reason": "Tab\there"}'
        repaired = self.engine._repair_json(broken)
        import json
        data = json.loads(repaired)
        self.assertEqual(data["reason"], "Tab\there")


class TestStorageCaps(unittest.TestCase):
    """Test Storage daily limit counting & has_seen_profile ignoring dry_run/skip."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.storage = Storage(Path(self.temp_dir))

    def tearDown(self):
        import shutil
        shutil.rmtree(self.temp_dir)

    def test_daily_limit_counts_only_likes_passes(self):
        """get_today_action_count should only count like/pass actions."""
        from datetime import datetime
        today = datetime.now().isoformat()
        
        # Log various actions
        self.storage.log_profile("hinge", "copilot", "hash1", 8, "like", "like", "hook", "opener", 100, ["text"])
        self.storage.log_profile("hinge", "copilot", "hash2", 3, "pass", "pass", "hook", "", 100, ["text"])
        self.storage.log_profile("hinge", "copilot", "hash3", 5, "like", "skip", "hook", "", 100, ["text"])
        self.storage.log_profile("hinge", "copilot", "hash4", 5, "like", "dry_run", "hook", "", 100, ["text"])
        self.storage.log_profile("hinge", "copilot", "hash5", 5, "like", "failed", "hook", "", 100, ["text"])
        
        count = self.storage.get_today_action_count("hinge")
        self.assertEqual(count, 2)  # Only like + pass

    def test_has_seen_profile_ignores_dry_run_skip(self):
        """has_seen_profile should only return True for actual likes/passes."""
        # Log a dry_run and a skip
        self.storage.log_profile("hinge", "copilot", "hash_dry", 8, "like", "dry_run", "hook", "", 100, ["text"])
        self.storage.log_profile("hinge", "copilot", "hash_skip", 3, "pass", "skip", "hook", "", 100, ["text"])
        
        # Should NOT be seen (not like/pass)
        self.assertFalse(self.storage.has_seen_profile("hash_dry"))
        self.assertFalse(self.storage.has_seen_profile("hash_skip"))
        
        # Now log an actual like
        self.storage.log_profile("hinge", "copilot", "hash_real", 8, "like", "like", "hook", "opener", 100, ["text"])
        self.assertTrue(self.storage.has_seen_profile("hash_real"))

    def test_different_apps_separate_counts(self):
        """Daily limit should be per app."""
        self.storage.log_profile("hinge", "copilot", "h1", 8, "like", "like", "hook", "opener", 100, ["text"])
        self.storage.log_profile("hinge", "copilot", "h2", 3, "pass", "pass", "hook", "", 100, ["text"])
        self.storage.log_profile("bumble", "copilot", "b1", 8, "like", "like", "hook", "opener", 100, ["text"])
        
        self.assertEqual(self.storage.get_today_action_count("hinge"), 2)
        self.assertEqual(self.storage.get_today_action_count("bumble"), 1)


if __name__ == "__main__":
    unittest.main()