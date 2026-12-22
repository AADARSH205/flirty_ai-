# Troubleshooting Guide

## Common Issues & Solutions

### Connection Issues

#### "Tap injection blocked / SecurityException / INJECT_EVENTS"
**Cause:** HyperOS 3 blocks `INJECT_EVENTS` permission by default.

**Fix:**
1. Settings → Additional settings → Developer options
2. ✅ **USB debugging**
3. ✅ **USB debugging (Security settings)** — *Critical!*
4. ✅ **Install via USB** — *Required for security settings to work*
5. Reconnect USB cable
6. Re-authorize "Allow USB debugging" on phone
7. Run `python main.py --setup-check` to verify

#### "uiautomator2 agent not running / connection refused"
**Cause:** HyperOS aggressively kills background services like `atx-agent`.

**Fix:**
```bash
# Restart atx-agent manually
adb shell am start -n com.github.uiautomator/.MainActivity

# Or reconnect ADB
adb kill-server && adb start-server
adb devices
```

The tool automatically checks and restarts the agent via `ensure_agent_responsive()`.

#### "ADB device not found"
**Fix:**
```bash
# Check connection
adb devices

# If unauthorized, re-authorize on phone
# If no devices, check USB cable/port

# For wireless
adb tcpip 5555
adb connect <PHONE_IP>:5555
```

#### Wireless ADB keeps disconnecting
**Fix:**
```bash
# Ensure same WiFi network
# Disable battery optimization for ADB/app
# Increase ADB timeout
adb connect <PHONE_IP>:5555

# Use wired for reliability
```

---

### Ollama / AI Issues

#### "Ollama connection refused"
**Fix:**
```bash
# Check if running
brew services list | grep ollama

# Start service
brew services start ollama

# Or run manually
ollama serve

# Verify
curl http://localhost:11434/api/tags
```

#### "Model 'qwen3-vl:4b-instruct' not found"
**Fix:**
```bash
# Pull the model
ollama pull qwen3-vl:4b-instruct

# List available models
ollama list

# Or change model in config.yaml
```

#### "Ollama request timed out"
**Cause:** VLM inference taking too long (large images, slow hardware).

**Fixes:**
1. Reduce `image_max_width` in `config.yaml` (default: 720)
2. Reduce `max_images` (default: 2)
3. Increase `timeout_sec` (default: 90)
4. Use smaller model: `qwen3-vl:4b-instruct` is optimized

#### "JSON parse failed" / AI returns malformed JSON
**Cause:** VLM sometimes includes preamble/postamble or formatting issues.

**Fix:** The tool includes automatic JSON repair:
- Strips markdown code fences
- Fixes trailing commas
- Repairs control characters in strings
- Retries once on failure

If persistent, check Ollama logs: `ollama logs`

#### AI gives generic/poor openers
**Fixes:**
1. Update `preferences` in `config.yaml` with your specific tastes
2. Update `opener_vibe` with your style preferences
3. Ensure profile text is being extracted (run `--inspect`)
4. Try regenerating openers with `r` key in Copilot mode

---

### UI / Selector Issues

#### "Like/Pass button not found"
**Cause:** App update changed resource IDs or UI structure.

**Fix:**
1. Run `python main.py --inspect` on the profile screen
2. Check `debug_overlay.png` for numbered bounding boxes
3. Find the correct button in the rich table output
4. Update `selectors.yaml` with new `resource_id` or `content_desc_contains`
5. Prioritize `resource_id` > `content_desc_contains` > `text_contains`

#### Script taps wrong element (e.g., taps bio text "I like dogs")
**Cause:** `text_contains: "Like"` matches bio text.

**Fix:** The tool now requires `clickable="true"` for buttons. But if still happening:
1. Remove or comment out `text_contains` fallbacks in `selectors.yaml`
2. Use only `resource_id` and `content_desc_contains`
3. Run `--inspect` to verify correct element is found

#### "Comment input not found after like" (Hinge)
**Cause:** Timing issue or UI change.

**Fix:**
1. Increase wait time in `actions.py` (currently 0.5-1.2s)
2. Run `--inspect` after tapping Like to find comment input selector
3. Update `comment_input` in `selectors.yaml`

#### "Send button not found" (Hinge Auto mode)
**Cause:** Soft keyboard obscuring send button.

