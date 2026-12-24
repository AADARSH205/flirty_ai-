"""Unit tests for async_device module."""
import asyncio
from unittest.mock import Mock, patch

import pytest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent / "src"))

from src.config_loader import Config
from src.async_device import AsyncDeviceManager, DeviceInfo


HIERARCHY_XML = """<?xml version="1.0" encoding="UTF-8"?>
<hierarchy>
  <node class="android.widget.TextView" text="I like dogs" clickable="false" bounds="[100,100][500,200]" resource-id="" content-desc=""/>
  <node class="android.widget.Button" text="Like" clickable="true" bounds="[100,500][300,600]" resource-id="co.hinge.app:id/like_button" content-desc="Like button"/>
</hierarchy>"""


class MockU2Device:
    """Mock uiautomator2 device for async tests."""

    def __init__(self):
        self.pressed = []
        self.swipe_calls = []
        self.clipboard = ""
        self.ime_enabled = False
        self.typed = []
        self._screen_on = True

    @property
    def info(self):
        return {
            "serial": "test_serial",
            "displayWidth": 1080,
            "displayHeight": 1920,
            "displayDensity": 320,
        }

    def window_size(self):
        return (1080, 1920)

    def dump_hierarchy(self, compressed=False):
        return HIERARCHY_XML

    def click(self, x, y):
        return True

    def swipe(self, sx, sy, ex, ey, duration=0.3):
        self.swipe_calls.append((sx, sy, ex, ey, duration))
        return True

    def screenshot(self):
        from PIL import Image
        return Image.new("RGB", (1080, 1920), color="white")

    def set_clipboard(self, text):
        self.clipboard = text

    def set_input_ime(self, enable):
        self.ime_enabled = enable

    def send_keys(self, text, clear=True):
        self.typed.append(text)
        return True

    def press(self, key):
        self.pressed.append(key)

    def shell(self, cmd):
        return ""

    def screen_on(self):
        self._screen_on = True


@pytest.fixture
def config():
    return Config()


@pytest.fixture
def mock_device():
    return MockU2Device()


