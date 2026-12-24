"""Multi-Device Manager for Dating Copilot."""
from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass, field
from datetime import datetime, date
from enum import Enum
from pathlib import Path
from typing import Any, Optional
import uuid

from .device import DeviceManager
from .config_loader import Config, get_app_selectors
from .storage import Storage
from .scraper import ProfileScraper
from .ai_engine import AIEngine
from .actions import ActionExecutor


class DeviceStatus(Enum):
    """Device connection status."""
    DISCONNECTED = "disconnected"
    CONNECTING = "connecting"
    CONNECTED = "connected"
    ERROR = "error"
    RECONNECTING = "reconnecting"


@dataclass
class DeviceConfig:
    """Configuration for a single device."""
    device_id: str
    name: str
    connection_type: str  # "usb" or "wireless"
    host: str = ""  # For wireless: IP:port
    app: str = "hinge"
    enabled: bool = True
    daily_limit: int = 25
    min_auto_score: int = 7
    # Per-device storage path
    storage_path: str = ""


@dataclass
class DeviceState:
    """Runtime state for a device."""
    config: DeviceConfig
    status: DeviceStatus = DeviceStatus.DISCONNECTED
    device_manager: Any = None
    scraper: Any = None
    ai_engine: Any = None
    action_executor: Any = None
    storage: Any = None
    last_error: str = ""
    last_activity: datetime = field(default_factory=datetime.now)
    action_count_today: int = 0
    current_task: Optional[asyncio.Task] = None


