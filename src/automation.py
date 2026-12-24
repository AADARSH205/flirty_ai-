"""Fully unattended automation for dating-copilot.

Zero interactive input by design:

* Nothing in this module calls ``input()``, ``Prompt.ask`` or any other
  blocking prompt.
* When stdin is not a TTY (pipe, cron, CI, Docker, `--once`) the tool runs
  exactly as it would on a terminal: scrape -> analyze (Ollama) -> decide ->
  act -> log, repeating until the daily limit, break schedule, ``max_actions``
  or consecutive failures stop it.
* Decision policy is explicit: like above the configured score threshold (and
  never duplicates), or pass everything, or like everything.
* Reset is explicit and safe: wipe logged rows, or delete the whole history
  DB, without touching config, selectors or the device.
"""
from __future__ import annotations

import select
import sys
import time
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Callable, Optional

from rich.console import Console

from .actions import ActionResult, ActionExecutor
from .ai_engine import AIEngine
from .config_loader import Config
from .scraper import ProfileScraper, ScrapedProfile
from .storage import Storage


class DecisionPolicy(str, Enum):
    """What to do when no human is available to approve a like."""

    LIKE_IF_ABOVE_THRESHOLD = "like_if_above_threshold"
    PASS_ALL = "pass_all"
    LIKE_ALL = "like_all"


def stdin_is_interactive() -> bool:
    """True when stdin is a real terminal (i.e. a human can type)."""
    try:
        stream = sys.stdin
        return stream is not None and hasattr(stream, "isatty") and stream.isatty()
    except Exception:
        return False


def stdin_is_watchable() -> bool:
    """True when stdin is a pipe or regular file we can poll for ``quit``.

    A terminal is also watchable (polled with a short timeout). Character
    devices such as ``/dev/null`` or a closed stdin are not: there is nobody
    to type ``quit`` and polling would only waste CPU.
    """
    import os
    import stat

    if stdin_is_interactive():
        return True
    try:
        if sys.stdin is None:
            return False
        fd = sys.stdin.fileno()
        return not stat.S_ISCHR(os.fstat(fd).st_mode)
    except Exception:
        return False


def wait_for_enter_or_quit(timeout_sec: float = 0.0) -> str:
    """Block until the user presses Enter or types ``quit``/``q``.

    Returns ``"enter"`` when a line is available (interactive input or piped
    stdin with data), ``"quit"`` for ``q``/``quit``, ``"eof"`` when stdin
    reaches end-of-file (no human left; the loop should stop watching), or
    ``"timeout"`` when ``timeout_sec`` elapses with no input.

    Never raises on closed/broken stdin.
    """
    if timeout_sec <= 0:
        # Plain blocking read. Guard against closed stdin (subprocess with
        # stdin closed, Windows conhost edge cases).
        try:
            line = sys.stdin.readline()
        except (OSError, ValueError):
            return "quit"
        if line == "":
            # EOF: no human present.
            return "eof"
        return "quit" if line.strip().lower() in ("q", "quit") else "enter"

    deadline = time.monotonic() + max(0.0, timeout_sec)
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return "timeout"
        try:
            ready, _, _ = select.select([sys.stdin], [], [], remaining)
        except (OSError, ValueError, AttributeError):
            # select() needs a real fd; fall back to a short blocking read.
            line = sys.stdin.readline()
            if line == "":
                return "eof"
            return "quit" if line.strip().lower() in ("q", "quit") else "enter"
        if not ready:
            return "timeout"
        line = sys.stdin.readline()
        if line == "":
            return "eof"
        return "quit" if line.strip().lower() in ("q", "quit") else "enter"


@dataclass
class RunSummary:
    """Outcome of one autonomous run."""

    profiles: int = 0
    likes: int = 0
    passes: int = 0
    failures: int = 0
    resets: int = 0
    stopped_reason: str = "max_actions"

    @property
    def actions(self) -> int:
        return self.likes + self.passes

    def __str__(self) -> str:
        text = (
            f"Run summary: {self.profiles} profile(s) scanned | "
            f"{self.likes} like(s) | {self.passes} pass(es) | "
            f"{self.failures} failure(s)"
        )
        if self.resets:
            text += f" | {self.resets} reset(s)"
        text += f" | stopped: {self.stopped_reason}"
        return text


# Callback fired after every profile is processed: (profile, result, decided_action)
OnProfile = Callable[[ScrapedProfile, ActionResult, str], None]


