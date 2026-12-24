#!/usr/bin/env python3
"""dating-copilot: Local AI dating assistant for Hinge & Bumble."""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from rich.console import Console
from rich.panel import Panel
from rich.prompt import Prompt

from src.config_loader import load_config, get_app_selectors
from src.device import DeviceManager
from src.inspector import UIInspector
from src.scraper import ProfileScraper
from src.ai_engine import AIEngine
from src.actions import ActionExecutor
from src.storage import Storage
from src.automation import reset_history_db


PROJECT_ROOT = Path(__file__).parent
DATA_DIR = PROJECT_ROOT / "data"
CONFIG_PATH = PROJECT_ROOT / "config.yaml"
SELECTORS_PATH = PROJECT_ROOT / "selectors.yaml"

console = Console()


def print_banner() -> None:
    console.print(Panel.fit(
        "[bold cyan]dating-copilot[/bold cyan] - Local AI Dating Assistant\n"
        "[dim]Hinge & Bumble | Ollama VLM | Zero Cloud[/dim]",
        border_style="cyan"
    ))


def run_setup_check(device: DeviceManager, config) -> int:
    """Run setup diagnostic and return exit code. Works even if ADB not connected."""
    console.print("\n[bold]Running setup check...[/bold]\n")
    results = device.run_setup_check(config.ollama.url, config.ollama.model)

    checks = [
        ("ADB Connected", results["adb_connected"]),
        ("uiautomator2 Responsive", results["uiautomator2_responsive"]),
        ("Screen Size", results["screen_size"] is not None),
        ("Tap Injection Works", results["tap_injection_works"]),
        ("Ollama Reachable", results["ollama_reachable"]),
        ("Model Available", results["model_available"]),
    ]

    for name, passed in checks:
        status = "[green]✓ PASS[/green]" if passed else "[red]✗ FAIL[/red]"
        console.print(f"  {name}: {status}")

    if results["errors"]:
        console.print("\n[bold red]Issues found:[/bold red]")
        for err in results["errors"]:
            console.print(f"  • {err}")

    all_passed = all(passed for _, passed in checks)
    return 0 if all_passed else 1


def run_inspector(device: DeviceManager) -> int:
    """Run UI inspector."""
    inspector = UIInspector(device)
    inspector.inspect(PROJECT_ROOT / "debug_overlay.png")
    return 0


def run_stats(storage: Storage) -> int:
    """Display statistics (works offline, no ADB needed)."""
    storage.render_stats()
    return 0


def run_single_dry_run(
    device: DeviceManager,
    config,
    scraper: ProfileScraper,
    ai_engine: AIEngine,
    storage: Storage,
) -> int:
    """Run a single dry-run scan and exit (for non-interactive mode)."""
    console.print("[dim]Scanning profile...[/dim]")
    start_time = time.time()
    profile = scraper.scrape_profile()

    # Check deduplication
    is_duplicate = storage.has_seen_profile(profile.profile_hash)
    if is_duplicate:
        console.print("[yellow]⚠ Profile already seen (duplicate hash)[/yellow]")

    # AI Analysis
    console.print("[dim]Analyzing with Ollama...[/dim]")
    ai_result = ai_engine.analyze_profile(profile)
    latency_ms = int((time.time() - start_time) * 1000)

    # Display result
    decision_color = "green" if ai_result.decision == "like" else "red"
    panel_content = (
        f"[bold]Decision:[/bold] [{decision_color}]{ai_result.decision.upper()}[/{decision_color}]\n"
        f"[bold]Fit Score:[/bold] {ai_result.fit_score}/10\n"
        f"[bold]Reason:[/bold] {ai_result.reason}\n"
        f"[bold]Hook:[/bold] {ai_result.hook_used}\n\n"
        f"[bold]Openers:[/bold]\n"
    )
    for i, opener in enumerate(ai_result.openers, 1):
        panel_content += f"  [{i}] {opener}\n"

    console.print(Panel(panel_content.strip(), title="📋 Analysis", border_style=decision_color))
    console.print("[yellow]DRY RUN - No actions executed[/yellow]")

    storage.log_profile(
        config.app, "copilot", profile.profile_hash, ai_result.fit_score,
        ai_result.decision, "dry_run", ai_result.hook_used, "", latency_ms, profile.texts
    )
    return 0


