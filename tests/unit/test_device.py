"""Unit tests for device module."""
import pytest
from unittest.mock import Mock, MagicMock, patch
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent.parent / "src"))

from src.device import DeviceManager, DeviceInfo
from src.config_loader import Config


@pytest.fixture
def config():
    """Default test configuration."""
    return Config()


class MockDevice:
    """Mock uiautomator2 device."""
    def __init__(self, hierarchy_xml="", info=None, window_size=(1080, 1920)):
        self._hierarchy = hierarchy_xml
        self._info = info or {
            "serial": "test_serial",
            "displayWidth": 1080,
            "displayHeight": 1920,
            "displayDensity": 320
        }
        self._window_size = window_size
        self._input_ime = False
        self._clipboard = ""
        self._screen_on = True

    @property
    def info(self):
        return self._info

    def window_size(self):
        return self._window_size

    def dump_hierarchy(self, compressed=False):
        return self._hierarchy

    def click(self, x, y):
        return True

    def swipe(self, sx, sy, ex, ey, duration):
        return True

    def set_clipboard(self, text):
        self._clipboard = text

    def set_input_ime(self, enable):
        self._input_ime = enable

    def send_keys(self, text, clear=True):
        return True

    def press(self, key):
        return True

    def screenshot(self):
        from PIL import Image
        return Image.new('RGB', self._window_size, color='white')

    def shell(self, cmd):
        return ""

    def screen_on(self):
        self._screen_on = True

    @property
    def agent_alive(self):
        return True


class TestDeviceManager:
    """Test DeviceManager class."""

    @pytest.fixture
    def config(self):
        return Config()

    @pytest.fixture
    def device_manager(self, config):
        dm = DeviceManager(config)
        dm.d = MockDevice()
        return dm

    def test_connect_usb(self, config):
        with patch('uiautomator2.connect') as mock_connect:
            mock_connect.return_value = MockDevice()
            dm = DeviceManager(config)
            device = dm.connect_usb()
            assert device is not None
            mock_connect.assert_called_once()

    def test_connect_wireless(self, config):
        with patch('uiautomator2.connect') as mock_connect, \
             patch('subprocess.run') as mock_run:
            mock_connect.return_value = MockDevice()
            dm = DeviceManager(config)
            device = dm.connect_wireless("192.168.1.100", 5555)
            assert device is not None
            mock_run.assert_called_once()
            mock_connect.assert_called_once()

    def test_get_device_info(self, device_manager):
        info = device_manager.get_device_info()
        assert isinstance(info, DeviceInfo)
        assert info.serial == "test_serial"
        assert info.width == 1080
        assert info.height == 1920
        assert info.dpi == 320

    def test_human_tap(self, device_manager):
        bounds = (100, 100, 200, 200)
        result = device_manager.human_tap(bounds, jitter_px=10)
        assert result is True

    def test_human_scroll_down(self, device_manager):
        result = device_manager.human_scroll_down()
        assert result is True

    def test_type_text_safe_fastinputime(self, device_manager):
        result = device_manager.type_text_safe("Hello world")
        assert result is True
        assert device_manager._ime_was_enabled is True

    def test_restore_ime(self, device_manager):
        device_manager._ime_was_enabled = True
        device_manager.restore_ime()
        assert device_manager._ime_was_enabled is False

    def test_keep_screen_on(self, device_manager):
        device_manager.keep_screen_on(True)
        device_manager.keep_screen_on(False)

    def test_ensure_agent_responsive(self, device_manager):
        result = device_manager.ensure_agent_responsive()
        assert result is True

    def test_screenshot(self, device_manager):
        img = device_manager.screenshot()
        from PIL import Image
        assert isinstance(img, Image.Image)

    def test_press_back(self, device_manager):
        device_manager.press_back()  # Should not raise

    def test_dump_hierarchy(self, device_manager):
        hierarchy = device_manager.dump_hierarchy()
        assert isinstance(hierarchy, str)