class MultiDeviceManager:
    """Manages multiple Android devices for parallel operation."""
    
    def __init__(self, base_config: Config, base_selectors: dict[str, Any], base_storage_dir: str):
        self.base_config = base_config
        self.base_selectors = base_selectors
        self.base_storage_dir = base_storage_dir
        self.devices: dict[str, DeviceState] = {}
        self._running = False
        self._shutdown_event = asyncio.Event()
    
    def add_device(self, device_config: DeviceConfig) -> bool:
        """Add a new device to the manager."""
        if device_config.device_id in self.devices:
            return False
        
        # Create device-specific storage directory
        storage_path = device_config.storage_path or os.path.join(self.base_storage_dir, device_config.device_id)
        os.makedirs(storage_path, exist_ok=True)
        
        state = DeviceState(
            config=device_config,
            status=DeviceStatus.DISCONNECTED,
        )
        self.devices[device_config.device_id] = state
        return True
    
    def remove_device(self, device_id: str) -> bool:
        """Remove a device from the manager."""
        if device_id in self.devices:
            # Stop if running
            state = self.devices[device_id]
            if state.current_task:
                state.current_task.cancel()
            del self.devices[device_id]
            return True
        return False
    
    async def connect_device(self, device_id: str) -> bool:
        """Connect to a specific device."""
        state = self.devices.get(device_id)
        if not state:
            return False
        
        state.status = DeviceStatus.CONNECTING
        state.last_error = ""
        
        try:
            # Create device manager
            device_manager = DeviceManager(self.base_config)
            
            if state.config.connection_type == "wireless":
                device_manager.connect_wireless(state.config.host)
            else:
                device_manager.connect_usb()
            
            # Verify connection
            device_manager.keep_screen_on(True)
            info = device_manager.get_device_info()
            
            # Initialize components
            device_storage_path = state.config.storage_path or os.path.join(self.base_storage_dir, device_id)
            device_storage = Storage(Path(device_storage_path))
            app_selectors = get_app_selectors(self.base_selectors, state.config.app)
            scraper = ProfileScraper(device_manager, self.base_config, app_selectors)
            ai_engine = None  # Will be created per-scan or shared
            action_executor = ActionExecutor(device_manager, self.base_config, app_selectors, device_storage)
            
            state.device_manager = device_manager
            state.scraper = scraper
            state.ai_engine = None  # Shared AI engine
            state.action_executor = action_executor
            state.storage = device_storage
            state.status = DeviceStatus.CONNECTED
            state.last_activity = datetime.now()
            
            return True
            
        except Exception as e:
            state.status = DeviceStatus.ERROR
            state.last_error = str(e)
            return False
    
    async def disconnect_device(self, device_id: str) -> bool:
        """Disconnect a specific device."""
        state = self.devices.get(device_id)
        if not state or not state.device_manager:
            return False
        
        try:
            state.device_manager.keep_screen_on(False)
            state.device_manager.restore_ime()
            state.device_manager = None
            state.scraper = None
            state.action_executor = None
            state.storage = None
            state.status = DeviceStatus.DISCONNECTED
            return True
        except Exception:
            state.status = DeviceStatus.ERROR
            return False
    
    async def start_all(self):
        """Start all enabled devices."""
        self._running = True
        self._shutdown_event.clear()
        
        # Connect all enabled devices
        for device_id, state in self.devices.items():
            if state.config.enabled:
                await self.connect_device(device_id)
        
        # Start main loop
        await self._main_loop()
    
    async def stop_all(self):
        """Stop all devices."""
        self._running = False
        self._shutdown_event.set()
        
        # Cancel all tasks
        for state in self.devices.values():
            if state.current_task:
                state.current_task.cancel()
        
        # Disconnect all
        for device_id in list(self.devices.keys()):
            await self.disconnect_device(device_id)
    
    async def _main_loop(self):
        """Main coordination loop."""
        while self._running:
            try:
                await asyncio.sleep(1)
                
                # Check for devices that need reconnection
                for device_id, state in self.devices.items():
                    if state.config.enabled and state.status == DeviceStatus.ERROR:
                        # Attempt reconnection
                        await asyncio.sleep(5)
                        if self._running:
                            await self.connect_device(device_id)
                
            except asyncio.CancelledError:
                break
            except Exception as e:
                pass  # Log error
    
    async def scan_profile(self, device_id: str) -> dict:
        """Scan a profile on a specific device."""
        state = self.devices.get(device_id)
        if not state or state.status != DeviceStatus.CONNECTED:
            return {"error": "Device not connected"}
        
        try:
            # This would integrate with the AI engine
            # For now, return mock
            return {"status": "scanned", "device_id": device_id}
        except Exception as e:
            return {"error": str(e)}
    
    def get_device_status(self, device_id: str) -> dict:
        """Get status of a specific device."""
        state = self.devices.get(device_id)
        if not state:
            return {"error": "Device not found"}
        
        return {
            "device_id": state.config.device_id,
            "name": state.config.name,
            "status": state.status.value,
            "app": state.config.app,
            "enabled": state.config.enabled,
            "last_activity": state.last_activity.isoformat() if state.last_activity else None,
            "action_count_today": state.action_count_today,
            "last_error": state.last_error,
        }
    
    def get_all_status(self) -> list[dict]:
        """Get status of all devices."""
        return [self.get_device_status(did) for did in self.devices.keys()]


# Device Pool for simple parallel operations
class DevicePool:
    """Simple pool for running operations across multiple devices."""
    
    def __init__(self, multi_manager: MultiDeviceManager):
        self.manager = multi_manager
    
    async def scan_all(self) -> dict[str, dict]:
        """Scan profile on all connected devices."""
        tasks = []
        for device_id, state in self.manager.devices.items():
            if state.status == DeviceStatus.CONNECTED:
                tasks.append(self._scan_device(device_id))
        
        results = await asyncio.gather(*tasks, return_exceptions=True)
        return {
            device_id: result if not isinstance(result, Exception) else {"error": str(result)}
            for device_id, result in zip(
                [d for d, s in self.manager.devices.items() if s.status == DeviceStatus.CONNECTED],
                results
            )
        }
    
    async def _scan_device(self, device_id: str) -> dict:
        """Scan a single device."""
        state = self.manager.devices.get(device_id)
        if not state or not state.scraper:
            return {"error": "Device not ready"}
        
        try:
            profile = state.scraper.scrape_profile()
            return {
                "device_id": device_id,
                "profile_hash": profile.profile_hash,
                "text_count": len(profile.texts),
                "image_count": len(profile.images_b64),
            }
        except Exception as e:
            return {"error": str(e)}