def run_copilot_mode(
    device: DeviceManager,
    config,
    app_selectors: dict,
    scraper: ProfileScraper,
    ai_engine: AIEngine,
    executor: ActionExecutor,
    storage: Storage,
    dry_run: bool = False,
) -> int:
    """Interactive Copilot mode loop."""
    import sys
    
    # Handle non-interactive stdin (e.g., timeout, pipes)
    if dry_run and not sys.stdin.isatty():
        console.print("[dim]Non-interactive dry-run: scanning one profile and exiting[/dim]")
        return run_single_dry_run(device, config, scraper, ai_engine, storage)

    console.print("\n[bold green]COPILOT MODE[/bold green] - Press Enter to scan, [q] to quit\n")

    while True:
        try:
            cmd = Prompt.ask(
                "[cyan]Ready[/cyan]",
                choices=["", "q", "quit"],
                default="",
                show_choices=False
            )
            if cmd.lower() in ("q", "quit"):
                break

            # Scan profile
            console.print("[dim]Scanning profile...[/dim]")
            start_time = time.time()
            profile = scraper.scrape_profile()

            # Check deduplication (only counts actual likes/passes)
            is_duplicate = storage.has_seen_profile(profile.profile_hash)
            if is_duplicate:
                console.print("[yellow]⚠ Profile already seen (duplicate hash)[/yellow]")

            # AI Analysis
            console.print("[dim]Analyzing with Ollama...[/dim]")
            ai_start = time.time()
            ai_result = ai_engine.analyze_profile(profile)
            latency_ms = int((time.time() - start_time) * 1000)  # Total time including AI

            # Display result
            decision_color = "green" if ai_result.decision == "like" else "red"
            panel_content = (
                f"[bold]Decision:[/bold] [{decision_color}]{ai_result.decision.upper()}[/{decision_color}]\n"
                f"[bold]Fit Score:[/bold] {ai_result.fit_score}/10\n"
                f"[bold]Reason:[/bold] {ai_result.reason}\n"
                f"[bold]Hook:[/bold] {ai_result.hook_used}\n\n"
                f"[bold]Openers:[/bold]\n"
            )
            for i, opener in enumerate(ai_result.openers, 1):
                panel_content += f"  [{i}] {opener}\n"

            console.print(Panel(panel_content.strip(), title="📋 Analysis", border_style=decision_color))

            if dry_run:
                console.print("[yellow]DRY RUN - No actions executed[/yellow]")
                storage.log_profile(
                    config.app, "copilot", profile.profile_hash, ai_result.fit_score,
                    ai_result.decision, "dry_run", ai_result.hook_used, "", latency_ms, profile.texts
                )
                continue

            # Get user action
            while True:
                if is_duplicate:
                    choices = ["p", "pass", "s", "skip", "q", "quit"]
                    prompt_msg = "\n[bold]Action (duplicate)[/bold]"
                else:
                    choices = ["1", "2", "3", "p", "pass", "r", "regen", "s", "skip", "q", "quit"]
                    prompt_msg = "\n[bold]Action[/bold]"

                action = Prompt.ask(
                    prompt_msg,
                    choices=choices,
                    default="",
                    show_choices=False
                )

                if action in ("q", "quit"):
                    return 0

                if action in ("s", "skip"):
                    storage.log_profile(
                        config.app, "copilot", profile.profile_hash, ai_result.fit_score,
                        ai_result.decision, "skip", ai_result.hook_used, "", latency_ms, profile.texts
                    )
                    console.print("[dim]Skipped[/dim]")
                    break

                if action in ("p", "pass"):
                    result = executor.execute_pass()
                    storage.log_profile(
                        config.app, "copilot", profile.profile_hash, ai_result.fit_score,
                        ai_result.decision, "pass", ai_result.hook_used, "", latency_ms, profile.texts
                    )
                    console.print(f"[{'green' if result.success else 'red'}]{result.message}[/]")
                    break

                if action in ("r", "regen") and not is_duplicate:
                    tweak = Prompt.ask("Tweak (optional)", default="")
                    console.print("[dim]Regenerating openers...[/dim]")
                    ai_result = ai_engine.regenerate_openers(profile, ai_result, tweak)
                    panel_content = (
                        f"[bold]Decision:[/bold] [{decision_color}]{ai_result.decision.upper()}[/{decision_color}]\n"
                        f"[bold]Fit Score:[/bold] {ai_result.fit_score}/10\n"
                        f"[bold]Hook:[/bold] {ai_result.hook_used}\n\n"
                        f"[bold]New Openers:[/bold]\n"
                    )
                    for i, opener in enumerate(ai_result.openers, 1):
                        panel_content += f"  [{i}] {opener}\n"
                    console.print(Panel(panel_content.strip(), title="📋 Regenerated", border_style=decision_color))
                    continue

                if action in ("1", "2", "3") and not is_duplicate:
                    idx = int(action) - 1
                    opener = ai_result.openers[idx]
                    result = executor.execute_like_with_opener(opener, auto_send=False, hook_used=ai_result.hook_used)
                    storage.log_profile(
                        config.app, "copilot", profile.profile_hash, ai_result.fit_score,
                        ai_result.decision, "like" if result.success else "failed",
                        ai_result.hook_used, opener, latency_ms, profile.texts
                    )
                    if result.success:
                        console.print(f"[green]{result.message}[/green]")
                        if config.app == "hinge":
                            console.print("[yellow]→ Review on phone and tap Send when ready[/yellow]")
                        else:
                            console.print("[yellow]→ Opener copied to clipboard for when match occurs[/yellow]")
                    else:
                        console.print(f"[red]{result.message}[/red]")
                    break
                
                if is_duplicate and action in ("1", "2", "3", "r", "regen"):
                    console.print("[dim]Not available for duplicate profiles[/dim]")
                    continue

        except KeyboardInterrupt:
            break
        except Exception as e:
            console.print(f"[red]Error: {e}[/red]")
            continue

    return 0


