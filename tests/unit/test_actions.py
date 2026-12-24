"""Unit tests for actions module."""
import pytest
from unittest.mock import Mock, MagicMock, patch
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent.parent / "src"))

from src.actions import ActionExecutor, ActionResult
from src.device import DeviceManager
from src.storage import Storage
from src.config_loader import Config
import tempfile


class MockStorage:
    """Mock storage for action tests."""
    def __init__(self):
        self._counts = {}

    def get_today_action_count(self, app):
        return self._counts.get(app, 0)

    def increment(self, app):
        self._counts[app] = self._counts.get(app, 0) + 1


# Module-level elements dict so tests can share it
_MOCK_ELEMENTS = {}

def reset_mock_elements():
    """Reset the shared elements dict for test isolation."""
    _MOCK_ELEMENTS.clear()

def create_mock_device():
    """Create a MagicMock device with all required methods."""
    mock = MagicMock()
    mock._clipboard = ""
    mock._input_ime = False
    mock._window_size = (1080, 1920)
    
    # Valid XML hierarchy for testing - includes both Hinge and Bumble elements
    valid_hierarchy = """<?xml version="1.0" encoding="UTF-8"?>
<hierarchy>
  <node class="android.widget.FrameLayout" bounds="[0,0][1080,1920]">
    <node class="android.widget.Button" text="Like" clickable="true" bounds="[100,500][200,600]" resource-id="co.hinge.app:id/like_button" content-desc="Like button"/>
    <node class="android.widget.Button" text="Pass" clickable="true" bounds="[400,500][600,600]" resource-id="co.hinge.app:id/pass_button" content-desc="Pass button"/>
    <node class="android.widget.EditText" text="" clickable="false" focusable="true" bounds="[100,700][500,800]" resource-id="co.hinge.app:id/comment_input" content-desc="Add a comment"/>
    <node class="android.widget.Button" text="Send" clickable="true" bounds="[500,700][600,800]" resource-id="co.hinge.app:id/send_button" content-desc="Send button"/>
    <node class="android.widget.Button" text="Like" clickable="true" bounds="[100,500][200,600]" resource-id="com.bumble.app:id/like_button" content-desc="Like button"/>
    <node class="android.widget.Button" text="Pass" clickable="true" bounds="[400,500][600,600]" resource-id="com.bumble.app:id/pass_button" content-desc="Pass button"/>
    <node class="android.widget.EditText" text="" clickable="false" focusable="true" bounds="[100,700][500,800]" resource-id="com.bumble.app:id/comment_input" content-desc="Add a comment"/>
    <node class="android.widget.Button" text="Send" clickable="true" bounds="[500,700][600,800]" resource-id="com.bumble.app:id/send_button" content-desc="Send button"/>
  </node>
</hierarchy>"""
    
    # Configure default return values
    mock.window_size.return_value = (1080, 1920)
    mock.dump_hierarchy.return_value = valid_hierarchy
    mock.human_tap.return_value = True
    mock.type_text_safe.return_value = True
    mock.press_back.return_value = True
    mock.ensure_agent_responsive.return_value = True
    mock.set_clipboard.return_value = None
    mock.human_swipe_right.return_value = True
    mock.human_swipe_left.return_value = True
    mock.screenshot.return_value = Mock()
    mock.keep_screen_on.return_value = None
    mock.restore_ime.return_value = None
    mock.d = mock  # For device.d.d access pattern
    
    # Use module-level elements dict
    mock._elements = _MOCK_ELEMENTS
    
    def find_element_side_effect(selector_cfg, require_clickable=True):
        for sel in selector_cfg:
            if "resource_id" in sel:
                rid = sel["resource_id"]
                if rid in _MOCK_ELEMENTS:
                    return _MOCK_ELEMENTS[rid]
        return None
    mock.find_element.side_effect = find_element_side_effect
    
    return mock


