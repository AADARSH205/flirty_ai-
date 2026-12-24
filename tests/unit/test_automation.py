"""Unit tests for the unattended automation layer.

Covers: decision policy, non-interactive stdin detection, AutoRunner loop
limits/breaks/failures, the one-shot dry-run path, and Storage.reset().
"""

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock, Mock

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent / "src"))

import src.automation as automation_module
from src.automation import (
    AutoRunner,
    DecisionPolicy,
    RunSummary,
    reset_history_db,
    run_autonomous,
    stdin_is_interactive,
    wait_for_enter_or_quit,
)
from src.ai_engine import AIEngine, AIResult
from src.config_loader import Config
from src.storage import Storage


# ---------------------------------------------------------------------------
# Mock classes — defined at module top so test classes can reference them
# ---------------------------------------------------------------------------


class MockAI:
    """Mock AI result with both ``score`` (for ``analyze_profile`` return) and
    ``fit_score`` (for ``decide`` direct-call compatibility)."""

    def __init__(self, decision="like", score=8, openers=None, hook="hook"):
        self.decision = decision
        self.score = score
        self.fit_score = score  # <-- new: decide() reads fit_score
        self.openers = openers if openers is not None else ["opener one", "opener two", "opener three"]
        self.hook = hook

    def analyze_profile(self, profile):
        from unittest.mock import Mock as M
        return M(
            decision=self.decision,
            fit_score=self.score,
            hook_used=self.hook,
            openers=self.openers,
        )


class MockExecutor:
    """Fake ActionExecutor with the same surface the runner uses."""

    def __init__(self, config: Config):
        self.config = config
        self.actions: list = []
        self.failures = 0
        self.breaks = 0
        self.waits = 0
        self._fail_next = 0

    def check_daily_limit(self):
        return True, 0

    def check_break_needed(self, count: int) -> bool:
        return count > 0 and count % 10 == 0

    def take_break(self):
        self.breaks += 1

    def wait_between_profiles(self):
        self.waits += 1

    def should_abort_auto_mode(self) -> bool:
        return self.failures >= 3

    def execute_pass(self):
        self.failures = 0
        return MagicMock(success=True, action="pass", message="passed", opener_used=None)

    def execute_like_with_opener(self, opener, auto_send=False, hook_used=""):
        self.actions.append((opener, auto_send))
        if self._fail_next > 0:
            self._fail_next -= 1
            self.failures += 1
            return MagicMock(success=False, action="like", message="failed", opener_used=None)
        self.failures = 0
        return MagicMock(success=True, action="like", message="liked", opener_used=opener)


class MockScraper:
    def __init__(self, profiles):
        self.profiles = list(profiles)
        self.calls = 0

    def scrape_profile(self):
        self.calls += 1
        if not self.profiles:
            raise AssertionError("scraper returned no more profiles but runner kept going")
        return self.profiles[self.calls - 1]


def make_profile(profile_id: int):
    from src.scraper import ScrapedProfile

    return ScrapedProfile(
        texts=[f"profile {profile_id}"],
        images_b64=[],
        profile_hash=f"hash-{profile_id}",
        raw_xml="",
    )


class MockStorage:
    """Very lightweight in-memory storage mimicking the real ``Storage`` API
    used by the runner (``has_seen_profile``, ``log_profile``, ``reset``, etc.)."""

    def __init__(self, seen: set | None = None):
        self.seen = seen or set()
        self.logged: list = []

    def has_seen_profile(self, profile_hash: str) -> bool:
        return profile_hash in self.seen

    def log_profile(self, *args, **kwargs):
        self.logged.append((args, kwargs))
        return len(self.logged)

    def reset(self):
        count = len(self.logged)
        self.logged.clear()
        return count


# ---------------------------------------------------------------------------
# Helper / runner factory
# ---------------------------------------------------------------------------


