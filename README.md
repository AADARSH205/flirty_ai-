# dating-copilot

**100% free, local macOS → Android CLI controller** for automating profile reading and opener drafting on **Hinge** and **Bumble**.

- **Zero paid APIs / Zero cloud calls** — All AI runs locally via [Ollama](https://ollama.com) (`qwen3-vl:4b-instruct` by default)
- **Safety-first** — Default **Copilot Mode** requires human approval before sending
- **No hardcoded coordinates** — Dynamic tap/scroll from `uiautomator2` XML bounds
- **HyperOS 3 / Android 16 ready** — Handles Redmi Turbo 5 tap injection locks

---

## 📋 Requirements

### macOS Host
- macOS 13+ (Ventura/Sonoma/Sequoia)
- Python 3.11+
- Homebrew

### Android Device (Tested: Redmi Turbo 5 — HyperOS 3 / Android 16, 1268×2756)
- **USB Debugging** enabled
- **USB Debugging (Security settings)** enabled ⚠️ **Critical for HyperOS**
- **Install via USB** enabled ⚠️ **Critical for HyperOS**
- `uiautomator2` supports Android 7+ (API 24+)

### Local AI (Ollama)
- Ollama installed and running
- Model pulled: `ollama pull qwen3-vl:4b-instruct` (or your preferred VLM)

---

## 🚀 Quick Start

### 1. macOS Setup

```bash
# Install dependencies
brew install python@3.11 adb ollama

# Start Ollama service
brew services start ollama

# Pull the vision model (≈2.5 GB)
ollama pull qwen3-vl:4b-instruct

# Verify Ollama is running
curl http://localhost:11434/api/tags
```

### 2. Redmi Turbo 5 / HyperOS 3 Setup

> **⚠️ CRITICAL:** HyperOS blocks tap injection by default. You MUST enable these two settings:

1. **Settings → Additional settings → Developer options**
2. Enable **USB debugging**
3. Enable **USB debugging (Security settings)** — *This allows `INJECT_EVENTS` permission*
4. Enable **Install via USB** — *Required for security settings to work*
5. Connect via USB, authorize "Allow USB debugging" on phone
6. Verify: `adb devices` shows your device

### 3. Project Setup

```bash
cd /path/to/dating-copilot

# Create virtual environment
python3 -m venv .venv
source .venv/bin/activate

# Install Python dependencies
pip install -r requirements.txt

# Verify installation
python main.py --help
```

---

## 🎮 Usage

### Copilot Mode (Default — Human-in-the-loop)
```bash
# Hinge (default)
python main.py

# Bumble
python main.py --app bumble

# Tinder
python main.py --app tinder

# Dry run (scrape + analyze only, no taps)
python main.py --dry-run
```

**Interactive Controls:**
| Key | Action |
|-----|--------|
| `Enter` | Scan current profile |
| `1` `2` `3` | Like + type selected opener (pauses before Send) |
| `p` | Pass |
| `r` | Regenerate openers (optional tweak) |
| `s` | Skip (no action) |
| `q` | Quit |

### Auto Mode (Fully Automated — unattended, zero input)
```bash
# Run until the daily limit, a scheduled break, or 3 consecutive UI failures
python main.py --mode auto

# Stop after N profiles (safe for testing / cron)
python main.py --mode auto --max-actions 10

# Add a pause for you: wait for Enter on the terminal before starting
python main.py --mode auto --confirm-start

# Keep swiping after the daily limit by clearing logged rows and continuing
python main.py --mode auto --max-actions 60 --reset-on-limit

# See everything it would do, but never tap (stops after 1 profile)
python main.py --mode auto --dry-run
```

**Auto Mode behavior**
- **No `input()`** — it never blocks waiting for a keypress.
- **`quit` support** — on a terminal, type `q`/`quit` (or Ctrl+C) at any time to stop. Piped stdin also works: `echo quit | python main.py --mode auto` stops the run. A closed/empty stdin (`/dev/null`, cron) does not stop it — the loop runs to its real limit instead.
- **Exit reasons** are printed in the run summary: `max_actions`, `daily_limit(N/25)`, `consecutive_failures`, `user_quit`, `user_interrupt`.
- **Dry run never taps** — it scrapes, analyzes, decides and logs `dry_run` rows without calling the executor at all. It always stops after 1 profile.
- **Decision policy** — `LIKE_IF_ABOVE_THRESHOLD` (default; likes when the Ollama score ≥ `min_auto_score`), or set `policy: like_all` / `policy: pass_all` in code via `DecisionPolicy` if you need a different rule.

**Daily limit & reset semantics (important)**
- The per-day counter (`storage.get_today_action_count`) already resets automatically each calendar day; it counts only real `like`/`pass` rows, so `dry_run` rows and skips don't consume the budget.
- `--reset-on-limit` is **not** the automatic daily rollover. On hitting the daily limit it deletes logged rows (clearing the counter and the match/ab-test tables) and keeps running. Use it for an intentional "reset and keep swiping" session, not as a substitute for waiting for the next day.
- `--reset-rows` clears logged rows but keeps the schema; `--reset` deletes `data/history.db` entirely. Both work offline with no ADB and are idempotent (a second run reports `Removed 0 profile log row(s)`).

### CLI flags added for automation
| Flag | Purpose |
|------|--------|
| `--max-actions N` | Stop auto mode after N profiles (default: 0 = until daily limit/breaks/failures) |
| `--confirm-start` | Interactive: wait for Enter before auto mode starts |
| `--reset-on-limit` | On daily limit, clear logged rows and keep running instead of stopping |
| `--reset` | Delete `data/history.db` entirely (offline) |
| `--reset-rows` | Delete all log rows but keep the schema (offline) |

### Wireless ADB
```bash
# Find phone IP: Settings → About phone → Status → IP address
python main.py --wireless 192.168.1.xxx
```

### Diagnostics & Debugging
```bash
# Full setup check (ADB, uiautomator2, tap permissions, Ollama)
python main.py --setup-check

# UI Inspector — dumps clickable nodes + saves debug_overlay.png
python main.py --inspect

# Statistics from local SQLite
python main.py --stats
```

---

## ⚙️ Configuration

### `config.yaml`
```yaml
app: "hinge"                     # "hinge", "bumble", or "tinder"

ollama:
  url: "http://localhost:11434/api/chat"
  model: "qwen3-vl:4b-instruct"
  timeout_sec: 90
  max_images: 2
  image_max_width: 720
  image_jpeg_quality: 75

scraping:
  scroll_steps: 3
  scroll_dwell_min_sec: 1.2
  scroll_dwell_max_sec: 2.5

safety:
  daily_action_limit: 25
  min_auto_score: 7
  tap_jitter_px: 18
  between_profile_min_sec: 8.0
  between_profile_max_sec: 20.0
  break_every_n_actions: 10
  break_duration_sec: 120

preferences: |
  - Prefer profiles with thoughtful prompts, humor, food, travel, or active hobbies.
  - Pass on blank bios, single-word prompts, or Instagram-promotion-only accounts.

opener_vibe: |
  - Casual, witty, grounded, and natural.
  - Strictly 1 short sentence (under 18 words).
  - Reference a concrete detail from her prompt or photo.
  - Never use "hey", generic pickup lines, physical-only compliments, or forced emojis.
```

### `selectors.yaml`
Externalized UI selectors for all apps. Update these when app updates break buttons — **no Python edits needed**.

```yaml
hinge:
  like_button:
    - resource_id: "co.hinge.app:id/like_button"
    - content_desc_contains: "Like"
  pass_button:
    - resource_id: "co.hinge.app:id/pass_button"
  comment_input:
    - resource_id: "co.hinge.app:id/comment_input"
  send_button:
    - resource_id: "co.hinge.app:id/send_button"
  ignore_texts:
    - "Discover", "Standouts", "Matches", "Likes You", ...

bumble:
  like_button:
    - resource_id: "com.bumble.app:id/like_button"
    - resource_id: "com.bumble.app:id/right_swipe_button"
  pass_button:
    - resource_id: "com.bumble.app:id/pass_button"
    - resource_id: "com.bumble.app:id/left_swipe_button"
  comment_input:
    - resource_id: "com.bumble.app:id/comment_input"
  send_button:
    - resource_id: "com.bumble.app:id/send_button"
  ignore_texts:
    - "Discover", "Matches", "Spotlight", "SuperSwipe", ...

tinder:
  like_button:
    - content_desc_contains: "Swipe right"
    - text_contains: "Super Like"
  pass_button:
    - content_desc_contains: "Swipe left"
    - text_contains: "Nope"
  comment_input:
    - resource_id: "com.tinder:id/send_message_input"
  send_button:
    - resource_id: "com.tinder:id/message_send_button"
  ignore_texts:
    - "Discover", "Matches", "Premium", "Tinder Plus", "Tinder Gold", ...
```

---

## 📊 Data & Privacy

- **100% Local** — All data stays on your Mac
- **SQLite Database** — `data/history.db` stores:
  - Profile hashes (for deduplication)
  - Fit scores, decisions, openers used
  - Timing & latency metrics
- **No Analytics / No Telemetry**

View stats anytime:
```bash
python main.py --stats
```

---

## 🛠 Troubleshooting

### "Tap injection blocked / SecurityException / INJECT_EVENTS"
**HyperOS 3 requires two extra developer options:**
1. Settings → Additional settings → Developer options
2. ✅ **USB debugging (Security settings)**
3. ✅ **Install via USB**
4. Reconnect USB, re-authorize debugging

### "uiautomator2 agent not running / connection refused"
HyperOS kills background services. The tool auto-restarts `atx-agent`, but you can manually:
```bash
adb shell am start -n com.github.uiautomator/.MainActivity
```

### "Ollama connection refused"
```bash
# Check Ollama is running
brew services list | grep ollama
# Or start manually
ollama serve
```

### "Model not found"
```bash
ollama pull qwen3-vl:4b-instruct
# Or change model in config.yaml
```

### "FastInputIME not working / keyboard issues"
- Tool auto-falls back to clipboard paste
- On exit, original keyboard is restored via `atexit`/`SIGINT` hooks
- If stuck: Settings → Languages & input → Physical keyboard → toggle

### Wireless ADB disconnects
```bash
# Re-pair
adb tcpip 5555
adb connect <PHONE_IP>:5555
```

---

## 📁 Project Structure

```
dating-copilot/
├── AGENTS.md              # This spec
├── README.md              # You are here
├── requirements.txt       # Python deps
├── config.yaml            # User preferences, safety, Ollama
├── selectors.yaml         # Hinge/Bumble UI selectors (externalized)
├── main.py                # CLI entry point
├── data/
│   └── history.db         # SQLite (gitignored)
└── src/
    ├── __init__.py
    ├── automation.py      # AutoRunner loop: dry-run safety, quit polling, resets
    ├── config_loader.py   # YAML loading & validation
    ├── device.py          # uiautomator2 wrapper, gestures, IME, setup check
    ├── inspector.py       # UI dumper + debug_overlay.png
    ├── scraper.py         # Multi-scroll extraction + JPEG compression
    ├── ai_engine.py       # Ollama VLM + JSON repair
    ├── actions.py         # Like/Pass/Opener + safety caps
    └── storage.py         # SQLite logging & stats
```

---

## 🔒 Safety & Ethics

- **Rate Limited** — Default 25 actions/day, configurable
- **Human-Like Delays** — Randomized scrolls, taps, inter-profile waits
- **Break Scheduling** — Mandatory 2-min break every 10 actions
- **Failure Protection** — Auto-aborts after 3 consecutive UI failures
- **Copilot Default** — You approve every opener before sending
- **No Swiping Automation** — Only taps Like/Pass buttons (not swipe gestures)

> **Use responsibly.** Respect platform ToS and other users. This tool is for personal assistance only.

---

## 📄 License

MIT License — Free for personal use.

---

## 🙏 Acknowledgments

- [uiautomator2](https://github.com/openatx/uiautomator2) — Android automation
- [Ollama](https://ollama.com) — Local LLM runtime
- [qwen-vl](https://github.com/QwenLM/Qwen-VL) — Vision model
- [Rich](https://github.com/Textualize/rich) — Terminal UI