class TestActionExecutor:
    """Test ActionExecutor class."""

    @pytest.fixture
    def config(self):
        config = Config()
        config.safety.daily_action_limit = 25
        config.safety.tap_jitter_px = 18
        return config

    @pytest.fixture
    def device(self, config):
        dm = DeviceManager(config)
        dm.d = create_mock_device()
        return dm

    @pytest.fixture
    def storage(self):
        return MockStorage()

    @pytest.fixture
    def hinge_selectors(self):
        return {
            "like_button": [{"resource_id": "co.hinge.app:id/like_button"}],
            "pass_button": [{"resource_id": "co.hinge.app:id/pass_button"}],
            "comment_input": [{"resource_id": "co.hinge.app:id/comment_input"}],
            "send_button": [{"resource_id": "co.hinge.app:id/send_button"}],
            "ignore_texts": []
        }

    @pytest.fixture
    def bumble_selectors(self):
        return {
            "like_button": [{"resource_id": "com.bumble.app:id/like_button"}],
            "pass_button": [{"resource_id": "com.bumble.app:id/pass_button"}],
            "comment_input": [{"resource_id": "com.bumble.app:id/comment_input"}],
            "send_button": [{"resource_id": "com.bumble.app:id/send_button"}],
            "ignore_texts": []
        }

    @pytest.fixture
    def tinder_selectors(self):
        return {
            "like_button": [{"content_desc_contains": "Swipe right"}],
            "pass_button": [{"content_desc_contains": "Swipe left"}],
            "comment_input": [{"resource_id": "com.tinder:id/send_message_input"}],
            "send_button": [{"resource_id": "com.tinder:id/message_send_button"}],
            "ignore_texts": []
        }

    def test_tinder_like_flow(self, config, device, storage, tinder_selectors):
        """Tinder: Like swipes right immediately, no comment input."""
        _MOCK_ELEMENTS.clear()
        _MOCK_ELEMENTS.update({})
        
        executor = ActionExecutor(device, config, tinder_selectors, storage)
        config.app = "tinder"
        
        # Test copilot mode
        result = executor.execute_like_with_opener("Great profile!", auto_send=False)
        
        assert result.success is True
        assert result.action == "like"
        assert "Tinder" in result.message
        assert "clipboard" in result.message.lower()

    def test_tinder_auto_mode(self, config, device, storage, tinder_selectors):
        """Tinder auto mode should work without send button."""
        _MOCK_ELEMENTS.clear()
        
        executor = ActionExecutor(device, config, tinder_selectors, storage)
        config.app = "tinder"
        
        result = executor.execute_like_with_opener("Great profile!", auto_send=True)
        
        assert result.success is True
        assert "Tinder" in result.message
        assert "clipboard" in result.message.lower()

    def test_hinge_like_flow(self, config, device, storage, hinge_selectors):
        """Hinge: Like -> comment input -> type opener."""
        # Setup mock elements
        _MOCK_ELEMENTS.clear()
        _MOCK_ELEMENTS.update({
            "co.hinge.app:id/like_button": {"bounds": (100, 500, 200, 600), "resource_id": "co.hinge.app:id/like_button"},
            "co.hinge.app:id/comment_input": {"bounds": (100, 700, 500, 800), "resource_id": "co.hinge.app:id/comment_input"},
            "co.hinge.app:id/send_button": {"bounds": (500, 700, 600, 800), "resource_id": "co.hinge.app:id/send_button"},
        })
        
        executor = ActionExecutor(device, config, hinge_selectors, storage)
        config.app = "hinge"
        
        # Test copilot mode (auto_send=False)
        result = executor.execute_like_with_opener("Great profile!", auto_send=False)
        
        assert result.success is True
        assert result.action == "like"
        assert "Opener typed" in result.message

    def test_bumble_like_flow(self, config, device, storage, bumble_selectors):
        """Bumble: Like swipes right immediately, no comment input."""
        _MOCK_ELEMENTS.clear()
        _MOCK_ELEMENTS.update({
            "com.bumble.app:id/like_button": {"bounds": (100, 500, 200, 600), "resource_id": "com.bumble.app:id/like_button"},
        })
        
        executor = ActionExecutor(device, config, bumble_selectors, storage)
        config.app = "bumble"
        
        # Test copilot mode
        result = executor.execute_like_with_opener("Great profile!", auto_send=False)
        
        assert result.success is True
        assert result.action == "like"
        assert "Bumble" in result.message
        assert "clipboard" in result.message.lower()

    def test_bumble_auto_mode(self, config, device, storage, bumble_selectors):
        """Bumble auto mode should work without send button."""
        _MOCK_ELEMENTS.clear()
        _MOCK_ELEMENTS.update({
            "com.bumble.app:id/like_button": {"bounds": (100, 500, 200, 600), "resource_id": "com.bumble.app:id/like_button"},
        })
        
        executor = ActionExecutor(device, config, bumble_selectors, storage)
        config.app = "bumble"
        
        result = executor.execute_like_with_opener("Great profile!", auto_send=True)
        
        assert result.success is True
        assert "Sent automatically" in result.message or "clipboard" in result.message.lower()

    def test_daily_limit_enforced(self, config, device, storage, hinge_selectors):
        """Daily limit should block both like and pass."""
        _MOCK_ELEMENTS.clear()
        _MOCK_ELEMENTS.update({
            "co.hinge.app:id/like_button": {"bounds": (100, 500, 200, 600)},
            "co.hinge.app:id/pass_button": {"bounds": (300, 500, 400, 600)},
        })
        
        executor = ActionExecutor(device, config, hinge_selectors, storage)
        config.app = "hinge"
        
        # Simulate limit reached
        storage._counts["hinge"] = 25
        
        # Like should be blocked
        like_result = executor.execute_like_with_opener("Test", auto_send=False)
        assert like_result.success is False
        assert "Daily limit reached" in like_result.message
        
        # Pass should also be blocked
        pass_result = executor.execute_pass()
        assert pass_result.success is False
        assert "Daily limit reached" in pass_result.message

    def test_pass_checks_daily_limit(self, config, device, storage, hinge_selectors):
        """Execute pass should check daily limit."""
        _MOCK_ELEMENTS.clear()
        _MOCK_ELEMENTS.update({
            "co.hinge.app:id/pass_button": {"bounds": (300, 500, 400, 600)},
        })
        
        executor = ActionExecutor(device, config, hinge_selectors, storage)
        config.app = "hinge"
        
        storage._counts["hinge"] = 25
        
        result = executor.execute_pass()
        assert result.success is False
        assert "Daily limit reached" in result.message

    def test_consecutive_failures_tracked(self, config, device, storage, hinge_selectors):
        """Consecutive failures should be tracked for auto mode abort."""
        _MOCK_ELEMENTS.clear()
        _MOCK_ELEMENTS.update({
            "co.hinge.app:id/like_button": {"bounds": (100, 500, 200, 600)},
        })
        
        # Make human_tap fail
        device.human_tap = Mock(return_value=False)
        
        executor = ActionExecutor(device, config, hinge_selectors, storage)
        config.app = "hinge"
        
        # Fail 3 times
        for _ in range(3):
            result = executor.execute_like_with_opener("Test", auto_send=True)
            assert result.success is False
        
        # Should abort auto mode
        assert executor.should_abort_auto_mode() is True

    def test_break_scheduling(self, config, device, storage, hinge_selectors):
        """Break scheduling should work correctly."""
        executor = ActionExecutor(device, config, hinge_selectors, storage)
        
        # Should not break at 0
        assert executor.check_break_needed(0) is False
        
        # Should break at 10 (default break_every_n_actions)
        assert executor.check_break_needed(10) is True
        
        # Should not break at 11
        assert executor.check_break_needed(11) is False
        
        # Should break at 20
        assert executor.check_break_needed(20) is True

    def test_wait_between_profiles(self, config, device, storage, hinge_selectors):
        """Wait between profiles should sleep for random duration."""
        executor = ActionExecutor(device, config, hinge_selectors, storage)
        
        # Should not raise
        executor.wait_between_profiles()

    def test_take_break(self, config, device, storage, hinge_selectors):
        """Take break should sleep for configured duration."""
        executor = ActionExecutor(device, config, hinge_selectors, storage)
        
        # Should not raise
        executor.take_break()


class TestActionResult:
    """Test ActionResult dataclass."""

    def test_action_result_creation(self):
        result = ActionResult(
            success=True,
            action="like",
            message="Success",
            opener_used="Test opener"
        )
        
        assert result.success is True
        assert result.action == "like"
        assert result.message == "Success"
        assert result.opener_used == "Test opener"

    def test_action_result_without_opener(self):
        result = ActionResult(
            success=False,
            action="pass",
            message="Failed"
        )
        
        assert result.opener_used is None