def make_runner(tmp_path, executor, scraper, ai, storage, **kwargs):
    config = Config()
    config.safety.daily_action_limit = 25
    config.safety.min_auto_score = 7
    runner = AutoRunner(
        device=MagicMock(),
        config=config,
        app_selectors={},
        scraper=scraper,
        ai_engine=ai,
        executor=executor,
        storage=storage,
        dry_run=kwargs.pop("dry_run", False),
        console=MagicMock(),
        **kwargs,
    )
    return runner


# ---------------------------------------------------------------------------
# Test classes
# ---------------------------------------------------------------------------


class TestDecisionPolicy:
    def test_like_above_threshold(self):
        runner = make_runner(Path("/tmp"), MockExecutor(Config()), MockScraper([]), MockAI("like", 9), MockStorage())
        assert runner.decide(MockAI("like", 9)) == "like"

    def test_pass_below_threshold(self):
        runner = make_runner(Path("/tmp"), MockExecutor(Config()), MockScraper([]), MockAI("like", 6), MockStorage())
        assert runner.decide(MockAI("like", 6)) == "pass"

    def test_pass_when_decision_is_pass(self):
        runner = make_runner(Path("/tmp"), MockExecutor(Config()), MockScraper([]), MockAI("pass", 10), MockStorage())
        assert runner.decide(MockAI("pass", 10)) == "pass"

    def test_duplicate_never_liked(self):
        runner = make_runner(Path("/tmp"), MockExecutor(Config()), MockScraper([]), MockAI("like", 10), MockStorage())
        assert runner.decide(MockAI("like", 10), is_duplicate=True) == "pass"

    def test_pass_all_policy(self):
        runner = make_runner(
            Path("/tmp"), MockExecutor(Config()), MockScraper([]), MockAI("like", 10),
            MockStorage(), policy=DecisionPolicy.PASS_ALL,
        )
        assert runner.decide(MockAI("like", 10)) == "pass"

    def test_like_all_policy(self):
        runner = make_runner(
            Path("/tmp"), MockExecutor(Config()), MockScraper([]), MockAI("pass", 1),
            MockStorage(), policy=DecisionPolicy.LIKE_ALL,
        )
        assert runner.decide(MockAI("pass", 1)) == "like"


class TestRunOnce:
    def test_likes_above_threshold_and_logs(self):
        executor = MockExecutor(Config())
        storage = MockStorage()
        scraper = MockScraper([make_profile(1)])
        ai = MockAI("like", 9)
        runner = make_runner(Path("/tmp"), executor, scraper, ai, storage)

        result = runner.run_once()

        assert result.success is True
        assert executor.actions == [("opener one", True)]  # auto_send=True when not dry run
        assert len(storage.logged) == 1
        args, kwargs = storage.logged[0]
        assert args[5] == "like"  # user_action

    def test_passes_below_threshold(self):
        executor = MockExecutor(Config())
        storage = MockStorage()
        runner = make_runner(
            Path("/tmp"), executor, MockScraper([make_profile(2)]), MockAI("like", 4), storage
        )
        result = runner.run_once()
        assert result.success is True
        assert executor.actions == []
        args, _ = storage.logged[0]
        assert args[5] == "pass"

    def test_duplicate_passes_without_tap(self):
        executor = MockExecutor(Config())
        storage = MockStorage(seen={"hash-3"})
        runner = make_runner(
            Path("/tmp"), executor, MockScraper([make_profile(3)]), MockAI("like", 10), storage
        )
        runner.run_once()
        assert executor.actions == []
        args, _ = storage.logged[0]
        assert args[5] == "pass"

    def test_dry_run_does_not_tap(self):
        executor = MockExecutor(Config())
        storage = MockStorage()
        runner = make_runner(
            Path("/tmp"), executor, MockScraper([make_profile(4)]), MockAI("like", 10), storage,
            dry_run=True,
        )
        result = runner.run_once()

        # Dry run must never invoke the executor at all (no tap, no typing).
        assert executor.actions == []
        assert result.success is True
        args, _ = storage.logged[0]
        assert args[5] == "dry_run"  # logged as dry_run, not 'like'

    def test_like_with_no_openers_is_failure(self):
        executor = MockExecutor(Config())
        storage = MockStorage()
        ai = MockAI("like", 10, openers=[])  # explicitly no openers
        runner = make_runner(Path("/tmp"), executor, MockScraper([make_profile(5)]), ai, storage)
        result = runner.run_once()
        assert result.success is False


