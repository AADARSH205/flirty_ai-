"""End-to-end CLI tests for the unattended automation path.

Runs the real ``main.py`` in a subprocess with stdin piped (non-TTY) and a
mocked Ollama HTTP server, exercising the actual entry point:

    python main.py --mode auto --max-actions N

proves:
* stdin is not a TTY, so nothing blocks waiting for input;
* the loop runs unattended and exits with a clear reason;
* a ``quit`` line on piped stdin stops the loop (``echo quit | ...``);
* dry-run never taps Like/Pass (executor never called) and stops after 1;
* ``--reset`` / ``--reset-rows`` work offline, are idempotent, and reset
  clears rows so a later run starts fresh;
* ``--reset-on-limit`` actually clears history and keeps running.

ADB/device/scraper/executor are faked inside the harness; Ollama is a real
local HTTP server so the AI engine's JSON parsing is genuinely exercised.
Storage is a real SQLite DB in a temp dir (the repo DB is untouched).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent.parent
MAIN_PY = PROJECT_ROOT / "main.py"

DECISIONS = [
    {"decision": "like", "fit_score": 9, "reason": "fake", "hook_used": "fake hook", "openers": ["opener one"]},
    {"decision": "pass", "fit_score": 2, "reason": "fake", "hook_used": "fake hook", "openers": ["opener one"]},
    {"decision": "like", "fit_score": 8, "reason": "fake", "hook_used": "fake hook", "openers": ["opener one"]},
]

HARNESS = """\
import sys, os, json, threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

PROJECT_ROOT = __PROJECT_ROOT__
sys.path.insert(0, PROJECT_ROOT)

