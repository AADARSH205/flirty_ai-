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
) -> int:
    """Automated mode loop."""
    console.print("\n[bold yellow]AUTO MODE[/bold yellow] - Press Ctrl+C to stop\n")

    if dry_run:
        console.print("[yellow]DRY RUN - Analyzing one profile only[/yellow]")

    action_count = 0

    try:
        while True:
            # Check daily limit
            can_proceed, count = executor.check_daily_limit()
            if not can_proceed:
                console.print(f"[red]Daily limit reached ({count}/{config.safety.daily_action_limit})[/red]")
                break

            # Check break needed
            if executor.check_break_needed(action_count):
                executor.take_break()

            # Scan
            console.print(f"[dim]Scanning profile #{action_count + 1}...[/dim]")
            start_time = time.time()
            profile = scraper.scrape_profile()

            # Deduplication (only counts actual likes/passes)
            if storage.has_seen_profile(profile.profile_hash):
                console.print("[yellow]Duplicate profile, passing...[/yellow]")
                if not dry_run:
                    executor.execute_pass()
                action_count += 1
                executor.wait_between_profiles()
                continue

            # Analyze
            console.print("[dim]Analyzing...[/dim]")
            ai_start = time.time()
            ai_result = ai_engine.analyze_profile(profile)
            latency_ms = int((time.time() - start_time) * 1000)  # Total time including AI

            console.print(f"  Score: {ai_result.fit_score}/10 | Decision: {ai_result.decision} | Hook: {ai_result.hook_used}")

            # Require BOTH decision == "like" AND fit_score >= min_auto_score
            if ai_result.decision != "like" or ai_result.fit_score < config.safety.min_auto_score:
                console.print(f"  [dim]Below threshold (decision={ai_result.decision}, score={ai_result.fit_score} < {config.safety.min_auto_score}), passing[/dim]")
                if not dry_run:
                    executor.execute_pass()
                storage.log_profile(
                    config.app, "auto", profile.profile_hash, ai_result.fit_score,
                    ai_result.decision, "pass", ai_result.hook_used, "", latency_ms, profile.texts
                )
            else:
                console.print(f"  [green]Above threshold, liking with opener[/green]")
                if not dry_run:
                    opener = ai_result.openers[0]  # Use first opener in auto mode
                    result = executor.execute_like_with_opener(opener, auto_send=True, hook_used=ai_result.hook_used)
                    if not result.success:
                        console.print(f"  [red]Failed: {result.message}[/red]")
                        if executor.should_abort_auto_mode():
                            console.print("[red]Too many failures, aborting auto mode[/red]")
                            break
                    storage.log_profile(
                        config.app, "auto", profile.profile_hash, ai_result.fit_score,
                        ai_result.decision, "like" if result.success else "failed",
                        ai_result.hook_used, opener if result.success else "", latency_ms, profile.texts
                    )

            action_count += 1

            if dry_run:
                # In dry-run auto mode, run once and exit
                console.print("[yellow]DRY RUN complete - exiting auto mode[/yellow]")
                break

            executor.wait_between_profiles()

    except KeyboardInterrupt:
        console.print("\n[yellow]Stopped by user[/yellow]")

    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="dating-copilot: Local AI dating assistant for Hinge & Bumble",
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
    parser.add_argument("--app", choices=["hinge", "bumble"], help="Target app (overrides config)")
    parser.add_argument("--mode", choices=["copilot", "auto"], default="copilot", help="Operation mode")
    parser.add_argument("--dry-run", action="store_true", help="Analyze only, no taps")
    parser.add_argument("--inspect", action="store_true", help="Run UI inspector")
    parser.add_argument("--setup-check", action="store_true", help="Run diagnostic check")
    parser.add_argument("--wireless", metavar="IP", help="Connect via Wireless ADB (IP:5555)")
    parser.add_argument("--stats", action="store_true", help="Show statistics (works offline)")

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
            return run_auto_mode(device, config, app_selectors, scraper, ai_engine, executor, storage, args.dry_run)
        else:
            return run_copilot_mode(device, config, app_selectors, scraper, ai_engine, executor, storage, args.dry_run)
    finally:
        device.keep_screen_on(False)
        device.restore_ime()


if __name__ == "__main__":
    sys.exit(main())