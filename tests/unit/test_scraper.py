"""Unit tests for scraper module."""
import pytest
from unittest.mock import Mock, MagicMock, patch
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent.parent / "src"))

from src.scraper import ProfileScraper, ScrapedProfile
from src.device import DeviceManager
from src.config_loader import Config, ScrapingConfig


class MockDevice:
    """Mock uiautomator2 device for scraper tests."""
    def __init__(self, hierarchies=None, window_size=(1080, 1920)):
        self._hierarchies = hierarchies or []
        self._hierarchy_index = 0
        self._window_size = window_size

    def dump_hierarchy(self, compressed=False):
        if self._hierarchies:
            hierarchy = self._hierarchies[self._hierarchy_index % len(self._hierarchies)]
            self._hierarchy_index += 1
            return hierarchy
        return """<?xml version="1.0" encoding="UTF-8"?>
<hierarchy>
  <node class="android.widget.TextView" text="Prompt 1: Two truths and a lie" clickable="false" bounds="[100,100][500,200]"/>
  <node class="android.widget.TextView" text="Answer: I've been to 30 countries" clickable="false" bounds="[100,250][500,350]"/>
</hierarchy>"""

    def window_size(self):
        return self._window_size

    def screenshot(self):
        from PIL import Image
        return Image.new('RGB', self._window_size, color='white')

    def human_scroll_down(self):
        return True