class TestAsyncDeviceManager:
    """Test AsyncDeviceManager async methods."""

    def _make_manager(self, config, mock_device):
        dm = AsyncDeviceManager(config)
        dm._d = mock_device
        return dm

    def test_constructor_does_not_require_event_loop(self, config):
        """Regression: __init__ must not call asyncio.get_event_loop()."""
        dm = AsyncDeviceManager(config)
        assert dm._d is None
        assert dm._ime_was_enabled is False

    def test_get_device_info(self, config, mock_device):
        dm = self._make_manager(config, mock_device)
        info = asyncio.run(dm.get_device_info())
        assert isinstance(info, DeviceInfo)
        assert info.serial == "test_serial"
        assert info.width == 1080
        assert info.height == 1920
        assert info.dpi == 320

    def test_get_device_info_raises_when_not_connected(self, config):
        dm = AsyncDeviceManager(config)
        with pytest.raises(RuntimeError):
            asyncio.run(dm.get_device_info())

    def test_human_tap(self, config, mock_device):
        dm = self._make_manager(config, mock_device)
        result = asyncio.run(dm.human_tap((100, 100, 200, 200), jitter_px=10))
        assert result is True

    def test_human_tap_returns_false_when_not_connected(self, config):
        dm = AsyncDeviceManager(config)
        assert asyncio.run(dm.human_tap((0, 0, 10, 10))) is False

    def test_human_tap_stays_inside_bounds(self, config, mock_device):
        dm = self._make_manager(config, mock_device)
        bounds = (100, 100, 120, 120)
        for _ in range(20):
            assert asyncio.run(dm.human_tap(bounds, jitter_px=500)) is True

    def test_human_scroll_down(self, config, mock_device):
        dm = self._make_manager(config, mock_device)
        result = asyncio.run(dm.human_scroll_down())
        assert result is True
        assert len(mock_device.swipe_calls) == 1
        sx, sy, ex, ey, duration = mock_device.swipe_calls[0]
        # Scroll up: start Y below end Y
        assert sy > ey
        assert 0.28 <= duration <= 0.48

    def test_human_scroll_down_not_connected(self, config):
        dm = AsyncDeviceManager(config)
        assert asyncio.run(dm.human_scroll_down()) is False

    def test_type_text_safe_uses_fastinputime(self, config, mock_device):
        dm = self._make_manager(config, mock_device)
        result = asyncio.run(dm.type_text_safe("Hello world"))
        assert result is True
        assert mock_device.ime_enabled is True
        assert "Hello world" in mock_device.typed
        assert mock_device.clipboard == "Hello world"
        assert dm._ime_was_enabled is True

    def test_restore_ime(self, config, mock_device):
        dm = self._make_manager(config, mock_device)
        dm._ime_was_enabled = True
        asyncio.run(dm.restore_ime())
        assert mock_device.ime_enabled is False
        assert dm._ime_was_enabled is False

    def test_restore_ime_noop_when_not_enabled(self, config, mock_device):
        dm = self._make_manager(config, mock_device)
        asyncio.run(dm.restore_ime())
        assert mock_device.ime_enabled is False

    def test_keep_screen_on(self, config, mock_device):
        dm = self._make_manager(config, mock_device)
        asyncio.run(dm.keep_screen_on(True))
        asyncio.run(dm.keep_screen_on(False))

    def test_ensure_agent_responsive(self, config, mock_device):
        dm = self._make_manager(config, mock_device)
        assert asyncio.run(dm.ensure_agent_responsive()) is True

    def test_ensure_agent_responsive_not_connected(self, config):
        dm = AsyncDeviceManager(config)
        assert asyncio.run(dm.ensure_agent_responsive()) is False

    def test_screenshot(self, config, mock_device):
        from PIL import Image
        dm = self._make_manager(config, mock_device)
        img = asyncio.run(dm.screenshot())
        assert isinstance(img, Image.Image)

    def test_screenshot_raises_when_not_connected(self, config):
        dm = AsyncDeviceManager(config)
        with pytest.raises(RuntimeError):
            asyncio.run(dm.screenshot())

    def test_press_home(self, config, mock_device):
        dm = self._make_manager(config, mock_device)
        asyncio.run(dm.press_home())
        assert "home" in mock_device.pressed

    def test_press_back(self, config, mock_device):
        dm = self._make_manager(config, mock_device)
        asyncio.run(dm.press_back())
        assert "back" in mock_device.pressed

    def test_human_swipe_from_to(self, config, mock_device):
        dm = self._make_manager(config, mock_device)
        result = asyncio.run(dm.human_swipe_from_to((100, 800), (100, 200), 0.5))
        assert result is True
        assert mock_device.swipe_calls[0] == (100, 800, 100, 200, 0.5)

    def test_human_swipe_from_to_not_connected(self, config):
        dm = AsyncDeviceManager(config)
        assert asyncio.run(dm.human_swipe_from_to((0, 0), (0, 0), 0.5)) is False

    def test_dump_hierarchy(self, config, mock_device):
        dm = self._make_manager(config, mock_device)
        hierarchy = asyncio.run(dm.dump_hierarchy())
        assert isinstance(hierarchy, str)
        assert "like_button" in hierarchy

    def test_dump_hierarchy_empty_when_not_connected(self, config):
        dm = AsyncDeviceManager(config)
        assert asyncio.run(dm.dump_hierarchy()) == ""

    def test_find_element_by_resource_id(self, config, mock_device):
        dm = self._make_manager(config, mock_device)
        selectors = [
            {"resource_id": "co.hinge.app:id/like_button"},
            {"text_contains": "Like"},
        ]
        result = asyncio.run(dm.find_element(selectors, require_clickable=True))
        assert result is not None
        assert result["resource_id"] == "co.hinge.app:id/like_button"
        assert result["text"] == "Like"

    def test_find_element_ignores_non_clickable(self, config, mock_device):
        dm = self._make_manager(config, mock_device)
        selectors = [{"text_contains": "I like dogs"}]
        result = asyncio.run(dm.find_element(selectors, require_clickable=True))
        assert result is None

    def test_find_element_returns_none_when_not_connected(self, config):
        dm = AsyncDeviceManager(config)
        assert asyncio.run(dm.find_element([{"text_contains": "x"}])) is None

    def test_setup_check_structure(self, config, mock_device):
        dm = self._make_manager(config, mock_device)
        with patch("requests.get") as mock_get:
            mock_get.return_value = Mock(status_code=200, json=lambda: {"models": [{"name": "qwen3-vl:4b-instruct"}]})
            results = asyncio.run(dm.run_setup_check(
                "http://localhost:11434/api/chat", "qwen3-vl:4b-instruct"
            ))
        assert "adb_connected" in results
        assert "uiautomator2_responsive" in results
        assert "screen_size" in results
        assert "tap_injection_works" in results
        assert "ollama_reachable" in results
        assert "model_available" in results
        assert "errors" in results
        assert results["adb_connected"] is True
        assert results["ollama_reachable"] is True
        assert results["model_available"] is True

    def test_setup_check_adb_failure(self, config):
        dm = AsyncDeviceManager(config)
        dm._d = None
        with patch("requests.get") as mock_get:
            mock_get.return_value = Mock(status_code=200, json=lambda: {"models": []})
            results = asyncio.run(dm.run_setup_check(
                "http://localhost:11434/api/chat", "qwen3-vl:4b-instruct"
            ))
        assert results["adb_connected"] is False
        assert len(results["errors"]) > 0

    def test_cleanup_restores_ime(self, config, mock_device):
        dm = self._make_manager(config, mock_device)
        dm._ime_was_enabled = True
        asyncio.run(dm.cleanup())
        assert mock_device.ime_enabled is False
