"""Example Plugins for Dating Copilot."""
from __future__ import annotations

from typing import Any
import re

from .base import (
    BasePlugin, PluginType, PluginContext, PluginResult,
    OpenerGeneratorPlugin, ProfileFilterPlugin, DecisionModifierPlugin,
    registry
)


# ============================================================
# Opener Generator Plugins
# ============================================================

class TravelEnthusiastOpener(OpenerGeneratorPlugin):
    """Generates travel-themed openers for profiles mentioning travel."""
    
    def __init__(self, config: dict = None):
        super().__init__("travel_enthusiast", config)
        self.travel_keywords = config.get("keywords", [
            "travel", "trip", "vacation", "flight", "passport", "country",
            "city", "explore", "adventure", "backpack", "hostel", "wanderlust"
        ])
        self.templates = config.get("templates", [
            "Your travel photos are amazing! What's the best place you've visited?",
            "I see you love to travel! What's next on your bucket list?",
            "Travel buddy needed! Where are you headed next?",
            "That {location} photo looks incredible. Was it as amazing as it looks?",
            "I'm jealous of your travels! Favorite country so far?",
        ])
    
    async def generate_openers(self, context: PluginContext, base_openers: list[str]) -> list[str]:
        # Check if profile mentions travel
        all_text = " ".join(context.profile_texts).lower()
        has_travel = any(keyword in all_text for keyword in self.travel_keywords)
        
        if not has_travel:
            return []
        
        # Extract location if mentioned
        location = ""
        location_patterns = [
            r"(?:in|at|visited|went to) ([A-Z][a-z]+(?: [A-Z][a-z]+)?)",
            r"([A-Z][a-z]+(?: [A-Z][a-z]+)?)(?: trip| vacation| travel)",
        ]
        import re
        for pattern in location_patterns:
            match = re.search(pattern, " ".join(context.profile_texts))
            if match:
                location = match.group(1)
                break
        
        custom_openers = []
        for template in self.templates[:3]:  # Max 3 custom openers
            opener = template.format(location=location or "there")
            if opener not in context.openers:
                custom_openers.append(opener)
        
        return custom_openers[:2]  # Return max 2


class FoodieOpener(OpenerGeneratorPlugin):
    """Generates food-themed openers for profiles mentioning food/restaurants."""
    
    def __init__(self, config: dict = None):
        super().__init__("foodie", config)
        self.food_keywords = config.get("keywords", [
            "food", "restaurant", "cook", "bake", "recipe", "chef", "eat",
            "dinner", "lunch", "brunch", "coffee", "wine", "pizza", "pasta",
            "sushi", "taco", "burger", "dessert", "sweet"
        ])
        self.templates = config.get("templates", [
            "Your food photos look delicious! What's your favorite restaurant in town?",
            "I see you're a foodie! What's the best meal you've had recently?",
            "Foodie alert! What's your go-to comfort food?",
            "That {dish} looks amazing. Recipe or restaurant?",
            "Coffee or wine? Either way, I'd love to hear your favorite spot.",
        ])
    
    async def generate_openers(self, context: PluginContext, base_openers: list[str]) -> list[str]:
        all_text = " ".join(context.profile_texts).lower()
        has_food = any(keyword in all_text for keyword in self.food_keywords)
        
        if not has_food:
            return []
        
        # Extract food item if mentioned
        dish = ""
        import re
        food_patterns = [
            r"(?:ate|had|tried|made|cooked|baked) (?:some |a |the )?([a-z]+(?: [a-z]+)?)",
            r"(?:favorite|best) (?:food|dish|meal) (?:is |was )?([a-z]+(?: [a-z]+)?)",
        ]
        for pattern in food_patterns:
            match = re.search(pattern, " ".join(context.profile_texts).lower())
            if match:
                dish = match.group(1)
                break
        
        custom_openers = []
        for template in self.templates[:2]:
            opener = template.format(dish=dish or "that")
            if opener not in context.openers:
                custom_openers.append(opener)
        
        return custom_openers[:2]


# ============================================================
# Profile Filter Plugins
# ============================================================

class NoBioFilter(ProfileFilterPlugin):
    """Filters out profiles with no bio or very short bios."""
    
    def __init__(self, config: dict = None):
        super().__init__("no_bio_filter", config)
        self.min_bio_length = config.get("min_bio_length", 50)
        self.min_prompt_count = config.get("min_prompt_count", 2)
    
    async def should_process(self, context: PluginContext) -> tuple[bool, str]:
        # Count meaningful text (longer than 20 chars, not UI chrome)
        meaningful_texts = [t for t in context.profile_texts if len(t) > 20]
        total_length = sum(len(t) for t in meaningful_texts)
        
        if total_length < self.min_bio_length:
            return False, f"Bio too short ({total_length} chars < {self.min_bio_length})"
        
        # Count prompts (lines containing prompt indicators)
        prompt_indicators = ["prompt", "answer", "two truths", "simple pleasure", "my simple"]
        prompt_count = sum(1 for t in context.profile_texts 
                          if any(ind in t.lower() for ind in prompt_indicators))
        
        if prompt_count < self.min_prompt_count:
            return False, f"Too few prompts ({prompt_count} < {self.min_prompt_count})"
        
        return True, ""