class TestProfileScraper:
    """Test ProfileScraper class."""

    @pytest.fixture
    def config(self):
        config = Config()
        config.scraping = ScrapingConfig(scroll_steps=3, scroll_dwell_min_sec=0.1, scroll_dwell_max_sec=0.2)
        config.ollama.max_images = 2
        config.ollama.image_max_width = 720
        config.ollama.image_jpeg_quality = 75
        return config

    @pytest.fixture
    def app_selectors(self):
        return {"ignore_texts": ["Discover", "Standouts", "Matches"]}

    @pytest.fixture
    def device_manager(self, config):
        dm = DeviceManager(config)
        dm.d = MockDevice()
        return dm

    @pytest.fixture
    def scraper(self, device_manager, config, app_selectors):
        return ProfileScraper(device_manager, config, app_selectors)

    def test_scrape_profile_returns_scraped_profile(self, scraper):
        profile = scraper.scrape_profile()
        assert isinstance(profile, ScrapedProfile)
        assert isinstance(profile.texts, list)
        assert isinstance(profile.images_b64, list)
        assert isinstance(profile.profile_hash, str)
        assert len(profile.profile_hash) == 16  # 16 char hash

    def test_preserves_visual_order(self, config, app_selectors):
        """Texts should be in top-to-bottom order, not alphabetical."""
        hierarchy = """<?xml version="1.0" encoding="UTF-8"?>
<hierarchy>
  <node class="android.widget.TextView" text="Prompt 1: Two truths and a lie" clickable="false" bounds="[100,100][500,200]"/>
  <node class="android.widget.TextView" text="Answer: I've been to 30 countries" clickable="false" bounds="[100,250][500,350]"/>
  <node class="android.widget.TextView" text="Prompt 2: My simple pleasures" clickable="false" bounds="[100,400][500,500]"/>
  <node class="android.widget.TextView" text="Answer: Coffee at sunrise" clickable="false" bounds="[100,550][500,650]"/>
</hierarchy>"""
        dm = DeviceManager(config)
        dm.d = MockDevice(hierarchies=[hierarchy])
        scraper = ProfileScraper(dm, config, app_selectors)
        
        profile = scraper.scrape_profile()
        texts = profile.texts
        
        # Should appear in visual order
        assert texts[0] == "Prompt 1: Two truths and a lie"
        assert texts[1] == "Answer: I've been to 30 countries"
        assert texts[2] == "Prompt 2: My simple pleasures"
        assert texts[3] == "Answer: Coffee at sunrise"

    def test_deduplication_preserves_first_occurrence(self, config, app_selectors):
        """Duplicate texts should keep first occurrence position."""
        hierarchy = """<?xml version="1.0" encoding="UTF-8"?>
<hierarchy>
  <node class="android.widget.TextView" text="Unique first" clickable="false" bounds="[100,100][500,200]"/>
  <node class="android.widget.TextView" text="Duplicate" clickable="false" bounds="[100,250][500,350]"/>
  <node class="android.widget.TextView" text="Duplicate" clickable="false" bounds="[100,400][500,500]"/>
  <node class="android.widget.TextView" text="Unique last" clickable="false" bounds="[100,550][500,650]"/>
</hierarchy>"""
        dm = DeviceManager(config)
        dm.d = MockDevice(hierarchies=[hierarchy])
        scraper = ProfileScraper(dm, config, app_selectors)
        
        profile = scraper.scrape_profile()
        texts = profile.texts
        
        # Should have 3 unique texts, with "Duplicate" appearing only once at its first position
        assert len(texts) == 3
        assert texts[0] == "Unique first"
        assert texts[1] == "Duplicate"
        assert texts[2] == "Unique last"

    def test_ignore_texts_filtered(self, config, app_selectors):
        """Ignore texts should be filtered out."""
        hierarchy = """<?xml version="1.0" encoding="UTF-8"?>
<hierarchy>
  <node class="android.widget.TextView" text="Discover" clickable="false" bounds="[100,100][500,200]"/>
  <node class="android.widget.TextView" text="Real content" clickable="false" bounds="[100,250][500,350]"/>
  <node class="android.widget.TextView" text="Standouts" clickable="false" bounds="[100,400][500,500]"/>
</hierarchy>"""
        dm = DeviceManager(config)
        dm.d = MockDevice(hierarchies=[hierarchy])
        scraper = ProfileScraper(dm, config, app_selectors)
        
        profile = scraper.scrape_profile()
        texts = profile.texts
        
        assert "Discover" not in texts
        assert "Standouts" not in texts
        assert "Real content" in texts

    def test_profile_hash_consistent(self, scraper):
        """Profile hash should be consistent for same content."""
        profile1 = scraper.scrape_profile()
        profile2 = scraper.scrape_profile()
        
        # Same content should produce same hash
        assert profile1.profile_hash == profile2.profile_hash

    def test_images_captured_and_compressed(self, scraper):
        """Should capture and compress screenshots."""
        profile = scraper.scrape_profile()
        
        assert len(profile.images_b64) > 0
        assert len(profile.images_b64) <= scraper.config.ollama.max_images
        
        # Verify base64 encoding
        import base64
        for img_b64 in profile.images_b64:
            decoded = base64.b64decode(img_b64)
            assert len(decoded) > 0

    def test_early_stop_on_stable_scroll(self, config, app_selectors):
        """Should stop early if content doesn't change."""
        # Create hierarchy that returns same content
        hierarchy = """<?xml version="1.0" encoding="UTF-8"?>
<hierarchy>
  <node class="android.widget.TextView" text="Content" clickable="false" bounds="[100,100][500,200]"/>
</hierarchy>"""
        
        dm = DeviceManager(config)
        dm.d = MockDevice(hierarchies=[hierarchy, hierarchy, hierarchy])  # Same content 3 times
        scraper = ProfileScraper(dm, config, app_selectors)
        
        profile = scraper.scrape_profile()
        
        # Should stop after 2 stable scrolls (at step 2)
        # but still capture at least one screenshot
        assert len(profile.images_b64) >= 1

    def test_ui_chrome_filtered(self, config, app_selectors):
        """UI chrome elements should be filtered out."""
        hierarchy = """<?xml version="1.0" encoding="UTF-8"?>
<hierarchy>
  <node class="android.widget.TextView" text="5k" clickable="false" bounds="[100,100][500,200]"/>
  <node class="android.widget.TextView" text="●" clickable="false" bounds="[100,250][500,350]"/>
  <node class="android.widget.TextView" text="↑" clickable="false" bounds="[100,400][500,500]"/>
  <node class="android.widget.TextView" text="🏠" clickable="false" bounds="[100,550][500,650]"/>
  <node class="android.widget.TextView" text="Real profile content" clickable="false" bounds="[100,700][500,800]"/>
</hierarchy>"""
        
        dm = DeviceManager(config)
        dm.d = MockDevice(hierarchies=[hierarchy])
        scraper = ProfileScraper(dm, config, app_selectors)
        
        profile = scraper.scrape_profile()
        texts = profile.texts
        
        # UI chrome should be filtered
        assert "5k" not in texts
        assert "●" not in texts
        assert "↑" not in texts
        assert "🏠" not in texts
        assert "Real profile content" in texts