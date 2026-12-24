"""A/B Testing Framework for opener performance comparison."""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional, Callable
import json

from .storage import Storage


@dataclass
class ABTestVariant:
    """A test variant configuration."""
    name: str
    description: str = ""
    weight: float = 0.5  # Selection probability (0-1)
    config: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ABTestResult:
    """Result of an A/B test."""
    variant_name: str
    profile_hash: str
    opener_used: str
    user_action: str
    latency_ms: int
    hook_used: str
    timestamp: str
    fit_score: int
    ai_decision: str


class ABTestingFramework:
    """Manages A/B testing for opener strategies."""

    def __init__(self, storage: Storage):
        self.storage = storage
        self.active_tests: Dict[str, List[ABTestVariant]] = {}
        self.results: Dict[str, List[ABTestResult]] = {}

    def register_test(
        self,
        test_name: str,
        variants: List[ABTestVariant],
        description: str = ""
    ) -> None:
        """Register a new A/B test with variants."""
        total_weight = sum(v.weight for v in variants)
        if total_weight == 0:
            raise ValueError("Total weight must be > 0")
        
        normalized = []
        for v in variants:
            normalized.append(ABTestVariant(
                name=v.name,
                description=v.description,
                weight=v.weight / total_weight,
                config=v.config
            ))
        
        self.active_tests[test_name] = normalized
        self.results[test_name] = []

    def select_variant(self, test_name: str) -> Optional[ABTestVariant]:
        """Select a variant based on weights (random but balanced)."""
        if test_name not in self.active_tests:
            return None
        
        variants = self.active_tests[test_name]
        rand = random.random()
        cumulative = 0.0
        
        for v in variants:
            cumulative += v.weight
            if rand <= cumulative:
                return v
        
        return variants[-1]  # Fallback

    def record_result(self, test_name: str, result: ABTestResult) -> None:
        """Record a test result."""
        if test_name not in self.results:
            self.results[test_name] = []
        self.results[test_name].append(result)
        self._sync_to_db()
    
    def _sync_to_db(self) -> None:
        """Ensure database schema exists and persist results."""
        with self.storage._conn() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS ab_test_results (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    test_name TEXT NOT NULL,
                    variant_name TEXT NOT NULL,
                    profile_hash TEXT NOT NULL,
                    opener_used TEXT,
                    user_action TEXT,
                    latency_ms INTEGER,
                    hook_used TEXT,
                    timestamp TEXT NOT NULL,
                    fit_score INTEGER,
                    ai_decision TEXT,
                    success INTEGER DEFAULT 0,
                    UNIQUE(test_name, profile_hash, timestamp)
                )
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_ab_test_name ON ab_test_results(test_name)
            """)
            # Insert any new results
            for test_name, results in list(self.results.items()):
                for r in results:
                    success_val = 1 if r.user_action in ('like', 'match', 'reply') else 0
                    conn.execute("""
                        INSERT OR IGNORE INTO ab_test_results
                        (test_name, variant_name, profile_hash, opener_used, user_action,
                         latency_ms, hook_used, timestamp, fit_score, ai_decision, success)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """, (test_name, r.variant_name, r.profile_hash, r.opener_used,
                          r.user_action, r.latency_ms, r.hook_used, r.timestamp,
                          r.fit_score, r.ai_decision, success_val))
            conn.commit()

    def get_stats(self, test_name: str) -> Dict[str, Any]:
        """Get statistics for a test."""
        if test_name not in self.active_tests:
            return {"error": f"Test '{test_name}' not found"}

        variants = self.active_tests[test_name]
        # Get in-memory results (database is synced on record_result)
        results = self.results.get(test_name, [])

        stats = {
            "test_name": test_name,
            "variants": [],
            "winner": None,
            "significance": 0.0
        }

        variant_stats = {}
        for v in variants:
            variant_stats[v.name] = {
                "weight": v.weight,
                "total": 0,
                "likes": 0,
                "matches": 0,
                "replies": 0,
                "dates": 0,
                "avg_score": 0.0,
                "avg_latency": 0.0,
                "success_rate": 0.0
            }

        result_stats = 0  # Track success count for final rate calculation
        total_latency = 0
        for r in results:
            if r.variant_name in variant_stats:
                vs = variant_stats[r.variant_name]
                result_stats += 1
                vs["total"] += 1
                if r.user_action == "like":
                    vs["likes"] += 1
                if r.user_action == "match":
                    vs["matches"] += 1
                if r.user_action == "reply":
                    vs["replies"] += 1
                if r.user_action == "date":
                    vs["dates"] += 1
                # Success = like + (reply or match)
                if r.user_action in ("like", "match", "reply"):
                    vs["success_rate"] += 1
                total_latency += r.latency_ms

        total_actions = len(results)
        for v in variants:
            vs = variant_stats[v.name]
            if vs["total"] > 0:
                vs["success_rate"] = (vs["success_rate"] / vs["total"]) * 100 if vs["total"] > 0 else 0
                vs["avg_latency"] = (total_latency / total_actions) if total_actions > 0 else 0

        stats["variants"] = list(variant_stats.values())
        stats["total_actions"] = total_actions

        # Determine winner (highest success rate with enough samples)
        if total_actions >= 10:  # Minimum for statistical relevance
            best_variant = max(variant_stats.items(), key=lambda x: x[1].get("success_rate", 0))
            stats["winner"] = best_variant[0]
            stats["significance"] = self._calculate_significance(variant_stats)

        return stats

    def _calculate_significance(self, variant_stats: Dict) -> float:
        """Calculate statistical significance using z-test approximation."""
        if len(variant_stats) < 2:
            return 0.0

        variants = list(variant_stats.values())
        p1 = variants[0].get("success_rate", 0) / 100
        p2 = variants[1].get("success_rate", 0) / 100
        n1 = variants[0].get("total", 1)
        n2 = variants[1].get("total", 1)

        # Pooled proportion
        p_pool = (p1 * n1 + p2 * n2) / (n1 + n2) if (n1 + n2) > 0 else 0

        if p_pool == 0 or p_pool == 1:
            return 0.0

        # Z-score
        se = (p_pool * (1 - p_pool) * (1/n1 + 1/n2)) ** 0.5
        z = abs(p1 - p2) / se if se > 0 else 0

        # Convert to p-value approximation (simplified)
        import math
        if z > 2.58:
            return 0.99  # Highly significant
        elif z > 1.96:
            return 0.95  # Significant
        elif z > 1.64:
            return 0.90  # Marginally significant
        else:
            return 0.0  # Not significant

    def export_results(self, test_name: str, filepath: str) -> None:
        """Export test results to JSON file."""
        stats = self.get_stats(test_name)
        with open(filepath, 'w') as f:
            json.dump(stats, f, indent=2)

    def clear_results(self, test_name: str) -> None:
        """Clear results for a test (keep variants)."""
        if test_name in self.results:
            self.results[test_name] = []


# Predefined opener strategy tests
def create_opener_style_test(storage: Storage) -> ABTestingFramework:
    """Create A/B test for different opener styles."""
    ab = ABTestingFramework(storage)
    
    ab.register_test(
        "opener_styles",
        [
            ABTestVariant(
                name="curious_observational",
                description="Ask about something specific in her photos/prompts",
                weight=0.33,
                config={"style": "observational", "max_words": 15}
            ),
            ABTestVariant(
                name="playful_light",
                description="Light-hearted, playful approach",
                weight=0.33,
                config={"style": "playful", "max_words": 15}
            ),
            ABTestVariant(
                name="short_punchy",
                description="Short and to the point",
                weight=0.34,
                config={"style": "concise", "max_words": 12}
            ),
        ]
    )
    
    return ab


def create_hook_focus_test(storage: Storage) -> ABTestingFramework:
    """Create A/B test for hook-focused openers."""
    ab = ABTestingFramework(storage)
    
    ab.register_test(
        "hook_focus",
        [
            ABTestVariant(
                name="prompt_based",
                description="Reference a specific prompt answer",
                weight=0.5,
                config={"focus": "prompt"}
            ),
            ABTestVariant(
                name="photo_based",
                description="Reference something from her photos",
                weight=0.5,
                config={"focus": "photo"}
            ),
        ]
    )
    
    return ab


class OPENER_STRATEGIES:
    """Predefined opener strategies for A/B testing."""
    
    @staticmethod
    def get_strategy_name(config: Dict[str, Any]) -> str:
        """Get strategy name from config."""
        style = config.get("style", "default")
        focus = config.get("focus", "general")
        max_words = config.get("max_words", 15)
        return f"{focus}_{style}_{max_words}words"
    
    @staticmethod
    def generate_opener(text_data: List[str], config: Dict[str, Any]) -> str:
        """Generate opener based on strategy configuration."""
        style = config.get("style", "default")
        focus = config.get("focus", "general")
        max_words = config.get("max_words", 15)
        
        hooks = [t for t in text_data if t and len(t) < 100]
        
        if not hooks:
            return "Hey, curious about your vibe!"[:max_words]
        
        # Strategy-based selection
        if focus == "prompt":
            # Look for answer-like content
            prompt_hints = ["love", "hate", "favorite", "best", "worst", "proud", "dream"]
            for h in hooks:
                if any(wh in h.lower() for wh in prompt_hints):
                    return f"Your {h[:30]} caught my attention!"[:max_words]
        
        if focus == "photo":
            # Look for activity hints
            activity_hints = ["travel", "hike", "cooking", "art", "music", "dog", "cat"]
            for h in hooks:
                if any(ah in h.lower() for ah in activity_hints):
                    for ah in activity_hints:
                        if ah in h.lower():
                            return f"See you {ah}? I'd love to hear more!"[:max_words]
        
        # Default observational style
        if style == "observational":
            return f"Interesting takes on {hooks[0][:25]}!"[:max_words]
        
        if style == "playful":
            return f"Are you secretly a {hooks[0][:15]} enthusiast? 😄"[:max_words]
        
        if style == "concise":
            return f"{hooks[0][:12]} - tell me more?"[:max_words]
        
        # Fallback
        return f"What's the story behind {hooks[0][:20]}?"[:max_words]