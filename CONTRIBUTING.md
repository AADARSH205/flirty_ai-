# Contributing to Dating Copilot

Thank you for your interest in contributing! This document provides guidelines for contributing to the project.

## Table of Contents

- [Code of Conduct](#code-of-conduct)
- [Getting Started](#getting-started)
- [Development Setup](#development-setup)
- [Code Style](#code-style)
- [Testing](#testing)
- [Pull Request Process](#pull-request-process)
- [Commit Message Convention](#commit-message-convention)
- [Architecture Guidelines](#architecture-guidelines)

## Code of Conduct

By participating in this project, you agree to abide by our Code of Conduct:
- Be respectful and inclusive
- Welcome newcomers and help them learn
- Focus on constructive feedback
- Respect user privacy and platform ToS

## Getting Started

### Prerequisites

- macOS 13+ (Ventura/Sonoma/Sequoia)
- Python 3.11+
- Homebrew
- Android device (Redmi Turbo 5 / HyperOS 3 tested)
- Ollama installed locally

### Quick Setup

```bash
# Clone the repository
git clone https://github.com/AADARSH205/flirty_ai-.git
cd flirty_ai-

# Create virtual environment
python3 -m venv .venv
source .venv/bin/activate

# Install in development mode with dev dependencies
pip install -e ".[dev]"

# Install pre-commit hooks
pre-commit install

# Pull the Ollama model
ollama pull qwen3-vl:4b-instruct

# Run tests
pytest
```

## Development Setup

### Project Structure

```
dating-copilot/
├── main.py                 # CLI entry point
├── config.yaml             # User configuration
├── selectors.yaml          # UI selectors for Hinge/Bumble
├── src/                    # Core modules
│   ├── config_loader.py
│   ├── device.py
│   ├── inspector.py
│   ├── scraper.py
│   ├── ai_engine.py
│   ├── actions.py
│   └── storage.py
├── tests/                  # Test suite
│   ├── unit/
│   ├── integration/
│   └── fixtures/
├── docs/                   # Documentation
└── scripts/                # Utility scripts
```

### Running the Application

```bash
# Copilot mode (default, human-in-the-loop)
python main.py

# Auto mode
python main.py --mode auto

# Dry run (no taps)
python main.py --dry-run

# UI Inspector
python main.py --inspect

# Setup check
python main.py --setup-check

# Statistics
python main.py --stats
```

## Code Style

### Python Style Guide

We use **Black** for formatting and **Ruff** for linting:

```bash
# Format code
black .

# Lint code
ruff check .

# Fix linting issues
ruff check --fix .
```

### Type Hints

- All new code must include type hints
- Use `from __future__ import annotations` for forward references
- Run `mypy src/` to check types

### Documentation

- All public functions/classes must have docstrings
- Use Google-style docstrings
- Update README.md for user-facing changes

## Testing

### Test Structure

```
tests/
├── unit/                   # Unit tests for individual modules
│   ├── test_config_loader.py
│   ├── test_device.py
│   ├── test_scraper.py
│   ├── test_ai_engine.py
│   ├── test_actions.py
│   └── test_storage.py
├── integration/            # End-to-end tests
│   └── test_workflow.py
└── fixtures/               # Test data
    ├── sample_hierarchy.xml
    └── sample_profiles.json
```

### Running Tests

```bash
# Run all tests
pytest

# Run with coverage
pytest --cov=src --cov-report=html

# Run specific test file
pytest tests/unit/test_ai_engine.py -v

# Run only unit tests
pytest -m unit

# Run only integration tests
pytest -m integration
```

### Test Guidelines

- **Unit tests**: Mock external dependencies (ADB, Ollama, filesystem)
- **Integration tests**: Use real devices or emulators (marked as `integration`)
- **Fixtures**: Reuse test data from `tests/fixtures/`
- **Coverage target**: >80% for core modules

### Writing Tests

```python
# Example unit test
import pytest
from src.ai_engine import AIEngine
from src.config_loader import Config

class TestAIEngine:
    @pytest.fixture
    def engine(self):
        config = Config()
        return AIEngine(config)

    def test_json_repair_trailing_comma(self, engine):
        broken = '{"decision": "like", "fit_score": 8,}'
        repaired = engine._repair_json(broken)
        import json
        data = json.loads(repaired)
        assert data["decision"] == "like"
```

## Pull Request Process

### Before Submitting

1. **Create an issue** for significant changes
2. **Run tests locally**: `pytest`
3. **Check formatting**: `black . && ruff check .`
4. **Check types**: `mypy src/`
5. **Update documentation** if needed

### PR Requirements

- [ ] All tests pass
- [ ] Code coverage maintained (>80%)
- [ ] Type hints added for new code
- [ ] Docstrings for public APIs
- [ ] CHANGELOG.md updated
- [ ] No breaking changes without discussion

### Review Process

1. Automated checks run (tests, linting, types)
2. Maintainer reviews code
3. Address feedback
4. Squash and merge

## Commit Message Convention

We follow [Conventional Commits](https://www.conventionalcommits.org/):

```
<type>(<scope>): <description>

[optional body]

[optional footer]
```

### Types

| Type | Description |
|------|-------------|
| `feat` | New feature |
| `fix` | Bug fix |
| `docs` | Documentation changes |
| `style` | Formatting, no code change |
| `refactor` | Code restructuring |
| `test` | Adding tests |
| `chore` | Maintenance tasks |

### Examples

```
feat(ai_engine): add support for multiple Ollama models
fix(device): handle HyperOS tap injection permission error
docs(readme): add wireless ADB setup instructions
test(storage): add unit tests for daily limit counting
refactor(scraper): preserve visual order of profile texts
```

## Architecture Guidelines

### Module Responsibilities

| Module | Responsibility |
|--------|---------------|
| `config_loader.py` | YAML parsing, validation, defaults |
| `device.py` | uiautomator2 wrapper, gestures, IME, setup check |
| `inspector.py` | UI dump, debug overlay generation |
| `scraper.py` | Multi-scroll extraction, image compression |
| `ai_engine.py` | Ollama VLM communication, JSON repair |
| `actions.py` | Like/Pass/Opener execution, safety caps |
| `storage.py` | SQLite persistence, deduplication, stats |

### Design Principles

1. **Single Responsibility**: Each module has one clear purpose
2. **Dependency Injection**: Pass dependencies, don't import globally
3. **Error Handling**: Return structured results, don't throw for expected failures
4. **Safety First**: Default to human-in-the-loop, require explicit opt-in for auto
5. **No Hardcoded Coordinates**: All taps/scrolls from XML bounds or window ratios

### Adding New Features

1. **Identify the module** or create a new one
2. **Write tests first** (TDD approach)
3. **Implement with type hints**
4. **Update config/selectors** if needed
5. **Add documentation**

### Configuration Changes

- Add new config options to `config.yaml` with defaults
- Update `Config` dataclass in `config_loader.py`
- Document in README.md

### Selector Updates

- Add to `selectors.yaml` with priority ordering
- Prefer `resource_id` > `content_desc_contains` > `text_contains`
- Comment out risky `text_contains` fallbacks

## Release Process

1. Update version in `pyproject.toml`
2. Update `CHANGELOG.md`
3. Create git tag: `git tag v1.0.0`
4. Push tag: `git push origin v1.0.0`
5. GitHub Actions builds and publishes

## Getting Help

- Check existing issues first
- Join discussions in GitHub Discussions
- Read the troubleshooting guide in `docs/troubleshooting.md`

## License

By contributing, you agree that your contributions will be licensed under the MIT License.