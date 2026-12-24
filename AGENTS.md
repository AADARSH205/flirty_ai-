# AGENTS.md — Local Dating Copilot (OpenCode Build Spec)

## 1. Project Overview
Build a 100% free, local macOS-to-Android CLI controller (`dating-copilot`) that automates profile reading and opener drafting for **Hinge** and **Bumble** running on a **Redmi Turbo 5 (HyperOS 3 / Android 16, 1268x2756)** over USB or Wireless ADB.

- **Zero paid APIs / Zero cloud calls:** All AI inference runs locally via **Ollama** (`http://localhost:11434/api/chat`, default model `qwen3-vl:4b-instruct`).
- **Safety-first default:** Defaults to **Copilot Mode** (human-in-the-loop approval before sending). Also supports `--mode auto` and `--dry-run`.
- **No hardcoded pixel coordinates:** All taps and swipes must derive dynamically from `uiautomator2` XML node `bounds` or `d.window_size()`.

---

## 2. Tech Stack & Dependencies
- **Python:** 3.11+
- **Packages (`requirements.txt`):**
  - `uiautomator2`
  - `Pillow`
  - `requests`
  - `pyyaml`
  - `rich`
- **Stdlib:** `sqlite3`, `xml.etree.ElementTree`, `hashlib`, `json`, `argparse`, `atexit`, `signal`, `random`, `time`, `base64`, `io`, `re`, `pathlib`

---

## 3. Required Repository Structure
Create every file below with complete, production-ready, well-typed code. Do not leave `# TODO` stubs or placeholder functions.

```text
dating-copilot/
├── AGENTS.md              # This specification
├── README.md              # macOS + Redmi Turbo 5 (HyperOS 3) setup & usage guide
├── requirements.txt       # Python dependencies
├── config.yaml            # User preferences, vibe rules, Ollama settings, safety caps
├── selectors.yaml         # Externalized Hinge & Bumble UI selectors
├── main.py                # CLI entry point & mode orchestration
├── data/                  # Runtime directory (auto-created, gitignored)
│   └── history.db         # Local SQLite database
└── src/
    ├── __init__.py
    ├── config_loader.py   # Loads & validates config.yaml and selectors.yaml
    ├── device.py          # uiautomator2 wrapper, humanized gestures, IME/clipboard typing
    ├── inspector.py       # --inspect clickable UI dump + debug_overlay.png generator
    ├── scraper.py         # Multi-scroll text extraction + compressed JPEG screenshots
    ├── ai_engine.py       # Ollama VLM prompt builder, strict JSON parser & repairer
    ├── actions.py         # Like, Pass, Opener typing, and safety cap enforcement
    └── storage.py         # SQLite persistence, profile deduplication & --stats
```

---

## 4. Target Device Constraints (Redmi Turbo 5 / HyperOS 3 / Android 16)
1. **HyperOS Tap Injection Lock:** Standard `USB debugging` only allows read-only dumps. HyperOS throws `SecurityException` / `INJECT_EVENTS` unless **USB debugging (Security settings)** and **Install via USB** are enabled in Developer Options. `src/device.py` MUST catch this and print clear fix instructions.
2. **Text Entry:** Never use raw `adb shell input text` (breaks on spaces, apostrophes, emojis). Use `uiautomator2`'s `FastInputIME` (`d.set_input_ime(True)` + `d.send_keys(text, clear=True)`). If blocked or verification fails, automatically fall back to `d.set_clipboard(text)` and prompt the user to paste.
3. **IME Cleanup Hook:** Register an `atexit` / `finally` / `SIGINT` handler that always runs `d.set_input_ime(False)` on exit so the user's normal keyboard is restored.
4. **Dynamic Geometry:** Never hardcode pixel coordinates for 1268x2756. Always compute swipe paths from `d.window_size()` ratios and tap targets from parsed XML `bounds` (`[x1,y1][x2,y2]`).

---

## 5. Module-by-Module Requirements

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
Externalize all button matching rules for `hinge`, `bumble` and `tinder` so UI updates never require Python edits. Support priority matching by `resource_ids`, `content_desc_contains`, and `text_contains` for:
- `like_button`
- `pass_button`
- `comment_input` (e.g., `android.widget.EditText`)
- `send_button`
- `ignore_texts` (app chrome/nav labels to strip during scraping, e.g., `"Discover"`, `"Standouts"`, `"Matches"`, `"Likes You"`)

