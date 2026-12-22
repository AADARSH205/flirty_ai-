# Architecture Overview

## System Design

```
┌─────────────────────────────────────────────────────────────────────┐
│                         macOS Host                                  │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  ┌───────────┐  │
│  │   main.py   │──│  config.yaml │  │ selectors.yaml│  │  Ollama   │  │
│  │  (CLI)      │  │  (settings)  │  │  (UI rules)  │  │ (Local VLM)│  │
│  └──────┬──────┘  └─────────────┘  └─────────────┘  └───────────┘  │
│         │                                                              │
│         ▼                                                              │
│  ┌─────────────────────────────────────────────────────────────┐    │
│  │                    Python Modules (src/)                     │    │
│  │  ┌──────────┐ ┌──────────┐ ┌──────────┐ ┌────────────────┐  │    │
│  │  │config_   │ │ device.py│ │inspector │ │  scraper.py    │  │    │
│  │  │loader    │ │          │ │.py       │ │                │  │    │
│  │  └──────────┘ └────┬─────┘ └──────────┘ └───────┬────────┘  │    │
│  │                    │                           │            │    │
│  │  ┌──────────┐      │                    ┌──────┴──────┐    │    │
│  │  │ai_engine │◄─────┘                    │  actions.py │    │    │
│  │  │.py       │    JSON + Images          │             │    │    │
│  │  └────┬─────┘                             └──────┬──────┘    │    │
│  │       │                                        │            │    │
│  │  ┌────┴─────┐                         ┌─────────┴───────┐  │    │
│  │  │ storage. │                         │  DeviceManager  │  │    │
│  │  │py        │                         │  (uiautomator2) │  │    │
│  │  └──────────┘                         └────────┬────────┘  │    │
│  └─────────────────────────────────────────────────┼──────────┘    │
│                                                   │               │
└───────────────────────────────────────────────────┼───────────────┘
                                                    │ USB/WiFi ADB
                                                    ▼
┌─────────────────────────────────────────────────────────────────────┐
│                      Android Device                                 │
│  ┌─────────────────────────────────────────────────────────────┐   │
│  │                  uiautomator2 Server (atx-agent)             │   │
│  │  ┌──────────┐ ┌──────────┐ ┌──────────┐ ┌────────────────┐  │   │
│  │  │   Hinge  │ │  Bumble  │ │ Settings │ │  System UI     │  │   │
│  │  │   App    │ │   App    │ │          │ │                │  │   │
│  │  └──────────┘ └──────────┘ └──────────┘ └────────────────┘  │   │
│  └─────────────────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────────────────┘
```

## Module Responsibilities

### `config_loader.py`
- Loads and validates `config.yaml` and `selectors.yaml`
- Provides typed `Config` dataclass with nested configs
- Validates app selection, Ollama settings, safety limits

### `device.py` — `DeviceManager`
- uiautomator2 connection management (USB + Wireless ADB)
- Humanized gestures: `human_tap()`, `human_scroll_down()`
- Safe text entry: `type_text_safe()` with FastInputIME + clipboard fallback
- IME cleanup hooks (atexit, SIGINT, SIGTERM)
- Setup diagnostics: `run_setup_check()`
- Element finding: `find_element()` with priority ordering
- Screen keep-alive, agent health checks

### `inspector.py` — `UIInspector`
- Dumps clickable UI hierarchy as rich table
- Generates `debug_overlay.png` with numbered bounding boxes
- Helps map Hinge/Bumble buttons in 30 seconds

### `scraper.py` — `ProfileScraper`
- Multi-scroll extraction (configurable steps)
- Screenshot capture + JPEG compression (720px max width)
- Text extraction preserving top-to-bottom visual order
- XML hierarchy hash for end-of-profile detection
- SHA256 profile hash for deduplication

### `ai_engine.py` — `AIEngine`
- Ollama VLM communication with `format="json"`
- Prompt building with user preferences + opener vibe rules
- JSON extraction from markdown fences
- JSON repair (trailing commas, control chars in strings)
- Opener regeneration without re-scraping
- Structured `AIResult` output