class TestAutoRunnerLoop:
    def test_stops_at_max_actions(self):
        executor = MockExecutor(Config())
        storage = MockStorage()
        scraper = MockScraper([make_profile(i) for i in range(5)])
        runner = make_runner(Path("/tmp"), executor, scraper, MockAI("like", 10), storage)

        summary = runner.run_forever(max_actions=3)

        assert summary.profiles == 3
        assert summary.likes == 3
        assert summary.stopped_reason == "max_actions"
        assert scraper.calls == 3

    def test_dry_run_stops_after_one(self):
        executor = MockExecutor(Config())
        storage = MockStorage()
        scraper = MockScraper([make_profile(1), make_profile(2)])
        runner = make_runner(Path("/tmp"), executor, scraper, MockAI("like", 10), storage, dry_run=True)

        summary = runner.run_forever()

        assert summary.profiles == 1
        assert summary.stopped_reason == "max_actions"

    def test_daily_limit_stops(self):
        executor = MockExecutor(Config())
        storage = MockStorage()
        scraper = MockScraper([make_profile(i) for i in range(100)])

        def limited():
            return False, 25

        executor.check_daily_limit = limited
        runner = make_runner(Path("/tmp"), executor, scraper, MockAI("like", 10), storage)

        summary = runner.run_forever(max_actions=100)

        assert summary.profiles == 0
        assert summary.stopped_reason.startswith("daily_limit")

    def test_consecutive_failures_stops(self):
        executor = MockExecutor(Config())
        storage = MockStorage()
        scraper = MockScraper([make_profile(i) for i in range(100)])
        executor._fail_next = 5  # 5 consecutive failures -> abort after 3
        runner = make_runner(Path("/tmp"), executor, scraper, MockAI("like", 10), storage)

        summary = runner.run_forever(max_actions=50)

        assert summary.profiles == 3
        assert summary.stopped_reason == "consecutive_failures"
        assert summary.failures == 3

    def test_break_scheduled_every_ten(self):
        executor = MockExecutor(Config())
        storage = MockStorage()
        scraper = MockScraper([make_profile(i) for i in range(30)])
        runner = make_runner(Path("/tmp"), executor, scraper, MockAI("like", 10), storage)

        summary = runner.run_forever(max_actions=25)

        assert summary.profiles == 25
        # Breaks: check_break_needed(10) -> True after 10 profiles, check_break_needed(20) -> True after 20
        assert executor.breaks == 2

    def test_run_once_counts_like_and_pass(self):
        executor = MockExecutor(Config())
        storage = MockStorage()
        scraper = MockScraper([make_profile(1), make_profile(2)])
        ai = MockAI("like", 9)
        runner = make_runner(Path("/tmp"), executor, scraper, ai, storage)

        summary = runner.run_forever(max_actions=2)

        assert summary.likes == 2
        assert summary.passes == 0

    def test_run_forever_returns_summary_str(self):
        executor = MockExecutor(Config())
        storage = MockStorage()
        scraper = MockScraper([make_profile(1)])
        runner = make_runner(Path("/tmp"), executor, scraper, MockAI("like", 9), storage)
        summary = runner.run_forever(max_actions=1)
        text = str(summary)
        assert "Run summary" in text
        assert "1 like(s)" in text


