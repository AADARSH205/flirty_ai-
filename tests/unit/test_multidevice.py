"""Unit tests for multidevice module."""
import asyncio
from dataclasses import dataclass
from pathlib import Path

import pytest
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).parent.parent.parent / "src"))

from src.multidevice import MultiDeviceManager, DeviceConfig, DeviceStatus


class TestMultiDeviceManager:
    """Test MultiDeviceManager class."""

    @pytest.fixture
    def config(self):
        from src.config_loader import Config
        return Config()

    @pytest.fixture
    def base_selectors(self):
        return {}

    @pytest.fixture
    def base_storage_dir(self):
        return "/tmp/test_storage_dir"

    def test_add_device(self, config, base_selectors, base_storage_dir):
        manager = MultiDeviceManager(config, base_selectors, base_storage_dir)
        result = manager.add_device(
            device_config=DeviceConfig(
                device_id="device_1",
                name="Device One",
                connection_type="usb",
                host="",
                app="hinge",
                enabled=True,
                daily_limit=25,
                min_auto_score=7,
                storage_path=""
            )
        )
        assert result is True
        assert "device_1" in manager.devices

    def test_add_duplicate_device(self, config, base_selectors, base_storage_dir):
        manager = MultiDeviceManager(config, base_selectors, base_storage_dir)
        manager.add_device(
            device_config=DeviceConfig(
                device_id="device_1",
                name="Device One",
                connection_type="usb",
                host="",
                app="hinge",
                enabled=True,
                daily_limit=25,
                min_auto_score=7,
                storage_path=""
            )
        )
        result = manager.add_device(
            device_config=DeviceConfig(
                device_id="device_1",
                name="Device Two",
                connection_type="usb",
                host="",
                app="hinge",
                enabled=True,
                daily_limit=25,
                min_auto_score=7,
                storage_path=""
            )
        )
        assert result is False

    def test_remove_device(self, config, base_selectors, base_storage_dir):
        manager = MultiDeviceManager(config, base_selectors, base_storage_dir)
        manager.add_device(
            device_config=DeviceConfig(
                device_id="device_1",
                name="Device One",
                connection_type="usb",
                host="",
                app="hinge",
                enabled=True,
                daily_limit=25,
                min_auto_score=7,
                storage_path=""
            )
        )
        result = manager.remove_device("device_1")
        assert result is True
        assert "device_1" not in manager.devices

    def test_get_device_status(self, config, base_selectors, base_storage_dir):
        manager = MultiDeviceManager(config, base_selectors, base_storage_dir)
        manager.add_device(
            device_config=DeviceConfig(
                device_id="device_1",
                name="Device One",
                connection_type="usb",
                host="",
                app="hinge",
                enabled=True,
                daily_limit=25,
                min_auto_score=7,
                storage_path=""
            )
        )
        status = manager.get_device_status("device_1")
        assert status["device_id"] == "device_1"
        assert status["name"] == "Device One"
        assert status["status"] == DeviceStatus.DISCONNECTED.value
        assert status["app"] == "hinge"
        assert status["enabled"] is True
        assert status["action_count_today"] == 0
        assert status["last_error"] == ""

    def test_get_device_status_not_found(self, config, base_selectors, base_storage_dir):
        manager = MultiDeviceManager(config, base_selectors, base_storage_dir)
        status = manager.get_device_status("nonexistent")
        assert "error" in status
        assert status["error"] == "Device not found"

    def test_get_device_status_invalid_device_id(self, config, base_selectors, base_storage_dir):
        manager = MultiDeviceManager(config, base_selectors, base_storage_dir)
        status = manager.get_device_status("invalid_device_id")
        assert "error" in status
        assert status["error"] == "Device not found"

    def test_get_all_status_empty(self, config, base_selectors, base_storage_dir):
        manager = MultiDeviceManager(config, base_selectors, base_storage_dir)
        statuses = manager.get_all_status()
        assert isinstance(statuses, list)
        assert len(statuses) == 0

    def test_device_state_defaults(self, config, base_selectors, base_storage_dir):
        """Test DeviceState defaults when created via add_device."""
        manager = MultiDeviceManager(config, base_selectors, base_storage_dir)
        dc = DeviceConfig(
            device_id="d1", name="D1", connection_type="usb",
            host="", app="hinge", enabled=True,
            daily_limit=25, min_auto_score=7, storage_path=""
        )
        manager.add_device(device_config=dc)
        state = manager.devices["d1"]
        assert state.status == DeviceStatus.DISCONNECTED
        assert state.action_count_today == 0
        assert state.last_error == ""
        assert state.current_task is None

    def test_device_config_fields(self):
        """Test DeviceConfig field values."""
        from src.multidevice import DeviceConfig
        dc = DeviceConfig(
            device_id="test_id", name="Test", connection_type="usb",
            host="192.168.1.1", app="bumble",
            enabled=False, daily_limit=50, min_auto_score=5, storage_path=""
        )
        assert dc.device_id == "test_id"
        assert dc.name == "Test"
        assert dc.connection_type == "usb"
        assert dc.host == "192.168.1.1"
        assert dc.app == "bumble"
        assert dc.enabled is False
        assert dc.daily_limit == 50
        assert dc.min_auto_score == 5
        assert dc.storage_path == ""

    @pytest.mark.asyncio
    async def test_connect_device_usb_async(self, config):
        """Test connect_device via async pattern."""
        manager = MultiDeviceManager(config, {}, "/tmp/test_storage_dir")
        manager.add_device(
            device_config=DeviceConfig(
                device_id="device_1",
                name="Device One",
                connection_type="usb",
                host="",
                app="hinge",
                enabled=True,
                daily_limit=25,
                min_auto_score=7,
                storage_path=""
            )
        )
        with patch('src.multidevice.DeviceManager') as mock_dm_cls:
            mock_dm = MagicMock()
            mock_dm.connect_usb = MagicMock(return_value=None)
            mock_dm.keep_screen_on = MagicMock(return_value=None)
            class FakeInfo:
                serial = 'test'
                width = 1080
                height = 1920
                dpi = 320
            mock_dm.get_device_info = MagicMock(return_value=FakeInfo())
            mock_dm_cls.return_value = mock_dm
            with patch('src.multidevice.get_app_selectors') as mock_sel:
                mock_sel.return_value = {"like_button": "", "pass_button": "", "comment_input": "", "send_button": "", "ignore_texts": []}
                result = await manager.connect_device("device_1")
                assert result is True
                assert manager.devices["device_1"].status == DeviceStatus.CONNECTED

    @pytest.mark.asyncio
    async def test_connect_device_wireless_async(self, config):
        """Test connect_device wireless via async pattern."""
        manager = MultiDeviceManager(config, {}, "/tmp/test_storage_dir")
        manager.add_device(
            device_config=DeviceConfig(
                device_id="device_1",
                name="Device One",
                connection_type="wireless",
                host="192.168.1.100",
                app="hinge",
                enabled=True,
                daily_limit=25,
                min_auto_score=7,
                storage_path=""
            )
        )
        with patch('src.multidevice.DeviceManager') as mock_dm_cls:
            mock_dm = MagicMock()
            mock_dm.connect_wireless = MagicMock(return_value=None)
            mock_dm.keep_screen_on = MagicMock(return_value=None)
            class FakeInfo:
                serial = 'test'
                width = 1080
                height = 1920
                dpi = 320
            mock_dm.get_device_info = MagicMock(return_value=FakeInfo())
            mock_dm_cls.return_value = mock_dm
            with patch('src.multidevice.get_app_selectors') as mock_sel:
                mock_sel.return_value = {"like_button": "", "pass_button": "", "comment_input": "", "send_button": "", "ignore_texts": []}
                result = await manager.connect_device("device_1")
                assert result is True
                assert manager.devices["device_1"].status == DeviceStatus.CONNECTED

    @pytest.mark.asyncio
    async def test_scan_profile_async(self, config):
        """Test scan_profile via async pattern."""
        manager = MultiDeviceManager(config, {}, "/tmp/test_storage_dir")
        manager.add_device(
            device_config=DeviceConfig(
                device_id="device_1",
                name="Device One",
                connection_type="usb",
                host="",
                app="hinge",
                enabled=True,
                daily_limit=25,
                min_auto_score=7,
                storage_path=""
            )
        )
        with patch('src.multidevice.DeviceManager') as mock_dm_cls:
            mock_dm = MagicMock()
            mock_dm.connect_usb = MagicMock(return_value=None)
            mock_dm.keep_screen_on = MagicMock(return_value=None)
            class FakeInfo:
                serial = 'test'
                width = 1080
                height = 1920
                dpi = 320
            mock_dm.get_device_info = MagicMock(return_value=FakeInfo())
            mock_dm_cls.return_value = mock_dm
            with patch('src.multidevice.get_app_selectors') as mock_sel:
                mock_sel.return_value = {"like_button": "", "pass_button": "", "comment_input": "", "send_button": "", "ignore_texts": []}
                # Connect device first
                await manager.connect_device("device_1")
                result = await manager.scan_profile("device_1")
                assert result is not None