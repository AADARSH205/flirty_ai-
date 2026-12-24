"""Action execution: Like, Pass, Opener typing with safety caps."""
from __future__ import annotations

import random
import time
from dataclasses import dataclass
from typing import Any, Optional

from .config_loader import Config
from .device import DeviceManager
from .storage import Storage


# Common popup dismiss selectors (shared across apps)
DISMISS_SELECTORS = [
    {"text_contains": "Not Now"},
    {"text_contains": "Maybe Later"},
    {"text_contains": "Keep Swiping"},
    {"text_contains": "Continue"},
    {"text_contains": "Dismiss"},
    {"text_contains": "Close"},
    {"content_desc_contains": "Close"},
    {"content_desc_contains": "Dismiss"},
]


@dataclass
class ActionResult:
    success: bool
    action: str  # "like", "pass", "skip"
    message: str
    opener_used: Optional[str] = None


class ActionExecutor:
    """Executes dating app actions with safety limits and popup handling."""

    def __init__(self, device: DeviceManager, config: Config, app_selectors: dict[str, Any], storage: Storage):
        self.device = device
        self.config = config
        self.app_selectors = app_selectors
        self.storage = storage
        self.consecutive_failures = 0
        self.max_consecutive_failures = 3

    def check_daily_limit(self) -> tuple[bool, int]:
        """Check if daily action limit reached. Returns (can_proceed, current_count)."""
        count = self.storage.get_today_action_count(self.config.app)
        limit = self.config.safety.daily_action_limit
        return count < limit, count

    def execute_pass(self) -> ActionResult:
        """Execute pass action."""
        # Check daily limit for passes too
        can_proceed, count = self.check_daily_limit()
        if not can_proceed:
            return ActionResult(False, "pass", f"Daily limit reached ({count}/{self.config.safety.daily_action_limit})")

        if not self.device.ensure_agent_responsive():
            return ActionResult(False, "pass", "Device connection lost")

        app = self.config.app

        # For Bumble/Tinder, pass = swipe left gesture
        if app in ("bumble", "tinder"):
            element = self.device.find_element(self.app_selectors["pass_button"], require_clickable=True)
            if element:
                success = self.device.human_tap(element["bounds"], self.config.safety.tap_jitter_px)
            else:
                # Fall back to swipe left gesture on screen center
                success = self.device.human_swipe_left()
            if success:
                self.consecutive_failures = 0
                self._handle_popups()
                return ActionResult(True, "pass", "Passed successfully")
            else:
                self.consecutive_failures += 1
                return ActionResult(False, "pass", "Swipe left failed")

        # Hinge: tap pass button
        element = self.device.find_element(self.app_selectors["pass_button"], require_clickable=True)
        if not element:
            self.consecutive_failures += 1
            return ActionResult(False, "pass", "Pass button not found")

        success = self.device.human_tap(element["bounds"], self.config.safety.tap_jitter_px)
        if success:
            self.consecutive_failures = 0
            self._handle_popups()
            return ActionResult(True, "pass", "Passed successfully")
        else:
            self.consecutive_failures += 1
            return ActionResult(False, "pass", "Tap failed")

    def execute_like_with_opener(self, opener_text: str, auto_send: bool = False, hook_used: str = "") -> ActionResult:
        """Execute like with opener. Handles Hinge (comment input) and Bumble (no comment input).
        
        For Hinge: If hook_used is provided and prompt_heart_button selectors exist,
        attempts to tap the specific prompt/photo heart button for targeted liking.
        """
        if not self.device.ensure_agent_responsive():
            return ActionResult(False, "like", "Device connection lost")

        # Check daily limit
        can_proceed, count = self.check_daily_limit()
        if not can_proceed:
            return ActionResult(False, "like", f"Daily limit reached ({count}/{self.config.safety.daily_action_limit})")

        # App-specific flow
        app = self.config.app

        if app == "hinge":
            # For Hinge, try targeted prompt/photo heart if hook_used provided
            if hook_used and "prompt_heart_button" in self.app_selectors:
                return self.execute_hinge_prompt_heart_like(opener_text, auto_send, hook_used)
            else:
                # Fallback to regular like button
                like_elem = self.device.find_element(self.app_selectors["like_button"], require_clickable=True)
                if not like_elem:
                    self.consecutive_failures += 1
                    return ActionResult(False, "like", "Like button not found")
                success = self.device.human_tap(like_elem["bounds"], self.config.safety.tap_jitter_px)
                if not success:
                    self.consecutive_failures += 1
                    return ActionResult(False, "like", "Like tap failed")
                return self._execute_hinge_like(opener_text, auto_send, hook_used)
        elif app == "bumble":
            return self._execute_bumble_like(opener_text, auto_send)
        elif app == "tinder":
            return self._execute_tinder_like(opener_text, auto_send)
        else:
            return ActionResult(False, "like", f"Unknown app: {app}")

    def _execute_hinge_like(self, opener_text: str, auto_send: bool, hook_used: str = "") -> ActionResult:
        """Hinge: Like opens comment input for opener."""
        # Wait for comment input to appear
        time.sleep(random.uniform(0.5, 1.2))

        # Find and focus comment input
        comment_elem = self.device.find_element(self.app_selectors["comment_input"], require_clickable=False)
        if not comment_elem:
            self.consecutive_failures += 1
            return ActionResult(False, "like", "Comment input not found after like (Hinge)")

        # Tap to focus
        self.device.human_tap(comment_elem["bounds"], self.config.safety.tap_jitter_px)
        time.sleep(random.uniform(0.3, 0.6))

        # Type opener
        if not self.device.type_text_safe(opener_text):
            self.consecutive_failures += 1
            return ActionResult(False, "like", "Failed to type opener")

        if auto_send:
            return self._auto_send()
        else:
            self.consecutive_failures = 0
            return ActionResult(
                True, "like",
                "Opener typed. Review on phone and tap Send manually.",
                opener_used=opener_text
            )

    def execute_hinge_prompt_heart_like(self, opener_text: str, auto_send: bool, hook_used: str) -> ActionResult:
        """
        Hinge: Targeted like on a specific prompt/photo heart button.
        Finds the heart button near the hook_used text and taps it.
        Then types opener in the comment input that appears.
        """
        if not self.device.ensure_agent_responsive():
            return ActionResult(False, "like", "Device connection lost")

        # Check daily limit
        can_proceed, count = self.check_daily_limit()
        if not can_proceed:
            return ActionResult(False, "like", f"Daily limit reached ({count}/{self.config.safety.daily_action_limit})")

        # Try to find prompt-specific heart button near the hook_used text
        if "prompt_heart_button" in self.app_selectors and hook_used:
            # First, find the prompt/photo container that contains the hook_used text
            hierarchy = self.device.dump_hierarchy()
            heart_elem = self._find_heart_near_text(hierarchy, hook_used)
            
            if heart_elem:
                # Tap the specific heart button
                success = self.device.human_tap(heart_elem["bounds"], self.config.safety.tap_jitter_px)
                if success:
                    time.sleep(random.uniform(0.5, 1.0))
                    # Now the comment input should appear for this specific prompt
                    return self._execute_hinge_like(opener_text, auto_send)
        
        # Fallback: use regular like button if targeted heart not found
        return self._execute_hinge_like(opener_text, auto_send, hook_used)

    def _find_heart_near_text(self, hierarchy: str, hook_text: str) -> dict | None:
        """Find a heart button near the given hook text in the XML hierarchy."""
        import xml.etree.ElementTree as ET
        import re
        
        root = ET.fromstring(hierarchy)
        
        # First, find nodes containing the hook text
        hook_nodes = []
        def find_hook_nodes(node: ET.Element):
            for attr in ("text", "content-desc"):
                val = node.get(attr, "")
                if hook_text.lower() in val.lower():
                    hook_nodes.append(node)
            for child in node:
                find_hook_nodes(child)
        
        find_hook_nodes(root)
        
        # For each hook node, search nearby for heart buttons
        for hook_node in hook_nodes:
            # Get bounds of hook node
            bounds_str = hook_node.get("bounds", "")
            if not bounds_str:
                continue
            
            # Search for heart buttons in the hierarchy
            heart_buttons = []
            def find_hearts(node: ET.Element):
                # Check if this is a heart/like button
                for sel in self.app_selectors.get("prompt_heart_button", []):
                    match = True
                    if "resource_id" in sel and node.get("resource-id") != sel["resource_id"]:
                        match = False
                    if "content_desc_contains" in sel:
                        desc = node.get("content-desc", "")
                        if sel["content_desc_contains"].lower() not in desc.lower():
                            match = False
                    if match and node.get("clickable", "false") == "true":
                        bounds_str = node.get("bounds", "")
                        if bounds_str:
                            heart_buttons.append(node)
                for child in node:
                    find_hearts(child)
            
            find_hearts(root)
            
            # Return the heart button closest to the hook text
            if heart_buttons:
                # For simplicity, return the first one found
                # Could improve by calculating actual distance
                bounds_str = heart_buttons[0].get("bounds", "")
                if bounds_str:
                    import re
                    match = re.match(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", bounds_str)
                    if match:
                        x1, y1, x2, y2 = map(int, match.groups())
                        return {
                            "bounds": (x1, y1, x2, y2),
                            "center": ((x1 + x2) // 2, (y1 + y2) // 2),
                        }
        return None

    def _execute_tinder_like(self, opener_text: str, auto_send: bool) -> ActionResult:
        """
        Tinder Discovery: Like = swipe right, Pass = swipe left.
        Tinder uses swipe gestures rather than button taps on Discovery.
        Opener is copied to clipboard for when match occurs.
        """
        if not self.device.ensure_agent_responsive():
            return ActionResult(False, "like", "Device connection lost")

        # Check daily limit
        can_proceed, count = self.check_daily_limit()
        if not can_proceed:
            return ActionResult(False, "like", f"Daily limit reached ({count}/{self.config.safety.daily_action_limit})")

        # Try to find and tap like_button element if it exists
        like_elem = self.device.find_element(self.app_selectors["like_button"], require_clickable=True)
        if like_elem:
            success = self.device.human_tap(like_elem["bounds"], self.config.safety.tap_jitter_px)
            if success:
                self.consecutive_failures = 0
                self._handle_popups()
        else:
            # Fall back to swipe right gesture on screen center
            success = self.device.human_swipe_right()
            if success:
                self.consecutive_failures = 0
                self._handle_popups()

        if not success:
            self.consecutive_failures += 1
            return ActionResult(False, "like", "Swipe right failed")

        # Copy opener to clipboard for when match occurs
        try:
            self.device.d.set_clipboard(opener_text) if hasattr(self.device, 'd') and self.device.d else None
        except Exception:
            pass

        if auto_send:
            return ActionResult(
                True, "like",
                "Tinder: Swiped right (Like). Opener copied to clipboard — paste when match occurs.",
                opener_used=opener_text
            )
        else:
            return ActionResult(
                True, "like",
                "Tinder: Swiped right (Like). Opener copied to clipboard — paste when match occurs.",
                opener_used=opener_text
            )

    def _execute_bumble_like(self, opener_text: str, auto_send: bool) -> ActionResult:
        """
        Bumble Discovery: Like swipes right immediately, no comment input.
        Opener is copied to clipboard as a note for when match occurs.
        """
        if not self.device.ensure_agent_responsive():
            return ActionResult(False, "like", "Device connection lost")

        # Check daily limit
        can_proceed, count = self.check_daily_limit()
        if not can_proceed:
            return ActionResult(False, "like", f"Daily limit reached ({count}/{self.config.safety.daily_action_limit})")

        # Try to find and tap like_button element if it exists
        like_elem = self.device.find_element(self.app_selectors["like_button"], require_clickable=True)
        if like_elem:
            success = self.device.human_tap(like_elem["bounds"], self.config.safety.tap_jitter_px)
            if success:
                self.consecutive_failures = 0
                self._handle_popups()
        else:
            # Fall back to swipe right gesture on screen center
            success = self.device.human_swipe_right()
            if success:
                self.consecutive_failures = 0
                self._handle_popups()

        if not success:
            self.consecutive_failures += 1
            return ActionResult(False, "like", "Swipe right failed")

        # Copy opener to clipboard for when match occurs
        try:
            self.device.d.set_clipboard(opener_text) if hasattr(self.device, 'd') and self.device.d else None
        except Exception:
            pass

        if auto_send:
            return ActionResult(
                True, "like",
                "Bumble: Swiped right (Like). Opener copied to clipboard for when match occurs.",
                opener_used=opener_text
            )
        else:
            return ActionResult(
                True, "like",
                "Bumble: Swiped right (Like). Opener copied to clipboard — paste when match occurs.",
                opener_used=opener_text
            )

    def _auto_send(self) -> ActionResult:
        """Auto-send in auto mode (Hinge only - Bumble doesn't have this flow)."""
        # Dismiss keyboard if needed
        self.device.press_back()
        time.sleep(0.3)

        send_elem = self.device.find_element(self.app_selectors["send_button"], require_clickable=True)
        if not send_elem:
            self.consecutive_failures += 1
            return ActionResult(False, "like", "Send button not found")

        success = self.device.human_tap(send_elem["bounds"], self.config.safety.tap_jitter_px)
        if success:
            self.consecutive_failures = 0
            self._handle_popups()
            return ActionResult(True, "like", "Sent automatically", opener_used="")
        else:
            self.consecutive_failures += 1
            return ActionResult(False, "like", "Send tap failed")

    def _handle_popups(self) -> None:
        """Dismiss common popups (match, upsell, etc.)."""
        time.sleep(0.8)
        for sel in DISMISS_SELECTORS:
            elem = self.device.find_element([sel], require_clickable=True)
            if elem:
                self.device.human_tap(elem["bounds"])
                time.sleep(0.3)
                break

    def should_abort_auto_mode(self) -> bool:
        """Check if auto mode should abort due to consecutive failures."""
        return self.consecutive_failures >= self.max_consecutive_failures

    def wait_between_profiles(self) -> None:
        """Randomized wait between profiles."""
        min_sec = self.config.safety.between_profile_min_sec
        max_sec = self.config.safety.between_profile_max_sec
        wait_time = random.uniform(min_sec, max_sec)
        time.sleep(wait_time)

    def check_break_needed(self, action_count: int) -> bool:
        """Check if it's time for a break."""
        if action_count > 0 and action_count % self.config.safety.break_every_n_actions == 0:
            return True
        return False

    def take_break(self) -> None:
        """Take a scheduled break."""
        duration = self.config.safety.break_duration_sec
        print(f"\n☕ Taking a break for {duration} seconds...")
        time.sleep(duration)