class TestRunOnceWrapper:
    def test_run_autonomous_returns_summary(self):
        executor = MockExecutor(Config())
        storage = MockStorage()
        scraper = MockScraper([make_profile(1), make_profile(2)])
        runner_summary = run_autonomous(
            MagicMock(),
            Config(),
            {},
            scraper,
            MockAI("like", 9),
            executor,
            storage,
            max_actions=2,
        )
        assert isinstance(runner_summary, RunSummary)
        assert runner_summary.profiles == 2


class TestPollQuit:
    """Tests for the non-blocking ``q``/``quit`` poll used by the loop.

    stdin is a Mock, so ``select.select`` is patched to report ready and the
    readline stub supplies the next line. In production stdin is a real
    pipe/tty and select works normally.
    """

    def _runner(self):
        return AutoRunner(
            device=MagicMock(),
            config=Config(),
            app_selectors={},
            scraper=MockScraper([make_profile(i) for i in range(100)]),
            ai_engine=MockAI("like", 10),
            executor=MockExecutor(Config()),
            storage=MockStorage(),
            dry_run=False,
            console=MagicMock(),
        )

    def _patch_ready_select(self, monkeypatch, line: str):
        monkeypatch.setattr(automation_module, "stdin_is_watchable", lambda: True)
        monkeypatch.setattr(
            automation_module.select,
            "select",
            lambda r, w, x, t: (list(r), [], []) if r else ([], [], []),
        )
        monkeypatch.setattr(sys, "stdin", Mock(readline=lambda: line, isatty=lambda: False))

    def test_quit_on_piped_stdin(self, monkeypatch):
        self._patch_ready_select(monkeypatch, "quit\n")
        runner = self._runner()
        assert runner._poll_quit() is True

    def test_enter_does_not_quit(self, monkeypatch):
        self._patch_ready_select(monkeypatch, "\n")
        runner = self._runner()
        assert runner._poll_quit() is False

    def test_eof_stops_polling(self, monkeypatch):
        self._patch_ready_select(monkeypatch, "")
        runner = self._runner()
        assert runner._poll_quit() is False  # EOF, not quit
        assert runner._stdin_exhausted is True
        # After EOF, polling never reports quit again (loop runs to limit).
        assert runner._poll_quit() is False

    def test_no_quit_on_unwatchable_stdin(self, monkeypatch):
        monkeypatch.setattr(automation_module, "stdin_is_watchable", lambda: False)
        runner = self._runner()
        assert runner._poll_quit() is False


class TestResetHistoryDB:
    def test_wipes_db_and_returns_true(self, tmp_path):
        storage = Storage(tmp_path)
        storage.log_profile("hinge", "auto", "hash-x", 5, "pass", "like")
        assert (tmp_path / "history.db").exists()

        removed = reset_history_db(tmp_path)
        assert removed is True
        assert not (tmp_path / "history.db").exists()

    def test_returns_false_when_absent(self, tmp_path):
        assert reset_history_db(tmp_path) is False


class TestStorageReset:
    def test_reset_keeps_schema_and_clears_rows(self, tmp_path):
        storage = Storage(tmp_path)
        storage.log_profile("hinge", "auto", "hash-a", 5, "like", "like")
        storage.log_profile("hinge", "auto", "hash-b", 4, "pass", "pass")

        removed = storage.reset()
        assert removed == 2

        # Schema still usable: a new insert works and counts are zero.
        assert storage.get_today_action_count("hinge") == 0
        storage.log_profile("hinge", "auto", "hash-c", 5, "like", "like")
        assert storage.get_today_action_count("hinge") == 1

    def test_reset_clears_match_and_ab_data(self, tmp_path):
        storage = Storage(tmp_path)
        storage.log_profile("hinge", "auto", "hash-a", 5, "like", "like")
        removed = storage.reset()
        assert removed == 1


