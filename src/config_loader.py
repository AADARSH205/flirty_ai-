"""Configuration loader for dating-copilot."""
from __future__ import annotations

import yaml
from pathlib import Path
from typing import Any
from dataclasses import dataclass, field


@dataclass
class OllamaConfig:
    url: str = "http://localhost:11434/api/chat"
    model: str = "qwen3-vl:4b-instruct"
    timeout_sec: int = 90
    max_images: int = 2
    image_max_width: int = 720
    image_jpeg_quality: int = 75


@dataclass
class ScrapingConfig:
    scroll_steps: int = 3
    scroll_dwell_min_sec: float = 1.2
    scroll_dwell_max_sec: float = 2.5
    use_ocr: bool = False


@dataclass
class SafetyConfig:
    daily_action_limit: int = 25
    min_auto_score: int = 7
    tap_jitter_px: int = 18
    between_profile_min_sec: float = 8.0
    between_profile_max_sec: float = 20.0
    break_every_n_actions: int = 10
    break_duration_sec: int = 120


@dataclass
class Config:
    app: str = "hinge"
    ollama: OllamaConfig = field(default_factory=OllamaConfig)
    scraping: ScrapingConfig = field(default_factory=ScrapingConfig)
    safety: SafetyConfig = field(default_factory=SafetyConfig)
    preferences: str = ""
    opener_vibe: str = ""


def load_config(config_path: Path, selectors_path: Path) -> tuple[Config, dict[str, Any]]:
    """Load and validate config.yaml and selectors.yaml."""
    with config_path.open("r", encoding="utf-8") as f:
        raw_config = yaml.safe_load(f) or {}

    with selectors_path.open("r", encoding="utf-8") as f:
        selectors = yaml.safe_load(f) or {}

    # Validate app
    app = raw_config.get("app", "hinge")
    if app not in ("hinge", "bumble", "tinder"):
        raise ValueError(f"Invalid app: {app}. Must be 'hinge', 'bumble', or 'tinder'")

    # Validate selectors exist for app
    if app not in selectors:
        raise ValueError(f"No selectors found for app: {app}")

    # Build config object
    ollama_cfg = raw_config.get("ollama", {})
    scraping_cfg = raw_config.get("scraping", {})
    safety_cfg = raw_config.get("safety", {})

    config = Config(
        app=app,
        ollama=OllamaConfig(**ollama_cfg),
        scraping=ScrapingConfig(**scraping_cfg),
        safety=SafetyConfig(**safety_cfg),
        preferences=raw_config.get("preferences", "").strip(),
        opener_vibe=raw_config.get("opener_vibe", "").strip(),
    )

    # Validate selectors for the app
    get_app_selectors(selectors, app)

    return config, selectors


def get_app_selectors(selectors: dict[str, Any], app: str) -> dict[str, Any]:
    """Get selectors for the current app with validation."""
    app_selectors = selectors.get(app, {})
    required_keys = ["like_button", "pass_button", "comment_input", "send_button", "ignore_texts"]
    # prompt_heart_button is optional (Hinge-specific)
    optional_keys = ["prompt_heart_button"]
    for key in required_keys:
        if key not in app_selectors:
            raise ValueError(f"Missing required selector key '{key}' for app '{app}'")
    return app_selectors