class TestFindElement:
    """Test find_element priority ordering."""

    @pytest.fixture
    def hierarchy_with_bio_like(self):
        return """<?xml version="1.0" encoding="UTF-8"?>
<hierarchy>
  <node class="android.widget.TextView" text="I like dogs and cats" clickable="false" bounds="[100,100][500,200]" resource-id="" content-desc=""/>
  <node class="android.widget.Button" text="Like" clickable="true" bounds="[100,500][300,600]" resource-id="co.hinge.app:id/like_button" content-desc="Like button"/>
  <node class="android.widget.Button" text="Pass" clickable="true" bounds="[400,500][600,600]" resource-id="co.hinge.app:id/pass_button" content-desc="Pass button"/>
</hierarchy>"""

    @pytest.fixture
    def device_manager(self, config, hierarchy_with_bio_like):
        dm = DeviceManager(config)
        dm.d = MockDevice(hierarchy_xml=hierarchy_with_bio_like)
        return dm

    def test_priority_resource_id_over_text(self, device_manager):
        """Resource ID match should win over text_contains match."""
        selectors = [
            {"resource_id": "co.hinge.app:id/like_button"},
            {"text_contains": "Like"},
        ]
        result = device_manager.find_element(selectors, require_clickable=True)
        assert result is not None
        assert result["resource_id"] == "co.hinge.app:id/like_button"
        assert result["text"] == "Like"

    def test_ignores_non_clickable_bio_text(self, device_manager):
        """Should not match 'I like dogs' because clickable=false."""
        selectors = [
            {"text_contains": "like"},
        ]
        result = device_manager.find_element(selectors, require_clickable=True)
        # Should find the actual Like button, not the bio text
        assert result is not None
        assert result["text"] == "Like"
        assert result["clickable"] is True or result["resource_id"] == "co.hinge.app:id/like_button"

    def test_content_desc_priority(self, device_manager):
        """Content description should work as fallback."""
        selectors = [
            {"resource_id": "nonexistent"},
            {"content_desc_contains": "Like"},
        ]
        result = device_manager.find_element(selectors, require_clickable=True)
        assert result is not None
        assert "Like" in result["content_desc"]

    def test_require_clickable_false_for_input(self, device_manager):
        """Input fields may not be clickable but focusable."""
        hierarchy = """<?xml version="1.0" encoding="UTF-8"?>
<hierarchy>
  <node class="android.widget.EditText" text="" clickable="false" focusable="true" bounds="[100,700][500,800]" resource-id="co.hinge.app:id/comment_input" content-desc="Add a comment"/>
</hierarchy>"""
        device_manager.d = MockDevice(hierarchy_xml=hierarchy)
        
        selectors = [
            {"resource_id": "co.hinge.app:id/comment_input"},
            {"class": "android.widget.EditText"},
        ]
        result = device_manager.find_element(selectors, require_clickable=False)
        assert result is not None
        assert result["class"] == "android.widget.EditText"


class TestSetupCheck:
    """Test run_setup_check method."""

    @pytest.fixture
    def device_manager(self, config):
        dm = DeviceManager(config)
        dm.d = MockDevice()
        return dm

    def test_setup_check_structure(self, device_manager):
        results = device_manager.run_setup_check(
            "http://localhost:11434/api/chat",
            "qwen3-vl:4b-instruct"
        )
        
        assert "adb_connected" in results
        assert "uiautomator2_responsive" in results
        assert "screen_size" in results
        assert "tap_injection_works" in results
        assert "ollama_reachable" in results
        assert "model_available" in results
        assert "errors" in results
        assert isinstance(results["errors"], list)

    def test_setup_check_adb_failure(self, config):
        dm = DeviceManager(config)
        dm.d = None
        results = dm.run_setup_check("http://localhost:11434/api/chat", "test-model")
        
        assert results["adb_connected"] is False
        assert "Device not connected" in results["errors"]