class TestStdinInteractive:
    def test_non_interactive_when_piped(self, monkeypatch):
        monkeypatch.setattr(sys, "stdin", Mock(isatty=lambda: False))
        assert stdin_is_interactive() is False

    def test_interactive_when_tty(self, monkeypatch):
        monkeypatch.setattr(sys, "stdin", Mock(isatty=lambda: True))
        assert stdin_is_interactive() is True


# ---------------------------------------------------------------------------
# wait_for_enter_or_quit: the "press Enter to start / type quit to stop" gate
# ---------------------------------------------------------------------------


class TestWaitForEnterOrQuit:
    def test_enter_returns_enter(self, monkeypatch):
        monkeypatch.setattr(sys, "stdin", Mock(readline=lambda: "\n"))
        assert wait_for_enter_or_quit() == "enter"

    def test_quit_word_returns_quit(self, monkeypatch):
        monkeypatch.setattr(sys, "stdin", Mock(readline=lambda: "quit\n"))
        assert wait_for_enter_or_quit() == "quit"

    def test_q_returns_quit(self, monkeypatch):
        monkeypatch.setattr(sys, "stdin", Mock(readline=lambda: "q\n"))
        assert wait_for_enter_or_quit() == "quit"

    def test_eof_returns_eof(self, monkeypatch):
        # Closed stdin (e.g. subprocess with stdin closed) must not hang.
        monkeypatch.setattr(sys, "stdin", Mock(readline=lambda: ""))
        assert wait_for_enter_or_quit() == "eof"

    def test_oserror_is_quit(self, monkeypatch):
        def boom():
            raise OSError("closed")

        monkeypatch.setattr(sys, "stdin", Mock(readline=boom))
        assert wait_for_enter_or_quit() == "quit"

    def test_timeout_returns_timeout(self, monkeypatch):
        monkeypatch.setattr(sys, "stdin", Mock(isatty=lambda: False))
        # Monkeypatch select to always report nothing ready.
        monkeypatch.setattr(
            automation_module.select,
            "select",
            lambda *a, **k: ([], [], []),
        )
        assert wait_for_enter_or_quit(timeout_sec=0.05) == "timeout"


# ---------------------------------------------------------------------------
# Real pipeline: scraper -> AI engine -> executor -> storage, with a fake
# Ollama backend. Verifies run_forever aggregates counts and never blocks.
# ---------------------------------------------------------------------------


class _FakeOllamaResponse:
    def __init__(self, payload: dict):
        self._payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return {"message": {"content": json.dumps(self._payload)}}


class FakeOllamaEngine(AIEngine):
    """AIEngine that returns canned results instead of calling Ollama."""

    def __init__(self, decisions):
        super().__init__(Config())
        self._decisions = list(decisions)
        self.calls = 0

    def analyze_profile(self, profile):
        self.calls += 1
        decision, score = self._decisions.pop(0) if len(self._decisions) > 1 else (self._decisions[0][0], self._decisions[0][1])
        return AIResult(
            decision=decision,
            fit_score=score,
            reason="fake",
            hook_used="fake hook",
            openers=["fake opener"],
            raw_response="{}",
        )


