"""Async uiautomator2 device wrapper with humanized gestures and HyperOS safety."""
from __future__ import annotations

import asyncio
import atexit
import random
import re
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, Optional

import uiautomator2 as u2
from PIL import Image

from .config_loader import Config


@dataclass
class DeviceInfo:
    serial: str
    width: int
    height: int
    dpi: int


class AsyncDeviceManager:
    """Async wrapper for uiautomator2 with humanized gestures and HyperOS safety."""
    
    def __init__(self, config: Config, max_workers: int = 4):
        self.config = config
        self._d: Optional[u2.Device] = None
        self._ime_was_enabled = False
        self._cleanup_registered = False
        self._executor = ThreadPoolExecutor(max_workers=max_workers)
    
    async def __aenter__(self):
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.cleanup()
    
    def _run_sync(self, func, *args, **kwargs):
        """Run a synchronous function in the thread pool."""
        loop = asyncio.get_running_loop()
        return loop.run_in_executor(self._executor, lambda: func(*args, **kwargs))
    
    async def connect_usb(self) -> 'AsyncDeviceManager':
        """Connect via USB."""
        self._d = await self._run_sync(u2.connect)
        self._setup_hooks()
        return self
    
    async def connect_wireless(self, ip: str, port: int = 5555) -> 'AsyncDeviceManager':
        """Connect via Wireless ADB. Runs `adb connect` first for macOS compatibility."""
        try:
            await self._run_sync(
                subprocess.run,
                ["adb", "connect", f"{ip}:{5555}"],
                check=False,
                capture_output=True,
                timeout=10
            )
        except Exception:
            pass  # Non-fatal, u2.connect might still work
        
        self._d = await self._run_sync(u2.connect, f"{ip}:{5555}")
        self._setup_hooks()
        return self
    
    def _setup_hooks(self) -> None:
        """Register cleanup hooks for IME restoration."""
        if self._cleanup_registered:
            return
        
        def cleanup():
            self.restore_ime()
            self.keep_screen_on(False)
        
        def signal_handler(signum, frame):
            cleanup()
            sys.exit(130 if signum == signal.SIGINT else 143)
        
        atexit.register(cleanup)
        signal.signal(signal.SIGINT, signal_handler)
        signal.signal(signal.SIGTERM, signal_handler)
        self._cleanup_registered = True
    
    async def get_device_info(self) -> 'DeviceInfo':
        """Get device info including screen size."""
        if not self._d:
            raise RuntimeError("Device not connected")
        
        info = await self._run_sync(lambda: self._d.info)
        return DeviceInfo(
            serial=info.get("serial", "unknown"),
            width=info.get("displayWidth", 0),
            height=info.get("displayHeight", 0),
            dpi=info.get("displayDensity", 0),
        )
    
    async def run_setup_check(self, ollama_url: str, model_name: str) -> dict[str, Any]:
        """Run 4-point diagnostic check. Returns results even if ADB fails."""
        import requests
        
        results = {
            "adb_connected": False,
            "uiautomator2_responsive": False,
            "screen_size": None,
            "tap_injection_works": False,
            "ollama_reachable": False,
            "model_available": False,
            "errors": [],
        }
        
        # 1. ADB connectivity
        adb_ok = False
        if self._d:
            try:
                await self._run_sync(lambda: self._d.info)
                results["adb_connected"] = True
                adb_ok = True
            except Exception as e:
                results["errors"].append(f"ADB check failed: {e}")
        
        # 2. uiautomator2 agent + screen size
        if adb_ok:
            try:
                info = await self._run_sync(lambda: self._d.info)
                results["uiautomator2_responsive"] = True
                results["screen_size"] = f"{info.get('displayWidth', '?')}x{info.get('displayHeight', '?')}"
            except Exception as e:
                results["errors"].append(f"uiautomator2 check failed: {e}")
        
        # 3. Tap injection permission test (HyperOS INJECT_EVENTS)
        if adb_ok:
            try:
                w, h = await self._run_sync(self._d.window_size)
                test_x, test_y = min(5, w - 1), min(5, h - 1)
                await self._run_sync(self._d.click, test_x, test_y)
                results["tap_injection_works"] = True
            except Exception as e:
                err_str = str(e)
                if "INJECT_EVENTS" in err_str or "SecurityException" in err_str:
                    results["errors"].append(
                        "HyperOS tap injection blocked. Fix:\n"
                        "  1. Settings > Developer options\n"
                        "  2. Enable 'USB debugging (Security settings)'\n"
                        "  3. Enable 'Install via USB'\n"
                        "  4. Restart phone and reconnect ADB"
                    )
                else:
                    results["errors"].append(f"Tap test failed: {e}")
        
        # 4. Ollama connectivity
        try:
            import requests
            base_url = ollama_url.replace('/api/chat', '')
            resp = await self._run_sync(
                requests.get,
                f"{base_url}/api/tags",
                timeout=5
            )
            if resp.status_code == 200:
                results["ollama_reachable"] = True
                models = resp.json().get("models", [])
                results["model_available"] = any(model_name in m.get("name", "") for m in models)
                if not results["model_available"]:
                    results["errors"].append(f"Model '{model_name}' not pulled. Run: ollama pull {model_name}")
            else:
                results["errors"].append(f"Ollama API returned status {resp.status_code}")
        except requests.Timeout:
            results["errors"].append("Ollama check timed out (5s). Is ollama serve running?")
        except requests.ConnectionError:
            results["errors"].append(f"Cannot connect to Ollama at {base_url}. Run: ollama serve")
        except Exception as e:
            results["errors"].append(f"Ollama check failed: {e}")
        
        return results
    
    async def find_element(self, selector_cfg: list[dict[str, Any]], require_clickable: bool = True) -> Optional[dict[str, Any]]:
        """Find element by priority selectors (async)."""
        if not self._d:
            return None
        
        hierarchy = await self._run_sync(self._d.dump_hierarchy, compressed=False)
        
        import xml.etree.ElementTree as ET
        root = ET.fromstring(hierarchy)
        
        def match_node(node: ET.Element, criteria: dict[str, Any]) -> bool:
            if "resource_id" in criteria and node.get("resource-id") != criteria["resource_id"]:
                return False
            if "content_desc_contains" in criteria:
                desc = node.get("content-desc", "")
                if criteria["content_desc_contains"].lower() not in desc.lower():
                    return False
            if "text_contains" in criteria:
                text = node.get("text", "")
                if criteria["text_contains"].lower() not in text.lower():
                    return False
            if "class" in criteria and node.get("class") != criteria["class"]:
                return False
            if require_clickable and node.get("clickable", "false") != "true":
                return False
            return True
        
        def parse_bounds(bounds_str: str) -> tuple[int, int, int, int]:
            match = re.match(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", bounds_str)
            if match:
                return tuple(map(int, match.groups()))
            return (0, 0, 0, 0)
        
        def search_nodes_for_criteria(criteria: dict[str, Any]) -> Optional[dict[str, Any]]:
            def dfs(node: ET.Element) -> Optional[dict[str, Any]]:
                if match_node(node, criteria):
                    bounds_str = node.get("bounds", "")
                    if bounds_str:
                        x1, y1, x2, y2 = parse_bounds(bounds_str)
                        if x2 > x1 and y2 > y1:
                            return {
                                "bounds": (x1, y1, x2, y2),
                                "center": ((x1 + x2) // 2, (y1 + y2) // 2),
                                "resource_id": node.get("resource-id"),
                                "content_desc": node.get("content-desc"),
                                "text": node.get("text"),
                                "class": node.get("class"),
                            }
                for child in node:
                    result = dfs(child)
                    if result:
                        return result
                return None
            return dfs(root)
        
        for criteria in selector_cfg:
            result = search_nodes_for_criteria(criteria)
            if result:
                return result
        return None
    
    async def human_tap(self, bounds: tuple[int, int, int, int], jitter_px: Optional[int] = None) -> bool:
        """Tap center of bounds with random jitter clamped inside element."""
        if not self._d:
            return False
        
        jitter = jitter_px if jitter_px is not None else self.config.safety.tap_jitter_px
        x1, y1, x2, y2 = bounds
        cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
        
        max_dx = max(1, (x2 - x1) // 2 - 2)
        max_dy = max(1, (y2 - y1) // 2 - 2)
        dx = random.randint(-min(jitter, max_dx), min(jitter, max_dx))
        dy = random.randint(-min(jitter, max_dy), min(jitter, max_dy))
        
        tx, ty = cx + dx, cy + dy
        tx = max(x1 + 2, min(x2 - 2, tx))
        ty = max(y1 + 2, min(y2 - 2, ty))
        
        try:
            await self._run_sync(self._d.click, tx, ty)
            return True
        except Exception:
            return False
    
    async def human_scroll_down(self) -> bool:
        """Humanized scroll down with randomized start/end ratios."""
        if not self._d:
            return False
        
        w, h = await self._run_sync(self._d.window_size)
        
        start_y_ratio = random.uniform(0.72, 0.78)
        end_y_ratio = random.uniform(0.24, 0.32)
        x_ratio = random.uniform(0.45, 0.55)
        
        start_x = int(w * x_ratio)
        start_y = int(h * start_y_ratio)
        end_x = int(w * x_ratio + random.uniform(-20, 20))
        end_y = int(h * end_y_ratio)
        
        duration = random.uniform(0.28, 0.48)
        
        try:
            await self._run_sync(self._d.swipe, start_x, start_y, end_x, end_y, duration=duration)
            return True
        except Exception:
            return False
    
    async def type_text_safe(self, text: str) -> bool:
        """Type text using FastInputIME with clipboard fallback."""
        if not self._d:
            return False
        
        try:
            await self._run_sync(self._d.set_clipboard, text)
        except Exception:
            pass
        
        try:
            await self._run_sync(self._d.set_input_ime, True)
            self._ime_was_enabled = True
            await self._run_sync(self._d.send_keys, text, clear=True)
            return True
        except Exception:
            pass
        
        try:
            await self._run_sync(self._d.set_input_ime, False)
            self._ime_was_enabled = False
            # Non-interactive runs must not pretend success without typing.
            try:
                non_interactive = not sys.stdin.isatty()
            except Exception:
                non_interactive = False
            if non_interactive:
                return False  # Caller reports failure; clipboard still holds text.
            return True  # Caller handles clipboard fallback
        except Exception:
            return False
    
    async def restore_ime(self) -> None:
        """Restore original input method."""
        if self._d and self._ime_was_enabled:
            try:
                await self._run_sync(self._d.set_input_ime, False)
                self._ime_was_enabled = False
            except Exception:
                pass
    
    async def keep_screen_on(self, enable: bool = True) -> None:
        """Keep screen on during operation."""
        if not self._d:
            return
        try:
            if enable:
                await self._run_sync(self._d.shell, "svc power stayon true")
                await self._run_sync(self._d.screen_on)
            else:
                await self._run_sync(self._d.shell, "svc power stayon false")
        except Exception:
            pass
    
    async def ensure_agent_responsive(self) -> bool:
        """Check uiautomator2 agent is alive by querying window_size(). Reconnects on failure."""
        if not self._d:
            return False
        try:
            await self._run_sync(self._d.window_size)
            return True
        except Exception:
            try:
                self._d = await self._run_sync(u2.connect)
                await asyncio.sleep(1)
                await self._run_sync(self._d.window_size)
                return True
            except Exception:
                return False
    
    async def screenshot(self) -> Image.Image:
        """Take screenshot as PIL Image (async)."""
        if not self._d:
            raise RuntimeError("Device not connected")
        return await self._run_sync(self._d.screenshot)
    
    async def press_home(self) -> None:
        """Press home button."""
        if self._d:
            await self._run_sync(self._d.press, "home")
    
    async def press_back(self) -> None:
        """Press back button."""
        if self._d:
            await self._run_sync(self._d.press, "back")
    
    async def human_swipe_from_to(self, start: tuple[int, int], end: tuple[int, int], duration: float) -> bool:
        """Swipe from start to end with custom duration."""
        if not self._d:
            return False
        try:
            await self._run_sync(self._d.swipe, start[0], start[1], end[0], end[1], duration=duration)
            return True
        except Exception:
            return False
    
    async def dump_hierarchy(self) -> str:
        """Dump UI hierarchy."""
        if not self._d:
            return ""
        return await self._run_sync(self._d.dump_hierarchy, compressed=False)
    
    async def cleanup(self) -> None:
        """Cleanup resources."""
        await self.restore_ime()
        await self.keep_screen_on(False)
        self._executor.shutdown(wait=True)


# Convenience wrapper for backward compatibility
class DeviceManager:
    """Synchronous wrapper for backward compatibility."""
    
    def __init__(self, config: Config):
        self._async = AsyncDeviceManager(config)
        self._loop = asyncio.new_event_loop()
    
    def __getattr__(self, name):
        attr = getattr(self._async, name)
        if callable(attr):
            def wrapper(*args, **kwargs):
                return self._loop.run_until_complete(attr(*args, **kwargs))
            return wrapper
        return attr
    
    def connect_usb(self):
        return self._loop.run_until_complete(self._async.connect_usb())
    
    def connect_wireless(self, ip: str, port: int = 5555):
        return self._loop.run_until_complete(self._async.connect_wireless(ip, port))
    
    def cleanup(self):
        self._loop.run_until_complete(self._async.cleanup())