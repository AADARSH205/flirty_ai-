"""uiautomator2 device wrapper with humanized gestures and HyperOS safety."""
from __future__ import annotations

import atexit
import random
import signal
import sys
import time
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


class DeviceManager:
    """Manages uiautomator2 connection and humanized interactions."""

    def __init__(self, config: Config):
        self.config = config
        self.d: Optional[u2.Device] = None
        self._ime_was_enabled = False
        self._cleanup_registered = False

    def connect_usb(self) -> u2.Device:
        """Connect via USB."""
        self.d = u2.connect()
        self._setup_hooks()
        return self.d

    def connect_wireless(self, ip: str, port: int = 5555) -> u2.Device:
        """Connect via Wireless ADB."""
        self.d = u2.connect(f"{ip}:{port}")
        self._setup_hooks()
        return self.d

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

    def get_device_info(self) -> DeviceInfo:
        """Get device info including screen size."""
        if not self.d:
            raise RuntimeError("Device not connected")
        info = self.d.info
        return DeviceInfo(
            serial=info.get("serial", "unknown"),
            width=info["displayWidth"],
            height=info["displayHeight"],
            dpi=info["displayDensity"],
        )

    def run_setup_check(self, ollama_url: str, model_name: str) -> dict[str, Any]:
        """Run 4-point diagnostic check."""
        results = {
            "adb_connected": False,
            "uiautomator2_responsive": False,
            "screen_size": None,
            "tap_injection_works": False,
            "ollama_reachable": False,
            "model_available": False,
            "errors": [],
        }

        if not self.d:
            results["errors"].append("Device not connected")
            return results

        # 1. ADB connectivity
        try:
            self.d.info
            results["adb_connected"] = True
        except Exception as e:
            results["errors"].append(f"ADB check failed: {e}")
            return results

        # 2. uiautomator2 agent + screen size
        try:
            info = self.d.info
            results["uiautomator2_responsive"] = True
            results["screen_size"] = f"{info['displayWidth']}x{info['displayHeight']}"
        except Exception as e:
            results["errors"].append(f"uiautomator2 check failed: {e}")

        # 3. Tap injection permission test (HyperOS INJECT_EVENTS)
        try:
            # Try a harmless tap at very corner (5,5) - unlikely to hit real UI
            w, h = self.d.window_size()
            test_x, test_y = min(5, w - 1), min(5, h - 1)
            self.d.click(test_x, test_y)
            results["tap_injection_works"] = True
        except u2.Uiautomator2Error as e:
            if "INJECT_EVENTS" in str(e) or "SecurityException" in str(e):
                results["errors"].append(
                    "HyperOS tap injection blocked. Fix:\n"
                    "  1. Settings > Developer options\n"
                    "  2. Enable 'USB debugging (Security settings)'\n"
                    "  3. Enable 'Install via USB'\n"
                    "  4. Restart phone and reconnect ADB"
                )
            else:
                results["errors"].append(f"Tap test failed: {e}")
        except Exception as e:
            results["errors"].append(f"Tap test failed: {e}")

        # 4. Ollama connectivity
        try:
            import requests
            base_url = ollama_url.replace('/api/chat', '')
            resp = requests.get(f"{base_url}/api/tags", timeout=5)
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

    def find_element(self, selector_cfg: list[dict[str, Any]]) -> Optional[dict[str, Any]]:
        """Find element by priority selectors, return bounds dict."""
        if not self.d:
            return None

        hierarchy = self.d.dump_hierarchy(compressed=False)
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
            return True

        def parse_bounds(bounds_str: str) -> tuple[int, int, int, int]:
            # bounds format: "[x1,y1][x2,y2]"
            import re
            match = re.match(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", bounds_str)
            if match:
                return tuple(map(int, match.groups()))
            return (0, 0, 0, 0)

        def search_nodes(node: ET.Element):
            for criteria in selector_cfg:
                if match_node(node, criteria):
                    bounds_str = node.get("bounds", "")
                    if bounds_str:
                        x1, y1, x2, y2 = parse_bounds(bounds_str)
                        return {
                            "bounds": (x1, y1, x2, y2),
                            "center": ((x1 + x2) // 2, (y1 + y2) // 2),
                            "resource_id": node.get("resource-id"),
                            "content_desc": node.get("content-desc"),
                            "text": node.get("text"),
                            "class": node.get("class"),
                        }
            for child in node:
                result = search_nodes(child)
                if result:
                    return result
            return None

        return search_nodes(root)

    def human_tap(self, bounds: tuple[int, int, int, int], jitter_px: Optional[int] = None) -> bool:
        """Tap center of bounds with random jitter clamped inside element."""
        if not self.d:
            return False

        jitter = jitter_px if jitter_px is not None else self.config.safety.tap_jitter_px
        x1, y1, x2, y2 = bounds
        cx, cy = (x1 + x2) // 2, (y1 + y2) // 2

        # Clamp jitter to stay strictly inside bounds
        max_dx = max(1, (x2 - x1) // 2 - 2)
        max_dy = max(1, (y2 - y1) // 2 - 2)
        dx = random.randint(-min(jitter, max_dx), min(jitter, max_dx))
        dy = random.randint(-min(jitter, max_dy), min(jitter, max_dy))

        tx, ty = cx + dx, cy + dy
        # Final clamp
        tx = max(x1 + 2, min(x2 - 2, tx))
        ty = max(y1 + 2, min(y2 - 2, ty))

        try:
            self.d.click(tx, ty)
            return True
        except Exception:
            return False

    def human_scroll_down(self) -> bool:
        """Humanized scroll down with randomized start/end ratios."""
        if not self.d:
            return False

        w, h = self.d.window_size()

        # Start Y: 0.72-0.78 of screen height
        start_y_ratio = random.uniform(0.72, 0.78)
        # End Y: 0.24-0.32 of screen height
        end_y_ratio = random.uniform(0.24, 0.32)
        # X drift: 0.45-0.55 of screen width
        x_ratio = random.uniform(0.45, 0.55)

        start_x = int(w * x_ratio)
        start_y = int(h * start_y_ratio)
        end_x = int(w * x_ratio + random.uniform(-20, 20))
        end_y = int(h * end_y_ratio)

        # Duration: 0.28-0.48s
        duration = random.uniform(0.28, 0.48)

        try:
            self.d.swipe(start_x, start_y, end_x, end_y, duration=duration)
            return True
        except Exception:
            return False

    def type_text_safe(self, text: str) -> bool:
        """Type text using FastInputIME with clipboard fallback."""
        if not self.d:
            return False

        # Copy to clipboard first
        try:
            self.d.set_clipboard(text)
        except Exception:
            pass

        # Try FastInputIME
        try:
            self.d.set_input_ime(True)
            self._ime_was_enabled = True
            self.d.send_keys(text, clear=True)
            return True
        except Exception:
            pass

        # Fallback: clipboard + manual paste prompt
        try:
            self.d.set_input_ime(False)
            self._ime_was_enabled = False
            print("\n⚠️  FastInputIME blocked. Text copied to clipboard.")
            print("   Please long-press the input field and select 'Paste' manually.")
            input("   Press Enter after pasting...")
            return True
        except Exception:
            return False

    def restore_ime(self) -> None:
        """Restore original input method."""
        if self.d and self._ime_was_enabled:
            try:
                self.d.set_input_ime(False)
                self._ime_was_enabled = False
            except Exception:
                pass

    def keep_screen_on(self, enable: bool = True) -> None:
        """Keep screen on during operation."""
        if not self.d:
            return
        try:
            if enable:
                self.d.shell("svc power stayon true")
                self.d.screen_on()
            else:
                self.d.shell("svc power stayon false")
        except Exception:
            pass

    def ensure_atx_agent_running(self) -> bool:
        """Check and restart atx-agent if HyperOS killed it."""
        if not self.d:
            return False
        try:
            # This will raise if agent not running
            self.d.agent_alive
            return True
        except Exception:
            try:
                self.d.service("atx-agent").start()
                time.sleep(1)
                return self.d.agent_alive
            except Exception:
                return False

    def screenshot(self) -> Image.Image:
        """Take screenshot as PIL Image."""
        if not self.d:
            raise RuntimeError("Device not connected")
        return self.d.screenshot()

    def press_back(self) -> None:
        """Press back button."""
        if self.d:
            self.d.press("back")

    def dump_hierarchy(self) -> str:
        """Dump UI hierarchy."""
        if not self.d:
            return ""
        return self.d.dump_hierarchy(compressed=False)