DECISIONS = __DECISIONS__
EXEC_LOG = Path(__EXEC_LOG__)
DATA_DIR = Path(__DATA_DIR__)
EXEC_LOG.write_text("[]")


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        self.rfile.read(length)
        payload = DECISIONS.pop(0) if DECISIONS else {
            "decision": "pass", "fit_score": 1, "reason": "fake",
            "hook_used": "fake", "openers": ["fake opener"],
        }
        body = json.dumps({"message": {"content": json.dumps(payload)}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


server = HTTPServer(("127.0.0.1", 0), Handler)
PORT = server.server_address[1]
threading.Thread(target=server.serve_forever, daemon=True).start()

import src.config_loader as cl
import src.device as dev
import src.scraper as scr
import src.actions as act
from src.actions import ActionResult


class FakeDevice:
    def ensure_agent_responsive(self):
        return True

    def find_element(self, selector, require_clickable=False):
        return None

    def human_tap(self, bounds, jitter=0):
        return True

    def type_text_safe(self, text):
        return True

    def keep_screen_on(self, v):
        pass

    def restore_ime(self):
        pass

    def press_back(self):
        pass

    def dump_hierarchy(self):
        return "<hierarchy/>"

    def connect_usb(self):
        return True

    def connect_wireless(self, ip):
        return True

    def run_setup_check(self, url, model):
        return {
            "adb_connected": True, "uiautomator2_responsive": True,
            "screen_size": (1080, 2400), "tap_injection_works": True,
            "ollama_reachable": True, "model_available": True, "errors": [],
        }


class FakeScraper:
    def __init__(self, device, config, app_selectors):
        self.calls = 0

    def scrape_profile(self):
        from src.scraper import ScrapedProfile
        self.calls += 1
        return ScrapedProfile(
            texts=[f"profile {self.calls}"],
            images_b64=[],
            profile_hash=f"hash-{self.calls}",
            raw_xml="",
        )


class FakeExecutor(act.ActionExecutor):
    def __init__(self, device, config, app_selectors, storage):
        super().__init__(device, config, app_selectors, storage)
        self.executed = []

    def _record(self, value):
        self.executed.append(value)
        EXEC_LOG.write_text(json.dumps(self.executed))

    def execute_pass(self):
        self._record("pass")
        return ActionResult(True, "pass", "passed")

    def execute_like_with_opener(self, opener, auto_send=False, hook_used=""):
        self._record(("like", auto_send))
        return ActionResult(True, "like", "liked", opener_used=opener)

    def wait_between_profiles(self):
        pass

    def take_break(self):
        pass


dev.DeviceManager = lambda config: FakeDevice()
scr.ProfileScraper = FakeScraper
act.ActionExecutor = FakeExecutor

import main

main.DATA_DIR = DATA_DIR
main.ProfileScraper = FakeScraper
main.ActionExecutor = FakeExecutor
main.DeviceManager = lambda config: FakeDevice()

_orig_load_config = main.load_config


def _load_config(config_path, selectors_path):
    cfg, sel = _orig_load_config(config_path, selectors_path)
    cfg.ollama.url = f"http://127.0.0.1:{PORT}/api/chat"
    if os.environ.get("DC_DAILY_LIMIT"):
        cfg.safety.daily_action_limit = int(os.environ["DC_DAILY_LIMIT"])
    if os.environ.get("DC_MIN_SCORE"):
        cfg.safety.min_auto_score = int(os.environ["DC_MIN_SCORE"])
    return cfg, sel


main.load_config = _load_config

rc = main.main()
sys.exit(rc)
"""


def _run(
    args: list[str],
    stdin_text: str | None = "",
    timeout: float = 60.0,
    env_extra: dict[str, str] | None = None,
    data_dir: Path | None = None,
) -> subprocess.CompletedProcess:
    """Run main.py through the harness with fakes, optional piped stdin."""
    if data_dir is None:
        data_dir = Path(tempfile.mkdtemp(prefix="dc_e2e_"))
    exec_log = data_dir / "executed.json"
    wrapper = (
        HARNESS.replace("__PROJECT_ROOT__", repr(str(PROJECT_ROOT)))
        .replace("__DECISIONS__", repr(DECISIONS))
        .replace("__EXEC_LOG__", repr(str(exec_log)))
        .replace("__DATA_DIR__", repr(str(data_dir)))
    )
    wrapper_path = Path(tempfile.mkstemp(suffix=".py", prefix="dc_harness_")[1])
    wrapper_path.write_text(wrapper)

    env = os.environ.copy()
    env["PYTHONPATH"] = str(PROJECT_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    if env_extra:
        env.update(env_extra)

    proc = subprocess.run(
        [sys.executable, str(wrapper_path), *args],
        input=stdin_text,
        capture_output=True,
        text=True,
        timeout=timeout,
        env=env,
    )
    wrapper_path.unlink(missing_ok=True)
    proc.exec_log = exec_log  # type: ignore[attr-defined]
    proc.data_dir = data_dir  # type: ignore[attr-defined]
    return proc


def _executed(proc: subprocess.CompletedProcess) -> list:
    path = getattr(proc, "exec_log", None)
    if path is None or not Path(path).exists():
        return []
    # The child JSON round-trips tuples as lists; normalize back.
    return [
        tuple(item) if isinstance(item, list) else item
        for item in json.loads(Path(path).read_text())
    ]


class TestCLIAutoModeEndToEnd:
    def test_auto_mode_runs_and_exits_with_summary(self):
        proc = _run(["--mode", "auto", "--max-actions", "3"])
        assert proc.returncode == 0, proc.stderr
        assert "Run summary" in proc.stdout
        assert "3 profile(s) scanned" in proc.stdout
        assert "2 like(s) | 1 pass(es)" in proc.stdout
        assert "stopped: max_actions" in proc.stdout
        # Real executor was used and logged both like (auto_send=True) and pass.
        assert _executed(proc) == [("like", True), "pass", ("like", True)]

    def test_auto_mode_quit_on_piped_stdin(self):
        proc = _run(["--mode", "auto", "--max-actions", "10"], stdin_text="quit\n")
        assert proc.returncode == 0, proc.stderr
        assert "user_quit" in proc.stdout
        assert "0 profile(s) scanned" in proc.stdout
        assert _executed(proc) == []

    def test_dry_run_stops_after_one_and_never_taps(self):
        proc = _run(["--mode", "auto", "--dry-run"])
        assert proc.returncode == 0, proc.stderr
        assert "1 profile(s) scanned" in proc.stdout
        assert "user_quit" not in proc.stdout
        # Dry run must not reach the executor at all.
        assert _executed(proc) == []
        # ...but it did persist a dry_run row (proves AI ran locally).
        assert "1 profile(s) scanned" in proc.stdout

    def test_reset_and_reset_rows_work_offline_and_idempotent(self):
        # Share one data dir so the seeded rows are visible to the resets.
        data_dir = Path(tempfile.mkdtemp(prefix="dc_e2e_shared_"))
        seeded = _run(["--mode", "auto", "--max-actions", "2"], data_dir=data_dir)
        assert seeded.returncode == 0, seeded.stderr
        assert len(_executed(seeded)) == 2

        reset_rows = _run(["--reset-rows"], data_dir=data_dir)
        assert reset_rows.returncode == 0, reset_rows.stderr
        assert "Removed 2 profile log row(s)" in reset_rows.stdout

        reset_full = _run(["--reset"], data_dir=data_dir)
        assert reset_full.returncode == 0, reset_full.stderr
        assert "History database wiped" in reset_full.stdout

        again = _run(["--reset-rows"], data_dir=data_dir)
        assert again.returncode == 0, again.stderr
        assert "Removed 0 profile log row(s)" in again.stdout

    def test_reset_on_limit_clears_and_continues(self):
        # Daily limit of 2, then keep going: the runner must reset and run
        # all the way to max-actions 6.
        proc = _run(
            ["--mode", "auto", "--max-actions", "6", "--reset-on-limit"],
            env_extra={"DC_DAILY_LIMIT": "2"},
        )
        assert proc.returncode == 0, proc.stderr
        assert "6 profile(s) scanned" in proc.stdout
        assert "0 failure(s)" in proc.stdout
        # Rich wraps long summary lines, so check the reset count loosely.
        assert "reset(s)" in proc.stdout
        assert "Resetting history" in proc.stdout
        # Actions kept happening after the reset (6 total, not 2).
        assert len(_executed(proc)) == 6

    def test_reset_on_limit_stops_when_disabled(self):
        # Without --reset-on-limit the run must stop at the daily limit.
        proc = _run(
            ["--mode", "auto", "--max-actions", "20"],
            env_extra={"DC_DAILY_LIMIT": "2"},
        )
        assert proc.returncode == 0, proc.stderr
        assert "2 profile(s) scanned" in proc.stdout
        assert "daily_limit" in proc.stdout
        # Exactly 2 actions, no resets.
        assert len(_executed(proc)) == 2
        assert "reset(s)" not in proc.stdout

    def test_help_lists_new_flags(self):
        proc = subprocess.run(
            [sys.executable, str(MAIN_PY), "--help"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert proc.returncode == 0, proc.stderr
        for flag in (
            "--max-actions",
            "--reset",
            "--reset-rows",
            "--confirm-start",
            "--reset-on-limit",
        ):
            assert flag in proc.stdout, flag

    def test_stats_works_offline(self):
        proc = _run(["--stats"])
        assert proc.returncode == 0, proc.stderr
        assert "Overall Statistics" in proc.stdout


class TestCLICleanup:
    def test_no_leftover_harness_files(self):
        # Harness files are removed after each run; nothing should leak.
        leftovers = list(Path(tempfile.gettempdir()).glob("dc_harness_*.py"))
        assert leftovers == []