# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.0.0] - 2026-12-23

### Added
- Initial release of Dating Copilot
- Local AI dating assistant for Hinge & Bumble
- 100% free, local inference via Ollama (qwen3-vl:4b-instruct)
- Safety-first Copilot mode (human-in-the-loop approval)
- Auto mode with configurable thresholds
- Dry-run mode for testing
- HyperOS 3 / Redmi Turbo 5 support with tap injection detection
- FastInputIME with clipboard fallback + auto IME restoration
- Dynamic UI selectors (no hardcoded coordinates)
- Multi-scroll profile scraping with JPEG compression
- JSON repair for VLM responses + opener regeneration
- SQLite logging with deduplication + rich stats
- CLI with --inspect, --setup-check, --wireless, --dry-run, --stats
- 12 unit tests covering critical paths

### Fixed
- uiautomator2 v3.0.4 compatibility (removed deprecated agent_alive/service calls)
- find_element() priority ordering (iterates selector_cfg outside DFS)
- CLI startup order (--stats works offline, --setup-check prints full diagnostics)
- dry-run duplicate blocking (has_seen_profile only counts like/pass actions)
- auto mode infinite loop (dry-run auto exits after one iteration)
- Hinge package ID corrected to co.hinge.app
- Bumble flow: no comment input on Like, copies opener to clipboard
- Scraper preserves top-to-bottom visual order
- AI prompt uses config.safety.min_auto_score instead of hardcoded 6
- JSON repair for control characters in strings

## [Unreleased]

### Planned
- Web Dashboard (FastAPI + React/Vue)
- Plugin system for extensible automation
- Batch operations for multiple profiles
- Multi-app support (Tinder, Coffee Meets Bagel)
- Profile optimization suggestions
- Docker support
- CI/CD pipeline with GitHub Actions
- Documentation site

---

## Release Types

- **Major**: Breaking changes, new architecture
- **Minor**: New features, backwards compatible
- **Patch**: Bug fixes, backwards compatible

## Version Format

`MAJOR.MINOR.PATCH` (e.g., 1.0.0, 1.1.0, 1.0.1)