class PromoAccountFilter(ProfileFilterPlugin):
    """Filters out promotional/Instagram-only accounts."""
    
    def __init__(self, config: dict = None):
        super().__init__("promo_filter", config)
        self.promo_keywords = config.get("keywords", [
            "instagram", "ig:", "@", "follow me", "dm me", "link in bio",
            "onlyfans", "fansly", "patreon", "subscribe", "premium content",
            "business inquiries", "collab", "partnership", "sponsor"
        ])
    
    async def should_process(self, context: PluginContext) -> tuple[bool, str]:
        all_text = " ".join(context.profile_texts).lower()
        
        for keyword in self.promo_keywords:
            if keyword in all_text:
                return False, f"Promotional content detected: '{keyword}'"
        
        return True, ""


class DuplicatePhotoFilter(ProfileFilterPlugin):
    """Filters out profiles that appear to have duplicate/stock photos."""
    
    def __init__(self, config: dict = None):
        super().__init__("duplicate_photo_filter", config)
        # In practice, this would use image hashing/comparison
    
    async def should_process(self, context: PluginContext) -> tuple[bool, str]:
        # Placeholder - would implement image comparison logic
        # For now, always allow
        return True, ""


# ============================================================
# Decision Modifier Plugins
# ============================================================

class StrictVibeFilter(DecisionModifierPlugin):
    """Modifies decisions based on strict vibe matching."""
    
    def __init__(self, config: dict = None):
        super().__init__("strict_vibe", config)
        self.required_keywords = config.get("required_keywords", [])
        self.banned_keywords = config.get("banned_keywords", [])
        self.score_penalty = config.get("score_penalty", 2)
        self.score_bonus = config.get("score_bonus", 1)
    
    async def modify_decision(self, context: PluginContext) -> tuple[str, int, str]:
        all_text = " ".join(context.profile_texts).lower()
        
        # Check for banned keywords
        for keyword in self.banned_keywords:
            if keyword.lower() in " ".join(context.profile_texts).lower():
                new_score = max(1, context.fit_score - self.score_penalty)
                return "pass", new_score, f"Banned keyword detected: {keyword}"
        
        # Check for required keywords
        has_required = False
        for keyword in self.required_keywords:
            if keyword.lower() in " ".join(context.profile_texts).lower():
                has_required = True
                break
        
        if self.required_keywords and not has_required:
            new_score = max(1, context.fit_score - self.score_penalty)
            return "pass", new_score, "Missing required keywords"
        
        # Bonus for matching required keywords
        if has_required:
            new_score = min(10, context.fit_score + self.score_bonus)
            return context.ai_decision, new_score, "Bonus for matching required keywords"
        
        return context.ai_decision, context.fit_score, ""


class AgeRangeFilter(DecisionModifierPlugin):
    """Modifies decisions based on age preferences (if age is detectable)."""
    
    def __init__(self, config: dict = None):
        super().__init__("age_range", config)
        self.min_age = config.get("min_age", 18)
        self.max_age = config.get("max_age", 99)
    
    async def modify_decision(self, context: PluginContext) -> tuple[str, int, str]:
        # In practice, this would extract age from profile
        # For now, always allow
        return context.ai_decision, context.fit_score, ""


# ============================================================
# Register all example plugins
# ============================================================

def register_example_plugins(config: dict = None):
    """Register all example plugins."""
    plugin_configs = config or {}
    
    # Opener generators
    registry.register(TravelEnthusiastOpener("travel_enthusiast", plugin_configs.get("travel_enthusiast")))
    registry.register(FoodieOpener("foodie", plugin_configs.get("foodie")))
    
    # Profile filters
    registry.register(NoBioFilter("no_bio_filter", plugin_configs.get("no_bio_filter")))
    registry.register(PromoAccountFilter("promo_filter", plugin_configs.get("promo_filter")))
    registry.register(DuplicatePhotoFilter("duplicate_photo_filter", plugin_configs.get("duplicate_photo_filter")))
    
    # Decision modifiers
    registry.register(StrictVibeFilter("strict_vibe", plugin_configs.get("strict_vibe")))
    registry.register(AgeRangeFilter("age_range", plugin_configs.get("age_range")))


# Auto-register on import
# register_example_plugins()  # Call explicitly when needed