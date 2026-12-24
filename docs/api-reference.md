# API Reference

## Core Modules

### `src.config_loader`

#### `Config` (dataclass)
Main configuration container.

```python
@dataclass
class Config:
    app: str = "hinge"                    # "hinge", "bumble", or "tinder"
    ollama: OllamaConfig = field(default_factory=OllamaConfig)
    scraping: ScrapingConfig = field(default_factory=ScrapingConfig)
    safety: SafetyConfig = field(default_factory=SafetyConfig)
    preferences: str = ""
    opener_vibe: str = ""
```

#### `OllamaConfig` (dataclass)
```python
@dataclass
class OllamaConfig:
    url: str = "http://localhost:11434/api/chat"
    model: str = "qwen3-vl:4b-instruct"
    timeout_sec: int = 90
    max_images: int = 2
    image_max_width: int = 720
    image_jpeg_quality: int = 75
```

#### `ScrapingConfig` (dataclass)
```python
@dataclass
class ScrapingConfig:
    scroll_steps: int = 3
    scroll_dwell_min_sec: float = 1.2
    scroll_dwell_max_sec: float = 2.5
```

#### `SafetyConfig` (dataclass)
```python
@dataclass
class SafetyConfig:
    daily_action_limit: int = 25
    min_auto_score: int = 7
    tap_jitter_px: int = 18
    between_profile_min_sec: float = 8.0
    between_profile_max_sec: float = 20.0
    break_every_n_actions: int = 10
    break_duration_sec: int = 120
```

#### Functions

```python
def load_config(config_path: Path, selectors_path: Path) -> tuple[Config, dict[str, Any]]:
    """Load and validate config.yaml and selectors.yaml."""
```

```python
def get_app_selectors(selectors: dict[str, Any], app: str) -> dict[str, Any]:
    """Get selectors for the current app with validation."""
```

---

### `src.device`

#### `DeviceInfo` (dataclass)
```python
@dataclass
class DeviceInfo:
    serial: str
    width: int
    height: int
    dpi: int
```

#### `DeviceManager` Class

```python
class DeviceManager:
    def __init__(self, config: Config):
        """Initialize with config."""
```

**Connection Methods:**
```python
def connect_usb(self) -> u2.Device:
    """Connect via USB."""

def connect_wireless(self, ip: str, port: int = 5555) -> u2.Device:
    """Connect via Wireless ADB. Runs `adb connect` first."""
```

**Information Methods:**
```python
def get_device_info(self) -> DeviceInfo:
    """Get device info including screen size."""

def run_setup_check(self, ollama_url: str, model_name: str) -> dict[str, Any]:
    """Run 4-point diagnostic check. Returns dict with results and errors."""
```

**Element Finding:**
```python
def find_element(self, selector_cfg: list[dict[str, Any]], require_clickable: bool = True) -> Optional[dict[str, Any]]:
    """
    Find element by priority selectors.
    
    Iterates through selector_cfg in order (priority), scanning entire tree for each rule.
    This ensures rule #1 is exhausted before falling back to rule #2.
    
    Args:
        selector_cfg: List of selector criteria dicts
        require_clickable: If True, only match nodes with clickable="true"
    
    Returns:
        Dict with bounds, center, resource_id, content_desc, text, class
    """
```

**Interaction Methods:**
```python
def human_tap(self, bounds: tuple[int, int, int, int], jitter_px: Optional[int] = None) -> bool:
    """Tap center of bounds with random jitter clamped inside element."""

def human_scroll_down(self) -> bool:
    """Humanized scroll down with randomized start/end ratios."""

def type_text_safe(self, text: str) -> bool:
    """Type text using FastInputIME with clipboard fallback."""

def press_back(self) -> None:
    """Press back button."""
```

**System Methods:**
```python
def ensure_agent_responsive(self) -> bool:
    """Check uiautomator2 agent is alive by querying window_size(). Reconnects on failure."""

def keep_screen_on(self, enable: bool = True) -> None:
    """Keep screen on during operation."""

def restore_ime(self) -> None:
    """Restore original input method."""

def screenshot(self) -> Image.Image:
    """Take screenshot as PIL Image."""

def dump_hierarchy(self) -> str:
    """Dump UI hierarchy."""
```

---

### `src.inspector`

#### `UIInspector` Class

```python
class UIInspector:
    def __init__(self, device: DeviceManager):
        """Initialize with DeviceManager."""
```

```python
def inspect(self, output_path: Path = Path("debug_overlay.png")) -> None:
    """Dump clickable nodes and save annotated screenshot."""
```

---

### `src.scraper`

#### `ScrapedProfile` (dataclass)
```python
@dataclass
class ScrapedProfile:
    texts: list[str]              # Preserved top-to-bottom visual order
    images_b64: list[str]         # Base64 JPEG images (max 2 by default)
    profile_hash: str             # SHA256 of sorted texts (16 char)
    raw_xml: str                  # Full UI hierarchy XML
```

#### `ProfileScraper` Class

```python
class ProfileScraper:
    def __init__(self, device: DeviceManager, config: Config, app_selectors: dict[str, Any]):
        """Initialize with device, config, and app selectors."""
```