def run_auto_mode(
    device: DeviceManager,
    config,
    app_selectors: dict,
    scraper: ProfileScraper,
    ai_engine: AIEngine,
    executor: ActionExecutor,
    storage: Storage,
    dry_run: bool = False,
    max_actions: int = 0,
    confirm_start: bool = False,
    reset_on_limit: bool = False,
) -> int:
    """Automated mode loop - fully unattended (zero interactive input).

    Delegates to :class:`src.automation.AutoRunner`, which never calls
    ``input()``/``Prompt.ask`` and exits on a clear reason (daily limit, max
    actions, consecutive failures, ``quit`` input or Ctrl+C).

    ``dry_run=True`` never taps anything: it scrapes, analyzes, decides, logs
    the outcome as ``dry_run`` and stops after one profile.
    """
    from src.automation import AutoRunner, DecisionPolicy

    runner = AutoRunner(
        device,
        config,
        app_selectors,
        scraper,
        ai_engine,
        executor,
        storage,
        dry_run=dry_run,
        policy=DecisionPolicy.LIKE_IF_ABOVE_THRESHOLD,
        max_actions=max_actions,
        confirm_start=confirm_start,
        reset_on_limit=reset_on_limit,
        console=console,
    )
    summary = runner.run_forever(max_actions=max_actions)
    console.print(str(summary))
    if summary.stopped_reason == "daily_limit" and reset_on_limit:
        console.print("[dim]History reset with --reset-on-limit; run again to resume.[/dim]")
    return 0


