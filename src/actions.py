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
    {"resource_id": "com.hinge.app:id/dismiss_button"},
    {"resource_id": "com.bumble.app:id/dismiss_button"},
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
        self._ensure_agent_alive()
        element = self.device.find_element(self.app_selectors["pass_button"])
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

    def execute_like_with_opener(self, opener_text: str, auto_send: bool = False) -> ActionResult:
        """Execute like with opener. In copilot mode, pauses before send."""
        self._ensure_agent_alive()

        # Check daily limit
        can_proceed, count = self.check_daily_limit()
        if not can_proceed:
            return ActionResult(False, "like", f"Daily limit reached ({count}/{self.config.safety.daily_action_limit})")

        # Tap like button
        like_elem = self.device.find_element(self.app_selectors["like_button"])
        if not like_elem:
            self.consecutive_failures += 1
            return ActionResult(False, "like", "Like button not found")

        success = self.device.human_tap(like_elem["bounds"], self.config.safety.tap_jitter_px)
        if not success:
            self.consecutive_failures += 1
            return ActionResult(False, "like", "Like tap failed")

        # Wait for comment input to appear
        time.sleep(random.uniform(0.5, 1.2))

        # Find and focus comment input
        comment_elem = self.device.find_element(self.app_selectors["comment_input"])
        if not comment_elem:
            self.consecutive_failures += 1
            return ActionResult(False, "like", "Comment input not found after like")

        # Tap to focus
        self.device.human_tap(comment_elem["bounds"], self.config.safety.tap_jitter_px)
        time.sleep(random.uniform(0.3, 0.6))

        # Type opener
        if not self.device.type_text_safe(opener_text):
            self.consecutive_failures += 1
            return ActionResult(False, "like", "Failed to type opener")

        if auto_send:
            # Auto mode: tap send button
            return self._auto_send()
        else:
            # Copilot mode: pause for user to review and send
            self.consecutive_failures = 0
            return ActionResult(
                True, "like",
                "Opener typed. Review on phone and tap Send manually.",
                opener_used=opener_text
            )

    def _auto_send(self) -> ActionResult:
        """Auto-send in auto mode."""
        # Dismiss keyboard if needed
        self.device.press_back()
        time.sleep(0.3)

        send_elem = self.device.find_element(self.app_selectors["send_button"])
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
            elem = self.device.find_element([sel])
            if elem:
                self.device.human_tap(elem["bounds"])
                time.sleep(0.3)
                break

    def _ensure_agent_alive(self) -> None:
        """Ensure atx-agent is running (HyperOS kills it)."""
        if not self.device.ensure_atx_agent_running():
            raise RuntimeError("uiautomator2 agent died. Reconnect ADB and restart.")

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