```python
def scrape_profile(self) -> ScrapedProfile:
    """
    Scrape current profile with multi-scroll.
    
    Preserves top-to-bottom visual order of texts.
    Only sorts when computing profile_hash for deduplication.
    Stops early if screen stops changing (2 stable scrolls).
    """
```

---

### `src.ai_engine`

#### `AIResult` (dataclass)
```python
@dataclass
class AIResult:
    decision: str              # "like" or "pass"
    fit_score: int             # 1-10
    reason: str                # One sentence explanation
    hook_used: str             # Specific detail referenced
    openers: list[str]         # Exactly 3 openers
    raw_response: str          # Raw Ollama response
```

#### `AIEngine` Class

```python
class AIEngine:
    def __init__(self, config: Config):
        """Initialize with config."""
```

```python
def analyze_profile(self, profile: ScrapedProfile) -> AIResult:
    """
    Send profile to Ollama and parse JSON response.
    
    Includes automatic retry (1 retry) on timeout or JSON error.
    """
```

```python
def regenerate_openers(self, profile: ScrapedProfile, previous: AIResult, tweak: str = "") -> AIResult:
    """
    Regenerate openers without re-scraping.
    
    Keeps original decision, fit_score, reason, hook_used.
    Only updates openers based on optional user tweak.
    """
```

**Internal Methods:**
```python
def _build_prompt(self, profile: ScrapedProfile) -> str:
    """Build VLM prompt with profile text, preferences, vibe rules, and min_auto_score."""

def _build_regenerate_prompt(self, profile: ScrapedProfile, previous: AIResult, tweak: str) -> str:
    """Build prompt for opener regeneration."""

def _parse_response(self, content: str, profile: ScrapedProfile) -> AIResult:
    """Parse and repair JSON response from VLM."""

def _extract_json(self, content: str) -> Optional[str]:
    """Extract JSON object from content, handling markdown fences."""

def _repair_json(self, json_str: str) -> str:
    """Repair common JSON formatting issues (trailing commas, control chars in strings)."""
```

---

### `src.actions`

#### `ActionResult` (dataclass)
```python
@dataclass
class ActionResult:
    success: bool
    action: str                # "like", "pass", "skip"
    message: str
    opener_used: Optional[str] = None
```

#### `ActionExecutor` Class

```python
class ActionExecutor:
    def __init__(self, device: DeviceManager, config: Config, app_selectors: dict[str, Any], storage: Storage):
        """Initialize with device, config, app selectors, and storage."""
```

```python
def check_daily_limit(self) -> tuple[bool, int]:
    """Check if daily action limit reached. Returns (can_proceed, current_count)."""
```

```python
def execute_pass(self) -> ActionResult:
    """Execute pass action. Checks daily limit and agent health."""
```

```python
def execute_like_with_opener(self, opener_text: str, auto_send: bool = False) -> ActionResult:
    """
    Execute like with opener. Handles app-specific flows:
    
    - Hinge: Tap Like → wait for comment input → type opener → (auto_send: tap Send)
    - Bumble: Tap Like (swipes right) → copy opener to clipboard
    """
```

```python
def wait_between_profiles(self) -> None:
    """Randomized wait between profiles (configurable range)."""
```

```python
def check_break_needed(self, action_count: int) -> bool:
    """Check if it's time for a break."""
```

```python
def take_break(self) -> None:
    """Take a scheduled break (configurable duration)."""
```

```python
def should_abort_auto_mode(self) -> bool:
    """Check if auto mode should abort due to consecutive failures (3)."""
```

---

### `src.storage`

#### `ProfileLog` (dataclass)
```python
@dataclass
class ProfileLog:
    id: Optional[int]
    timestamp: str
    app: str
    mode: str
    profile_hash: str
    fit_score: int
    ai_decision: str
    user_action: str
    hook_used: str
    chosen_opener: str
    latency_ms: int
    raw_text_json: str
```

#### `Storage` Class

```python
class Storage:
    def __init__(self, data_dir: Path):
        """Initialize SQLite database at data_dir/history.db."""
```

```python
def has_seen_profile(self, profile_hash: str) -> bool:
    """
    Check if profile was already processed.
    
    Only counts rows where user_action IN ('like', 'pass').
    Dry-run, skip, and failed actions don't lock out profiles.
    """
```

```python
def get_today_action_count(self, app: str) -> int:
    """Get count of actions taken today for app (only like/pass)."""
```

```python
def log_profile(
    self,
    app: str,
    mode: str,
    profile_hash: str,
    fit_score: int,
    ai_decision: str,
    user_action: str,
    hook_used: str = "",
    chosen_opener: str = "",
    latency_ms: int = 0,
    raw_texts: list[str] = None,
) -> int:
    """Log a profile interaction. Returns row ID."""
```

```python
def render_stats(self) -> None:
    """Display statistics summary using rich tables."""
```

---

## CLI Interface

### `main.py`

```bash
python main.py [OPTIONS]
```

#### Options