def run_reset(storage: Storage, *, full: bool, data_dir: Path) -> int:
    """Non-interactive reset (never needs ADB).

    --reset       delete history.db entirely (config/selectors/device untouched)
    --reset-rows  delete every log row but keep the schema
    """
    if full:
        removed = reset_history_db(data_dir)
        console.print(
            "[green]History database wiped.[/green]" if removed
            else "[yellow]No history database found.[/yellow]"
        )
    else:
        count = storage.reset()
        console.print(f"[green]Removed {count} profile log row(s) and cleared match/ab-test data.[/green]")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="dating-copilot: Local AI dating assistant for Hinge, Bumble & Tinder",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python main.py                          # Copilot mode (default)
  python main.py --mode auto              # Auto mode
  python main.py --app bumble --dry-run   # Dry run on Bumble
  python main.py --inspect                # UI inspector + debug_overlay.png
  python main.py --setup-check            # Diagnostic check
  python main.py --wireless 192.168.1.100 # Wireless ADB
  python main.py --stats                  # Show statistics (offline)
        """
    )
    parser.add_argument("--app", choices=["hinge", "bumble", "tinder"], help="Target app (overrides config)")
    parser.add_argument("--mode", choices=["copilot", "auto"], default="copilot", help="Operation mode")
    parser.add_argument("--dry-run", action="store_true", help="Analyze only, no taps")
    parser.add_argument("--inspect", action="store_true", help="Run UI inspector")
    parser.add_argument("--setup-check", action="store_true", help="Run diagnostic check")
    parser.add_argument("--wireless", metavar="IP", help="Connect via Wireless ADB (IP:5555)")
    parser.add_argument("--stats", action="store_true", help="Show statistics (works offline)")
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Delete history.db entirely (offline, no ADB needed) and exit",
    )
    parser.add_argument(
        "--reset-rows",
        action="store_true",
        help="Delete all logged rows but keep the schema (offline, no ADB needed) and exit",
    )
    parser.add_argument(
        "--max-actions",
        type=int,
        default=0,
        metavar="N",
        help="Stop auto mode after N profiles (default: 0 = until daily limit/breaks/failures)",
    )
    parser.add_argument(
        "--confirm-start",
        action="store_true",
        help="Interactive: wait for Enter before auto mode starts (auto mode only)",
    )
    parser.add_argument(
        "--reset-on-limit",
        action="store_true",
        help="On daily limit, clear logged rows and keep running instead of stopping",
    )
    args = parser.parse_args()

    print_banner()

    # Load config (always needed)
    try:
        config, selectors = load_config(CONFIG_PATH, SELECTORS_PATH)
    except Exception as e:
        console.print(f"[red]Config error: {e}[/red]")
        return 1

    # Override app from CLI
    if args.app:
        config.app = args.app

    app_selectors = get_app_selectors(selectors, config.app)

    # Initialize storage (needed for --stats, works offline)
    storage = Storage(DATA_DIR)

    # Handle --reset BEFORE connecting to ADB (offline, safe)
    if args.reset or args.reset_rows:
        return run_reset(storage, full=args.reset, data_dir=DATA_DIR)

    # Handle --stats BEFORE connecting to ADB (works offline)
    if args.stats:
        return run_stats(storage)

    # Initialize device
    device = DeviceManager(config)
    adb_connected = False
    try:
        if args.wireless:
            device.connect_wireless(args.wireless)
        else:
            device.connect_usb()
        adb_connected = True
    except Exception as e:
        if args.setup_check:
            # Allow --setup-check to run even if ADB fails
            console.print(f"[yellow]ADB connection failed: {e}[/yellow]")
            console.print("[dim]Running setup check with available info...[/dim]")
        else:
            console.print(f"[red]Connection failed: {e}[/red]")
            return 1

    # Keep screen on
    if adb_connected:
        device.keep_screen_on(True)

    # Initialize components
    scraper = ProfileScraper(device, config, app_selectors)
    ai_engine = AIEngine(config)
    executor = ActionExecutor(device, config, app_selectors, storage)

    # Handle --setup-check (works with or without ADB)
    if args.setup_check:
        if adb_connected:
            device.keep_screen_on(False)
        return run_setup_check(device, config)

    # Handle --inspect (requires ADB)
    if args.inspect:
        if not adb_connected:
            console.print("[red]--inspect requires ADB connection[/red]")
            return 1
        device.keep_screen_on(False)
        return run_inspector(device)

    # Run main mode (requires ADB)
    if not adb_connected:
        console.print("[red]ADB connection required for Copilot/Auto mode[/red]")
        return 1

    try:
        if args.mode == "auto":
            return run_auto_mode(
        device, config, app_selectors, scraper, ai_engine, executor, storage,
        args.dry_run, args.max_actions, args.confirm_start, args.reset_on_limit,
    )
        else:
            return run_copilot_mode(device, config, app_selectors, scraper, ai_engine, executor, storage, args.dry_run)
    finally:
        device.keep_screen_on(False)
        device.restore_ime()


if __name__ == "__main__":
    sys.exit(main())