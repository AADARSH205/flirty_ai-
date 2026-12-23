"""Ollama VLM AI Engine with JSON repair and opener regeneration."""
from __future__ import annotations

import json
import re
import requests
from dataclasses import dataclass
from typing import Any, Optional

from .config_loader import Config
from .scraper import ScrapedProfile


@dataclass
class AIResult:
    decision: str  # "like" or "pass"
    fit_score: int  # 1-10
    reason: str
    hook_used: str
    openers: list[str]
    raw_response: str


class AIEngine:
    """Handles Ollama VLM communication with JSON repair."""

    def __init__(self, config: Config):
        self.config = config
        self.ollama_cfg = config.ollama
        self.session = requests.Session()

    def analyze_profile(self, profile: ScrapedProfile) -> AIResult:
        """Send profile to Ollama and parse JSON response."""
        prompt = self._build_prompt(profile)
        images = profile.images_b64[:self.ollama_cfg.max_images]

        payload = {
            "model": self.ollama_cfg.model,
            "messages": [
                {
                    "role": "user",
                    "content": prompt,
                    "images": images,
                }
            ],
            "stream": False,
            "format": "json",
            "options": {
                "temperature": 0.7,
                "top_p": 0.9,
            }
        }

        # Try once, then retry once on failure
        for attempt in range(2):
            try:
                resp = self.session.post(
                    self.ollama_cfg.url,
                    json=payload,
                    timeout=self.ollama_cfg.timeout_sec
                )
                resp.raise_for_status()
                data = resp.json()
                content = data.get("message", {}).get("content", "")
                return self._parse_response(content, profile)
            except requests.Timeout:
                if attempt == 0:
                    continue
                raise TimeoutError(f"Ollama request timed out after {self.ollama_cfg.timeout_sec}s")
            except Exception as e:
                if attempt == 0:
                    continue
                raise RuntimeError(f"Ollama request failed: {e}")

        raise RuntimeError("Failed to get valid response from Ollama after retries")

    def regenerate_openers(self, profile: ScrapedProfile, previous: AIResult, tweak: str = "") -> AIResult:
        """Regenerate openers without re-scraping."""
        prompt = self._build_regenerate_prompt(profile, previous, tweak)
        images = profile.images_b64[:self.ollama_cfg.max_images]

        payload = {
            "model": self.ollama_cfg.model,
            "messages": [
                {
                    "role": "user",
                    "content": prompt,
                    "images": images,
                }
            ],
            "stream": False,
            "format": "json",
            "options": {
                "temperature": 0.8,
                "top_p": 0.9,
            }
        }

        try:
            resp = self.session.post(
                self.ollama_cfg.url,
                json=payload,
                timeout=self.ollama_cfg.timeout_sec
            )
            resp.raise_for_status()
            data = resp.json()
            content = data.get("message", {}).get("content", "")
            result = self._parse_response(content, profile)
            # Keep original decision/score, only update openers
            result.decision = previous.decision
            result.fit_score = previous.fit_score
            result.reason = previous.reason
            result.hook_used = previous.hook_used
            return result
        except Exception as e:
            raise RuntimeError(f"Opener regeneration failed: {e}")

    def _build_prompt(self, profile: ScrapedProfile) -> str:
        """Build the VLM prompt with profile text, preferences, and few-shot examples."""
        profile_text = "\n".join(profile.texts) if profile.texts else "(no text extracted)"
        min_auto_score = self.config.safety.min_auto_score

        # Few-shot examples for better VLM output quality
        few_shot_examples = self._get_few_shot_examples()

        prompt = f"""You are a dating app assistant analyzing a profile for Hinge/Bumble.

USER PREFERENCES:
{self.config.preferences or "(none)"}

OPENER VIBE RULES:
{self.config.opener_vibe or "(none)"}

{few_shot_examples}

PROFILE CONTENT:
{profile_text}

Analyze this profile and respond with STRICT JSON only (no markdown, no extra text):

{{
  "decision": "like" or "pass",
  "fit_score": integer 1-10,
  "reason": "One concise sentence explaining why.",
  "hook_used": "Exact prompt or photo detail referenced",
  "openers": [
    "Option 1 (playful/light, under 18 words, references concrete detail)",
    "Option 2 (curious/observational, under 18 words, references concrete detail)",
    "Option 3 (short & punchy, under 18 words, references concrete detail")
  ]
}}

Rules:
- decision: "like" if fit_score >= {min_auto_score}, else "pass"
- fit_score: 1-10 based on preferences match
- hook_used: Must be a SPECIFIC detail from profile (not generic)
- openers: Exactly 3, each under 18 words, NO "hey", NO generic pickup lines, NO physical-only compliments, NO forced emojis"""
        return prompt

    def _get_few_shot_examples(self) -> str:
        """Return few-shot examples for better VLM output quality."""
        return """EXAMPLES:

Example 1 - Travel Profile:
PROFILE: "Prompt: Two truths and a lie\nAnswer: I've visited 30 countries\nPrompt: My simple pleasures\nAnswer: Coffee at sunrise"
ANALYSIS:
{{
  "decision": "like",
  "fit_score": 8,
  "reason": "Travel enthusiast with concrete detail about 30 countries",
  "hook_used": "visited 30 countries",
  "openers": [
    "30 countries is impressive! Which one surprised you most?",
    "Coffee at sunrise sounds perfect. Where was the best sunrise?",
    "Travel buddy needed for country #31?"
  ]
}}

Example 2 - Foodie Profile:
PROFILE: "Prompt: My simple pleasures\nAnswer: Making fresh pasta on Sundays\nPrompt: Ideal Sunday\nAnswer: Farmers market then cooking"
ANALYSIS:
{{
  "decision": "like",
  "fit_score": 7,
  "reason": "Foodie with specific cooking hobby",
  "hook_used": "making fresh pasta on Sundays",
  "openers": [
    "Fresh pasta on Sundays? I'm impressed. What's your signature shape?",
    "Farmers market + cooking = perfect Sunday. What's in season?",
    "Pasta pro! What's your go-to sauce?"
  ]
}}

Example 3 - Low Effort Profile:
PROFILE: "Prompt: Two truths and a lie\nAnswer: I like dogs\nPrompt: My simple pleasures\nAnswer: Netflix"
ANALYSIS:
{{
  "decision": "pass",
  "fit_score": 3,
  "reason": "Generic answers with no concrete details",
  "hook_used": "generic answers",
  "openers": [
    "Great profile! What's your favorite part about it?",
    "Nice! What's your ideal weekend look like?",
    "Cool! What are you passionate about?"
  ]
}}"""

    def _build_regenerate_prompt(self, profile: ScrapedProfile, previous: AIResult, tweak: str) -> str:
        """Build prompt for opener regeneration."""
        profile_text = "\n".join(profile.texts) if profile.texts else "(no text extracted)"
        prev_openers = "\n".join(f"- {o}" for o in previous.openers)

        tweak_part = f"\nUSER TWEAK: {tweak}" if tweak else ""

        return f"""Regenerate 3 new openers for this profile. Keep the same decision and fit score.

PROFILE CONTENT:
{profile_text}

PREVIOUS OPENERS:
{prev_openers}

ORIGINAL HOOK: {previous.hook_used}{tweak_part}

OPENER VIBE RULES:
{self.config.opener_vibe or "(none)"}

Respond with STRICT JSON only:

{{
  "decision": "{previous.decision}",
  "fit_score": {previous.fit_score},
  "reason": "{previous.reason}",
  "hook_used": "{previous.hook_used}",
  "openers": [
    "New option 1 (playful/light, under 18 words, references concrete detail)",
    "New option 2 (curious/observational, under 18 words, references concrete detail)",
    "New option 3 (short & punchy, under 18 words, references concrete detail)"
  ]
}}"""

    def _parse_response(self, content: str, profile: ScrapedProfile) -> AIResult:
        """Parse and repair JSON response from VLM."""
        # Extract JSON from response (strip markdown fences, find {{...}})
        json_str = self._extract_json(content)
        if not json_str:
            raise ValueError(f"No JSON found in response: {content[:200]}")

        # Repair common JSON issues
        json_str = self._repair_json(json_str)

        try:
            data = json.loads(json_str)
        except json.JSONDecodeError as e:
            raise ValueError(f"JSON parse failed after repair: {e}\nContent: {json_str[:500]}")

        # Validate required fields
        required = ["decision", "fit_score", "reason", "hook_used", "openers"]
        for field in required:
            if field not in data:
                raise ValueError(f"Missing required field: {field}")

        # Normalize decision
        decision = data["decision"].lower().strip()
        if decision not in ("like", "pass"):
            decision = "like" if data.get("fit_score", 5) >= self.config.safety.min_auto_score else "pass"

        # Clamp fit_score
        fit_score = max(1, min(10, int(data.get("fit_score", 5))))

        # Ensure 3 openers
        openers = data.get("openers", [])
        if not isinstance(openers, list):
            openers = []
        openers = [str(o).strip() for o in openers[:3]]
        while len(openers) < 3:
            openers.append("Great profile! What's your favorite part about it?")

        return AIResult(
            decision=decision,
            fit_score=fit_score,
            reason=str(data.get("reason", "")).strip(),
            hook_used=str(data.get("hook_used", "")).strip(),
            openers=openers,
            raw_response=content,
        )

    def _extract_json(self, content: str) -> Optional[str]:
        """Extract JSON object from content, handling markdown fences."""
        # Remove markdown code fences
        content = re.sub(r"```(?:json)?\s*", "", content)
        content = re.sub(r"\s*```", "", content)

        # Find first { and last }
        start = content.find("{")
        end = content.rfind("}")
        if start != -1 and end != -1 and end > start:
            return content[start:end+1]
        return None

    def _repair_json(self, json_str: str) -> str:
        """Repair common JSON formatting issues."""
        # Fix trailing commas before } or ]
        json_str = re.sub(r",\s*([}\]])", r"\1", json_str)
        # Fix unescaped control characters inside string values
        # This regex finds unescaped newlines, tabs, carriage returns inside quoted strings
        def fix_control_chars(match):
            # Replace actual control chars with escaped versions inside the string
            s = match.group(0)
            s = s.replace('\n', '\\n').replace('\r', '\\r').replace('\t', '\\t')
            return s
        
        # Match quoted strings and fix control chars inside them
        json_str = re.sub(r'"(?:[^"\\]|\\.)*"', fix_control_chars, json_str)
        return json_str