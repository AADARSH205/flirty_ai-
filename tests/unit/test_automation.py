"""Unit tests for the unattended automation layer.

Covers: decision policy, non-interactive stdin detection, AutoRunner loop
limits/breaks/failures, the one-shot dry-run path, and Storage.reset().
"""

import sys
from pathlib import Path
from unittest.mock import MagicMock, Mock

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent / "src"))

from src.automation import (
    AutoRunner,
    DecisionPolicy,
    RunSummary,
    reset_history_db,
    run_autonomous,
    stdin_is_interactive,
)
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
        runner.run_once()
        assert executor.actions == [("opener one", False)]  # auto_send=False in dry run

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