class AutoRunner:
    """Drives the phone end to end with no human in the loop.

    Inject fakes for the scraper / AI engine / executor in tests; in production
    they are the real ``ProfileScraper``, ``AIEngine`` and ``ActionExecutor``.
    """

    def __init__(
        self,
        device,
        config: Config,
        app_selectors: dict,
        scraper: ProfileScraper,
        ai_engine: AIEngine,
        executor: ActionExecutor,
        storage: Storage,
        *,
        dry_run: bool = False,
        policy: DecisionPolicy = DecisionPolicy.LIKE_IF_ABOVE_THRESHOLD,
        max_actions: int = 0,
        on_profile: Optional[OnProfile] = None,
        confirm_start: bool = False,
        reset_on_limit: bool = False,
        console: Optional[Console] = None,
    ) -> None:
        self.device = device
        self.config = config
        self.app_selectors = app_selectors
        self.scraper = scraper
        self.ai_engine = ai_engine
        self.executor = executor
        self.storage = storage
        self.dry_run = dry_run
        self.policy = policy
        self.max_actions = max_actions
        self.on_profile = on_profile
        self.console = console or Console()
        self.confirm_start = confirm_start
        self.reset_on_limit = reset_on_limit
        self._stdin_exhausted = False

    # ------------------------------------------------------------------
    # Decision making
    # ------------------------------------------------------------------
    def decide(self, ai_result, is_duplicate: bool = False) -> str:
        """Return "like" or "pass" for a profile, with no human involved."""
        if self.policy is DecisionPolicy.PASS_ALL:
            return "pass"
        if self.policy is DecisionPolicy.LIKE_ALL:
            return "like"
        # LIKE_IF_ABOVE_THRESHOLD: never re-like duplicates, require score.
        if is_duplicate:
            return "pass"
        if ai_result.decision == "like" and ai_result.fit_score >= self.config.safety.min_auto_score:
            return "like"
        return "pass"

    # ------------------------------------------------------------------
    # Single profile
    # ------------------------------------------------------------------
    def run_once(self) -> ActionResult:
        """Scrape, analyze, decide and act on exactly one profile."""
        start = time.time()
        profile: ScrapedProfile = self.scraper.scrape_profile()
        is_duplicate = self.storage.has_seen_profile(profile.profile_hash)
        ai_result = self.ai_engine.analyze_profile(profile)
        action = self.decide(ai_result, is_duplicate)
        latency_ms = int((time.time() - start) * 1000)

        if self.dry_run:
            # Safety: a dry run must never touch the device. Skip execution
            # entirely and log what *would* happen.
            result = ActionResult(
                True,
                action,
                f"DRY RUN: would {action} (no taps performed)",
                opener_used=None,
            )
        elif action == "like" and ai_result.openers:
            opener = ai_result.openers[0]
            result = self.executor.execute_like_with_opener(
                opener,
                auto_send=not self.dry_run,
                hook_used=ai_result.hook_used,
            )
        elif action == "like":
            result = ActionResult(False, "pass", "AI liked but produced no openers")
        else:
            result = self.executor.execute_pass()

        if self.dry_run:
            # Dry runs never consume the daily limit and never mark a profile
            # as "seen" with a real action, so a later live run still likes it.
            logged = "dry_run"
        else:
            logged = "like" if (action == "like" and result.success) else ("pass" if action == "pass" else "failed")
        self.storage.log_profile(
            self.config.app,
            "auto",
            profile.profile_hash,
            ai_result.fit_score,
            ai_result.decision,
            logged,
            ai_result.hook_used,
            result.opener_used if result.success else "",
            latency_ms,
            profile.texts,
        )
        if self.on_profile is not None:
            self.on_profile(profile, result, action)
        return result

    # ------------------------------------------------------------------
    # Loop
    # ------------------------------------------------------------------
    def _poll_quit(self) -> bool:
        """True when the operator asked to stop (typed q/quit).

        Works on a TTY (polled with a short timeout) and on piped stdin
        (``echo quit | python main.py --mode auto``). On EOF the pipe is
        gone or a human pressed Ctrl-D, so polling stops and the loop runs
        unattended to its real limit instead of spinning on a dead pipe.
        """
        if not stdin_is_watchable() or self._stdin_exhausted:
            return False
        result = wait_for_enter_or_quit(timeout_sec=0.1)
        if result == "quit":
            return True
        if result == "eof":
            self._stdin_exhausted = True
        return False

    def _confirm_start(self) -> bool:
        """Ask for a single Enter before the loop starts.

        Only when enabled and stdin is a real terminal; otherwise (piped
        stdin, cron, CI) it proceeds immediately so the tool is never
        blocked waiting for input that will never come. EOF means abort.
        """
        if not self.confirm_start or not stdin_is_interactive():
            return True
        self.console.print(
            "[bold cyan]Press Enter to start auto mode, or type quit to abort.[/bold cyan]"
        )
        return wait_for_enter_or_quit(timeout_sec=0.0) == "enter"

    def run_forever(self, max_actions: int = 0, stop_on_failure: bool = True) -> RunSummary:
        """Run until a limit, a break schedule, failures or Ctrl+C stops it."""
        summary = RunSummary()
        limit = max_actions or self.max_actions
        if self.dry_run and not limit:
            # A dry run should never loop forever: one profile, then exit.
            limit = 1

        if not self._confirm_start():
            summary.stopped_reason = "user_abort"
            self.console.print("[yellow]Aborted before starting.[/yellow]")
            return summary

        self.console.print(
            f"[bold green]AUTO MODE[/bold green] - unattended, policy={self.policy.value}, "
            f"dry_run={self.dry_run}"
        )
        try:
            while True:
                # Operator may quit at any time (typed q/quit on a TTY or pipe).
                if self._poll_quit():
                    summary.stopped_reason = "user_quit"
                    self.console.print("[yellow]Stopped by user (quit).[/yellow]")
                    break

                can_proceed, count = self.executor.check_daily_limit()
                if not can_proceed:
                    if self.reset_on_limit:
                        self.console.print(
                            f"[yellow]Daily limit reached ({count}/{self.config.safety.daily_action_limit}). "
                            "Resetting history and continuing.[/yellow]"
                        )
                        self.storage.reset()
                        summary.resets += 1
                        self.executor.consecutive_failures = 0
                        continue
                    summary.stopped_reason = f"daily_limit({count}/{self.config.safety.daily_action_limit})"
                    self.console.print(
                        f"[red]Daily limit reached ({count}/{self.config.safety.daily_action_limit}). Stopping.[/red]"
                    )
                    break

                if self.executor.check_break_needed(summary.profiles):
                    self.executor.take_break()

                result = self.run_once()
                summary.profiles += 1

                if result.action == "like" and result.success:
                    summary.likes += 1
                elif result.action == "pass" and result.success:
                    summary.passes += 1
                elif not result.success:
                    summary.failures += 1

                # Re-read the last result from the executor state
                if stop_on_failure and self.executor.should_abort_auto_mode():
                    summary.stopped_reason = "consecutive_failures"
                    self.console.print("[red]Too many consecutive UI failures. Stopping.[/red]")
                    break

                if limit and summary.profiles >= limit:
                    summary.stopped_reason = "max_actions"
                    break

                self.executor.wait_between_profiles()
        except KeyboardInterrupt:
            summary.stopped_reason = "user_interrupt"
            self.console.print("\n[yellow]Stopped by user[/yellow]")
        return summary