| Option | Description | Default |
|--------|-------------|---------|
| `--app {hinge,bumble,tinder}` | Target app (overrides config) | config.yaml |
| `--mode {copilot,auto}` | Operation mode | copilot |
| `--dry-run` | Analyze only, no taps | False |
| `--inspect` | Run UI inspector + save debug_overlay.png | False |
| `--setup-check` | Run diagnostic check | False |
| `--wireless IP` | Connect via Wireless ADB (IP:5555) | USB |
| `--stats` | Show statistics (works offline) | False |

#### Modes

**Copilot Mode (Default)**
- Interactive human-in-the-loop
- Press Enter to scan
- Keys: `1`/`2`/`3` (like + opener), `p` (pass), `r` (regen), `s` (skip), `q` (quit)

**Auto Mode**
- Fully automated
- Requires BOTH `decision="like"` AND `fit_score >= min_auto_score`
- Respects daily limits, breaks, failure tracking
- Ctrl+C to stop

**Dry Run**
- Scrapes, analyzes, logs — no taps
- Works in both Copilot and Auto modes
- Auto dry-run exits after one profile

---

## Configuration Reference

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
  - Your preferences here...

opener_vibe: |
  - Your opener style rules...
```

### `selectors.yaml`

```yaml
hinge:
  like_button:
    - resource_id: "co.hinge.app:id/like_button"
    - content_desc_contains: "Like"
  pass_button:
    - resource_id: "co.hinge.app:id/pass_button"
    - content_desc_contains: "Pass"
    - resource_id: "co.hinge.app:id/skip_button"
    - content_desc_contains: "Skip"
  comment_input:
    - resource_id: "co.hinge.app:id/comment_input"
    - class: "android.widget.EditText"
    - content_desc_contains: "Add a comment"
  send_button:
    - resource_id: "co.hinge.app:id/send_button"
    - content_desc_contains: "Send"
  ignore_texts:
    - "Discover"
    - "Standouts"
    # ... more ignore texts

bumble:
  like_button:
    - resource_id: "com.bumble.app:id/like_button"
    - content_desc_contains: "Like"
    - resource_id: "com.bumble.app:id/right_swipe_button"
  pass_button:
    - resource_id: "com.bumble.app:id/pass_button"
    - content_desc_contains: "Pass"
    - resource_id: "com.bumble.app:id/left_swipe_button"
    - content_desc_contains: "Nope"
  comment_input:
    - resource_id: "com.bumble.app:id/comment_input"
    - class: "android.widget.EditText"
    - content_desc_contains: "Add a comment"
  send_button:
    - resource_id: "com.bumble.app:id/send_button"
    - content_desc_contains: "Send"
  ignore_texts:
    - "Discover"
    - "Matches"
    # ... more ignore texts

tinder:
  like_button:
    - content_desc_contains: "Swipe right"
    - text_contains: "Super Like"
  pass_button:
    - content_desc_contains: "Swipe left"
    - text_contains: "Nope"
  comment_input:
    - resource_id: "com.tinder:id/send_message_input"
    - content_desc_contains: "Type a message"
  send_button:
    - resource_id: "com.tinder:id/message_send_button"
    - content_desc_contains: "Send"
  ignore_texts:
    - "Discover"
    - "Matches"
    - "Premium"
    - "Tinder Plus"
    - "Tinder Gold"
    # ... more ignore texts
```

**Selector Priority:**
1. `resource_id` (most reliable)
2. `content_desc_contains` (accessibility label)
3. `text_contains` (risky - can match bio text)
4. `class` (for input fields)

**Best Practices:**
- Always lead with `resource_id`
- Use `content_desc_contains` as fallback
- Comment out `text_contains` for buttons (matches bio text)
- Test with `--inspect` after app updates

---

## Error Handling

All modules return structured results rather than throwing for expected failures:

```python
# Device methods return bool
success = device.human_tap(bounds)

# Action methods return ActionResult
result = executor.execute_like_with_opener(opener)
if not result.success:
    print(result.message)

# AI methods raise on unexpected errors (network, parse after retry)
try:
    ai_result = ai_engine.analyze_profile(profile)
except RuntimeError as e:
    # Handle Ollama failures
```

---

## Extending the System

### Adding a New App

1. Add app to `config.yaml` and `selectors.yaml`
2. Update `get_app_selectors()` validation in `config_loader.py`
3. Add app-specific flow in `actions.py` if needed
4. Test with `--inspect`

### Adding a New Action

```python
# In ActionExecutor
def execute_superlike(self) -> ActionResult:
    element = self.device.find_element(self.app_selectors["superlike_button"])
    if not element:
        return ActionResult(False, "superlike", "Button not found")
    success = self.device.human_tap(element["bounds"])
    return ActionResult(success, "superlike", "Done" if success else "Failed")
```

### Custom AI Prompt

Override `_build_prompt()` in a subclass or modify `config.yaml` preferences/vibe.

---

## Version Compatibility

| Component | Version | Notes |
|-----------|---------|-------|
| Python | 3.11+ | Required |
| uiautomator2 | 3.0.4 | No agent_alive/service |
| Ollama | 0.1.0+ | API v1 |
| Android | 7+ (API 24+) | Tested on 16 |
| HyperOS | 3 | Requires security settings |