### `src/device.py`
- Connect via USB (`u2.connect()`) or Wireless ADB (`u2.connect(f"{ip}:5555")`).
- `human_tap(bounds, jitter_px)`: Tap center of `[x1,y1][x2,y2]` with random offset clamped strictly inside the element's bounds.
- `human_scroll_down()`: Randomized start/end Y ratios (`0.72-0.78` -> `0.24-0.32`), slight X drift (`0.45-0.55`), duration `0.28-0.48s`.
- `find_element(selector_cfg)`: Parse live `d.dump_hierarchy(compressed=False)` and return matching node bounds.
- `type_text_safe(text)`: Copy to clipboard first, attempt `FastInputIME`, fall back gracefully if blocked.
- `run_setup_check(ollama_url, model_name)`: Verify (1) ADB device connected, (2) `uiautomator2` agent responsive + screen size, (3) tap injection permission test (catching HyperOS `INJECT_EVENTS`), and (4) Ollama reachable + configured model pulled.

### `src/inspector.py`
- Dump all clickable UI nodes (`index`, `resource-id`, `content-desc`, `text`, `class`, `bounds`) into a clean `rich` table.
- Save `debug_overlay.png` with numbered red bounding boxes drawn on top of the current screenshot using `Pillow` so the user can map Hinge/Bumble buttons in 30 seconds.

### `src/scraper.py`
- Loop up to `scroll_steps` times:
  - Capture screenshot, resize to `image_max_width`, encode as JPEG base64.
  - Extract deduplicated `text` and `content-desc` strings, filtering out `ignore_texts`.
  - Compute XML hierarchy hash before/after scrolling; stop scrolling early if the screen stops changing (end of profile).
  - Dwell randomly between scrolls (`scroll_dwell_min_sec` to `scroll_dwell_max_sec`).
- Return `ScrapedProfile(texts, images_b64, profile_hash)`.

### `src/ai_engine.py`
- Send extracted text + up to `max_images` screenshots to Ollama `/api/chat` with `"stream": False` and `"format": "json"`.
- Required JSON schema:
```json
{
  "decision": "like | pass",
  "fit_score": 8,
  "reason": "One concise sentence explaining why.",
  "hook_used": "Exact prompt or photo detail referenced",
  "openers": [
    "Option 1 (playful/light)",
    "Option 2 (curious/observational)",
    "Option 3 (short & punchy)"
  ]
}
```
- Include a JSON repair parser (strips markdown code fences and extracts `{...}` if needed) plus 1 automatic retry on malformed JSON or transient timeout.
- Support `regenerate_openers(profile, previous_result, user_tweak)` without re-scraping the phone.

### `src/actions.py`
- Enforce `daily_action_limit` using today's count from `storage.py` (persists across restarts).
- `execute_pass()`: Locate and tap `pass_button`.
- `execute_like_with_opener(opener_text, auto_send=False)`:
  - Copy opener to clipboard.
  - Tap `like_button`, wait briefly, focus `comment_input`, type opener via `type_text_safe`.
  - If `auto_send=False` (Copilot Mode): pause and instruct user to review and tap Send on the phone.
  - If `auto_send=True` (Auto Mode): locate and tap `send_button` (dismissing soft keyboard via `d.press("back")` if `send_button` is obscured).
- Track consecutive UI failures; abort Auto Mode cleanly after 3 consecutive failures (protects against popups/paywalls).

### `src/storage.py`
- Initialize `data/history.db` with table `profile_logs`:
  - `id`, `timestamp`, `app`, `mode`, `profile_hash`, `fit_score`, `ai_decision`, `user_action`, `hook_used`, `chosen_opener`, `latency_ms`, `raw_text_json`
- Provide `has_seen_profile(profile_hash)`, `get_today_action_count(app)`, `log_profile(...)`, and `render_stats()` for `--stats`.

### `main.py` (CLI Interface)
Support all flags cleanly via `argparse`:
- `--app hinge|bumble|tinder` (overrides `config.yaml`)
- `--mode copilot|auto` (default: `copilot`)
- `--dry-run` (scrape, analyze, display, and log without tapping Like/Pass)
- `--inspect` (run UI inspector + save `debug_overlay.png`)
- `--setup-check` (run 4-point diagnostic check)
- `--wireless <PHONE_IP>` (connect via Wireless ADB on port 5555)
- `--stats` (display `rich` summary table from SQLite)

**Copilot Mode Interactive Controls:**
- `[Enter]` to scan the current profile
- After analysis renders in a `rich` panel:
  - `1` / `2` / `3`: Like + type selected opener (pauses before Send)
  - `p`: Pass
  - `r`: Regenerate openers (prompts for optional one-line tweak)
  - `s`: Skip (no action on phone)
  - `q`: Quit gracefully

---

## 6. Verification & Definition of Done
After creating all files, verify:
1. All Python files compile cleanly with `python3 -m py_compile main.py src/*.py`.
2. `python3 main.py --help` runs without import errors.
3. `config.yaml` and `selectors.yaml` parse cleanly with `yaml.safe_load`.
4. `README.md` includes exact macOS Homebrew/venv/Ollama commands and Redmi Turbo 5 HyperOS 3 Developer Options steps.