def run_autonomous(
    device,
    config: Config,
    app_selectors: dict,
    scraper: ProfileScraper,
    ai_engine: AIEngine,
    executor: ActionExecutor,
    storage: Storage,
    *,
    dry_run: bool = False,
    policy: DecisionPolicy = DecisionPolicy.LIKE_IF_ABOVE_THRESHOLD,
    max_actions: int = 0,
    confirm_start: bool = False,
    reset_on_limit: bool = False,
) -> RunSummary:
    """Convenience wrapper building an :class:`AutoRunner` and running it."""
    runner = AutoRunner(
        device,
        config,
        app_selectors,
        scraper,
        ai_engine,
        executor,
        storage,
        dry_run=dry_run,
        policy=policy,
        max_actions=max_actions,
        confirm_start=confirm_start,
        reset_on_limit=reset_on_limit,
    )
    return runner.run_forever(max_actions=max_actions)


# ----------------------------------------------------------------------
# Reset helpers
# ----------------------------------------------------------------------
def reset_history_db(data_dir: str | Path) -> bool:
    """Delete ``history.db`` entirely for a clean slate.

    Returns True if a file was removed, False if there was nothing to delete.
    The database is recreated (with schema) on the next :class:`Storage` use.
    """
    path = Path(data_dir) / "history.db"
    if path.exists():
        path.unlink()
        return True
    return False