### `actions.py` — `ActionExecutor`
- Safety caps: daily limits, break scheduling, failure tracking
- App-specific Like flows:
  - **Hinge**: Tap Like → wait for comment input → type opener
  - **Bumble**: Tap Like (swipes right) → copy opener to clipboard
- Auto-send (Hinge only) with keyboard dismissal
- Popup dismissal (match, upsell, etc.)
- Consecutive failure tracking for auto-mode abort

### `storage.py` — `Storage`
- SQLite persistence (`data/history.db`)
- Profile deduplication via `has_seen_profile()`
- Daily action counting (only counts like/pass)
- Rich statistics rendering (`--stats`)

### `main.py` — CLI Orchestrator
- Argument parsing with all flags
- Mode routing: Copilot / Auto / Dry-run
- Special commands: `--inspect`, `--setup-check`, `--stats`, `--wireless`
- Interactive Copilot loop with rich panels
- Auto-mode loop with safety checks
- Cleanup on exit (screen off, IME restore)

## Data Flow

```
┌─────────────┐     ┌─────────────┐     ┌─────────────┐     ┌─────────────┐
│   Device    │     │  Scraper    │     │  AI Engine  │     │  Actions    │
│  (u2)       │────►│ (scroll +   │────►│ (Ollama)    │────►│ (tap + type)│
│             │     │  screenshot)│     │             │     │             │
└─────────────┘     └─────────────┘     └─────────────┘     └─────────────┘
       ▲                                        │                   │
       │                                        ▼                   ▼
       │                                 ┌─────────────┐     ┌─────────────┐
       │                                 │  Storage    │     │  Popup      │
       └────────────────────────────────►│ (log + dedup)│     │  Handler    │
                                         └─────────────┘     └─────────────┘
```

## Configuration Flow

```
config.yaml ──────► Config dataclass ──────► All modules
selectors.yaml ──► AppSelectors dict ─────► DeviceManager, Actions
     │
     └─► OllamaConfig, ScrapingConfig, SafetyConfig
```

## Safety Architecture

```
┌────────────────────────────────────────────────────────────┐
│                    SAFETY LAYERS                            │
├────────────────────────────────────────────────────────────┤
│  1. Config: daily_action_limit, min_auto_score, breaks    │
│  2. Storage: has_seen_profile (dedup), get_today_count    │
│  3. Actions: check_daily_limit(), check_break_needed()    │
│  4. Auto-mode: requires decision="like" AND score>=threshold│
│  5. Failure tracking: abort after 3 consecutive failures  │
│  6. Human-in-the-loop default (Copilot mode)              │
│  7. IME auto-restore on exit (atexit, signals)            │
└────────────────────────────────────────────────────────────┘
```

## Extensibility Points

### Adding New Apps
1. Add app config to `config.yaml`
2. Add selectors to `selectors.yaml` with priority ordering
3. Implement app-specific flow in `actions.py` (if needed)
4. Update `get_app_selectors()` validation

### Adding New AI Models
1. Update `ollama.model` in `config.yaml`
2. Adjust prompt in `ai_engine.py:_build_prompt()` if needed
3. Test JSON output format compatibility

### Adding New Actions
1. Add method to `ActionExecutor`
2. Add selector to `selectors.yaml`
3. Update CLI in `main.py` if user-facing

## Technology Stack

| Layer | Technology |
|-------|------------|
| Language | Python 3.11+ |
| Android Automation | uiautomator2 3.0.4 |
| Image Processing | Pillow 10.4.0 |
| HTTP Client | requests 2.32.3 |
| Configuration | PyYAML 6.0.1 |
| Terminal UI | Rich 13.7.1 |
| Local LLM | Ollama (qwen3-vl:4b-instruct) |
| Database | SQLite3 (stdlib) |
| Testing | pytest 7.4+ |
| Formatting | Black 23+ |
| Linting | Ruff 0.1+ |
| Type Checking | MyPy 1.7+ |

## Security Considerations

- **No network calls except**: ADB (local), Ollama (localhost:11434)
- **No credentials stored** — Uses ADB authorization
- **Local database only** — SQLite in `data/history.db`
- **IME restoration guaranteed** — Multiple cleanup hooks
- **Rate limiting enforced** — Configurable daily caps
- **Human approval default** — Copilot mode requires explicit action