**Fix:** The tool presses Back to dismiss keyboard before finding Send. If still failing:
1. Run `--inspect` with keyboard open
2. Update `send_button` selector
3. Check for "Send" vs "Post" text differences

---

### Performance Issues

#### Slow scraping / analysis
**Fixes:**
1. Reduce `scroll_steps` in `config.yaml` (default: 3)
2. Reduce `image_max_width` (default: 720)
3. Reduce `max_images` (default: 2)
4. Lower JPEG quality (default: 75)

#### Phone gets hot / battery drains
**Fixes:**
1. Reduce daily action limit
2. Increase `between_profile_min_sec` / `max_sec`
3. Increase `break_duration_sec`
4. Keep phone plugged in during sessions

#### "Too many failures, aborting auto mode"
**Cause:** 3 consecutive UI failures (popups, UI changes, connection issues).

**Fix:**
1. Run `--setup-check` to verify basics
2. Check for persistent popups (premium upsells, etc.)
3. Run `--inspect` to verify selectors
4. Restart apps and phone if needed

---

### Data / Storage Issues

#### "Profile already seen" on new profiles
**Cause:** Hash collision or deduplication too aggressive.

**Fix:**
1. Check `data/history.db` for existing entries
2. The hash is based on profile text content
3. Very similar profiles may have same hash
4. Delete `data/history.db` to reset (loses stats)

#### Stats not showing / wrong counts
**Fix:**
```bash
# Check database directly
sqlite3 data/history.db "SELECT * FROM profile_logs;"

# Verify date filtering
sqlite3 data/history.db "SELECT date(timestamp), COUNT(*) FROM profile_logs GROUP BY date(timestamp);"
```

---

### Keyboard / Input Issues

#### FastInputIME not working / text not entering
**Fix:** The tool falls back to clipboard:
1. Text is copied to clipboard automatically
2. Long-press input field → Paste
3. Press Enter when prompted

#### Phone keyboard stuck on FastInputIME after crash
**Fix:**
```bash
# Restore via ADB
adb shell ime list -a
adb shell ime set com.android.inputmethod.latin/.LatinIME

# Or on phone: Settings → Languages & input → Default keyboard
```

#### Emojis / special characters broken
**Cause:** `adb shell input text` doesn't handle these.

**Fix:** The tool uses `FastInputIME.send_keys()` which handles Unicode. If broken:
1. Use clipboard fallback (automatic)
2. Check Ollama model output encoding

---

### Configuration Issues

#### Config changes not taking effect
**Fix:** Restart the application. Config is loaded once at startup.

#### Want to use different model
**Fix:** Edit `config.yaml`:
```yaml
ollama:
  model: "llava:7b"  # or any vision model
```

#### Want to adjust safety limits
**Fix:** Edit `config.yaml`:
```yaml
safety:
  daily_action_limit: 50    # Increase/decrease
  min_auto_score: 8         # Stricter threshold
  break_every_n_actions: 5  # More frequent breaks
```

---

## Diagnostic Commands

```bash
# Full system check
python main.py --setup-check

# UI element inspection
python main.py --inspect

# View statistics
python main.py --stats

# Test with dry run
python main.py --dry-run

# Verbose logging (add to main.py or run with)
python -m logging main.py  # if logging configured
```

## Log Files

Check logs in:
- `logs/dating_copilot.log` — General debug log
- `logs/dating_copilot_errors.log` — Error log (JSON format)

Enable debug logging by modifying `logging.conf` or setting:
```python
import logging
logging.basicConfig(level=logging.DEBUG)
```

---

## Getting Help

1. **Run diagnostics first**: `--setup-check`, `--inspect`, `--stats`
2. **Check existing issues**: GitHub Issues
3. **Provide context when reporting**:
   - Device model, Android version, HyperOS version
   - App version (Hinge/Bumble)
   - Full error message / log output
   - `debug_overlay.png` if selector issue
   - Config.yaml (redacted)

## Known Limitations

| Limitation | Workaround |
|------------|------------|
| Hinge prompt-specific hearts not targeted | AI references visible card; manual scroll if needed |
| Bumble no opener on Like (Discovery) | Opener copied to clipboard for match |
| Single device only | Run multiple instances with different ports |
| No cloud sync | Export/import `data/history.db` |
| Android 7+ required | Use supported device |