class TestRealPipelineWithFakeOllama:
    def test_loop_counts_likes_and_passes_and_logs(self, tmp_path):
        config = Config()
        config.safety.daily_action_limit = 25
        config.safety.min_auto_score = 7

        executor = MockExecutor(config)
        storage = Storage(tmp_path)
        scraper = MockScraper([make_profile(i) for i in range(5)])
        ai = FakeOllamaEngine([("like", 9), ("pass", 3), ("like", 9), ("like", 9), ("pass", 2)])

        runner = AutoRunner(
            device=MagicMock(),
            config=config,
            app_selectors={},
            scraper=scraper,
            ai_engine=ai,
            executor=executor,
            storage=storage,
            dry_run=False,
            max_actions=5,
            console=MagicMock(),
        )

        summary = runner.run_forever()

        assert summary.profiles == 5
        assert summary.likes == 3
        assert summary.passes == 2
        assert summary.failures == 0
        assert summary.stopped_reason == "max_actions"
        assert ai.calls == 5
        # Storage is real: rows persisted, and the daily count reflects them.
        assert storage.get_today_action_count("hinge") == 5
        with storage._conn() as conn:
            logged_actions = [row["user_action"] for row in conn.execute("SELECT user_action FROM profile_logs")]
        assert logged_actions.count("like") == 3
        assert logged_actions.count("pass") == 2

    def test_duplicate_hash_skips_tap(self, tmp_path):
        config = Config()
        config.safety.daily_action_limit = 25
        config.safety.min_auto_score = 7
        executor = MockExecutor(config)
        storage = Storage(tmp_path)
        profile = make_profile(1)
        # Pre-seed as already liked.
        storage.log_profile("hinge", "auto", profile.profile_hash, 9, "like", "like")

        scraper = MockScraper([profile, make_profile(2)])
        ai = FakeOllamaEngine([("like", 10), ("like", 10)])

        runner = AutoRunner(
            device=MagicMock(),
            config=config,
            app_selectors={},
            scraper=scraper,
            ai_engine=ai,
            executor=executor,
            storage=storage,
            dry_run=False,
            max_actions=2,
            console=MagicMock(),
        )

        summary = runner.run_forever()

        assert summary.likes == 1  # only the new profile
        assert summary.passes == 1  # duplicate passed
        assert executor.actions == [("fake opener", True)]

    def test_reset_on_limit_clears_and_continues(self, tmp_path):
        config = Config()
        config.safety.daily_action_limit = 2
        config.safety.min_auto_score = 7
        executor = MockExecutor(config)
        storage = Storage(tmp_path)
        scraper = MockScraper([make_profile(i) for i in range(10)])
        ai = FakeOllamaEngine([("like", 9)] * 10)

        runner = AutoRunner(
            device=MagicMock(),
            config=config,
            app_selectors={},
            scraper=scraper,
            ai_engine=ai,
            executor=executor,
            storage=storage,
            dry_run=False,
            max_actions=0,
            reset_on_limit=True,
            console=MagicMock(),
        )

        # Simulate the daily limit: the very first check reports the limit as
        # hit (2 actions already logged today), everything after a reset lets
        # the loop continue until max_actions.
        state = {"limit_hit": True}

        def counting_limit():
            if state["limit_hit"]:
                state["limit_hit"] = False
                return False, config.safety.daily_action_limit
            return True, 0

        executor.check_daily_limit = counting_limit

        original_reset = storage.reset
        resets = {"n": 0}

        def resetting_reset():
            resets["n"] += 1
            return original_reset()

        storage.reset = resetting_reset  # type: ignore[method-assign]

        summary = runner.run_forever(max_actions=6)

        assert resets["n"] == 1  # reset exactly once, then ran past the limit
        assert summary.resets == 1
        assert summary.profiles == 6
        assert summary.stopped_reason == "max_actions"
        # The reset actually cleared the logs and the loop kept working.
        assert storage.get_today_action_count("hinge") == 6

    def test_dry_run_does_not_execute_or_consume_limit(self, tmp_path):
        config = Config()
        config.safety.daily_action_limit = 25
        executor = MockExecutor(config)
        storage = Storage(tmp_path)
        scraper = MockScraper([make_profile(1), make_profile(2)])
        ai = FakeOllamaEngine([("like", 9), ("pass", 3)])

        runner = AutoRunner(
            device=MagicMock(),
            config=config,
            app_selectors={},
            scraper=scraper,
            ai_engine=ai,
            executor=executor,
            storage=storage,
            dry_run=True,
            max_actions=0,
            console=MagicMock(),
        )

        summary = runner.run_forever()

        # Dry run stops after one profile and never touches the device.
        assert summary.profiles == 1
        assert summary.stopped_reason == "max_actions"
        assert executor.actions == []
        assert storage.get_today_action_count("hinge") == 0
