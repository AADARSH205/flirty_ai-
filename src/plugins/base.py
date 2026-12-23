"""Base Plugin Classes for Dating Copilot."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Optional
import asyncio


class PluginType(Enum):
    """Types of plugins."""
    OPENER_GENERATOR = "opener_generator"
    PROFILE_FILTER = "profile_filter"
    ACTION_HOOK = "action_hook"
    DECISION_MODIFIER = "decision_modifier"
    CUSTOM = "custom"


@dataclass
class PluginContext:
    """Context passed to plugins during execution."""
    profile_texts: list[str]
    profile_images: list[str]
    hook_used: str
    fit_score: int
    ai_decision: str
    openers: list[str]
    app: str
    metadata: dict = field(default_factory=dict)


@dataclass
class PluginResult:
    """Result from plugin execution."""
    success: bool
    modified: bool = False
    data: dict = field(default_factory=dict)
    message: str = ""


class BasePlugin(ABC):
    """Base class for all plugins."""
    
    def __init__(self, name: str, plugin_type: PluginType, config: dict = None):
        self.name = name
        self.type = plugin_type
        self.config = config or {}
        self.enabled = self.config.get("enabled", True)
        self.priority = self.config.get("priority", 0)
    
    @abstractmethod
    async def execute(self, context: PluginContext) -> PluginResult:
        """Execute the plugin logic."""
        pass
    
    def validate_config(self) -> bool:
        """Validate plugin configuration."""
        return True
    
    def get_info(self) -> dict:
        """Get plugin metadata."""
        return {
            "name": self.name,
            "type": self.type.value,
            "enabled": self.enabled,
            "priority": self.priority,
            "config": self.config,
        }


class OpenerGeneratorPlugin(BasePlugin):
    """Plugin for generating custom openers."""
    
    def __init__(self, name: str, config: dict = None):
        super().__init__(name, PluginType.OPENER_GENERATOR, config)
    
    @abstractmethod
    async def generate_openers(self, context: PluginContext, base_openers: list[str]) -> list[str]:
        """Generate custom openers based on context."""
        pass
    
    async def execute(self, context: PluginContext) -> PluginResult:
        if not self.enabled:
            return PluginResult(success=True, modified=False)
        
        try:
            # This would be called after AI generates base openers
            custom_openers = await self.generate_openers(context, context.openers)
            if custom_openers:
                return PluginResult(
                    success=True,
                    modified=True,
                    data={"openers": custom_openers},
                    message=f"Generated {len(custom_openers)} custom openers"
                )
        except Exception as e:
            return PluginResult(success=False, message=f"Error: {e}")
        
        return PluginResult(success=True, modified=False)


class ProfileFilterPlugin(BasePlugin):
    """Plugin for filtering profiles before AI analysis."""
    
    def __init__(self, name: str, config: dict = None):
        super().__init__(name, PluginType.PROFILE_FILTER, config)
    
    @abstractmethod
    async def should_process(self, context: PluginContext) -> tuple[bool, str]:
        """Return (should_process, reason)."""
        pass
    
    async def execute(self, context: PluginContext) -> PluginResult:
        if not self.enabled:
            return PluginResult(success=True, modified=False)
        
        try:
            should_process, reason = await self.should_process(context)
            if not should_process:
                return PluginResult(
                    success=True,
                    modified=True,
                    data={"skip": True, "reason": reason},
                    message=f"Filtered out: {reason}"
                )
        except Exception as e:
            return PluginResult(success=False, message=f"Error: {e}")
        
        return PluginResult(success=True, modified=False)


class DecisionModifierPlugin(BasePlugin):
    """Plugin for modifying AI decisions."""
    
    def __init__(self, name: str, config: dict = None):
        super().__init__(name, PluginType.DECISION_MODIFIER, config)
    
    @abstractmethod
    async def modify_decision(self, context: PluginContext) -> tuple[str, int, str]:
        """Return (decision, fit_score, reason)."""
        pass
    
    async def execute(self, context: PluginContext) -> PluginResult:
        if not self.enabled:
            return PluginResult(success=True, modified=False)
        
        try:
            decision, score, reason = await self.modify_decision(context)
            if decision != context.ai_decision or score != context.fit_score:
                return PluginResult(
                    success=True,
                    modified=True,
                    data={
                        "decision": decision,
                        "fit_score": score,
                        "reason": reason
                    },
                    message=f"Modified decision: {context.ai_decision}->{decision}, score: {context.fit_score}->{score}"
                )
        except Exception as e:
            return PluginResult(success=False, message=f"Error: {e}")
        
        return PluginResult(success=True, modified=False)


class ActionHookPlugin(BasePlugin):
    """Plugin for hooking into action execution."""
    
    def __init__(self, name: str, config: dict = None):
        super().__init__(name, PluginType.ACTION_HOOK, config)
        self.hooks = {
            "pre_like": [],
            "post_like": [],
            "pre_pass": [],
            "post_pass": [],
            "pre_send": [],
            "post_send": [],
            "error": [],
        }
    
    def register_hook(self, event: str, callback: Callable):
        """Register a callback for an event."""
        if event in self.hooks:
            self.hooks[event].append(callback)
    
    async def execute(self, context: PluginContext) -> PluginResult:
        # This plugin type is event-driven, not context-driven
        return PluginResult(success=True, modified=False)
    
    async def trigger(self, event: str, data: dict):
        """Trigger all callbacks for an event."""
        if event in self.hooks:
            for callback in self.hooks[event]:
                try:
                    if asyncio.iscoroutinefunction(callback):
                        await callback(data)
                    else:
                        callback(data)
                except Exception as e:
                    pass  # Log error but don't break


class PluginRegistry:
    """Registry for managing plugins."""
    
    def __init__(self):
        self.plugins: list[BasePlugin] = []
        self.by_type: dict[PluginType, list[BasePlugin]] = {t: [] for t in PluginType}
    
    def register(self, plugin: BasePlugin) -> bool:
        """Register a plugin."""
        if not plugin.validate_config():
            return False
        
        self.plugins.append(plugin)
        self.by_type[plugin.type].append(plugin)
        # Sort by priority (higher priority first)
        self.by_type[plugin.type].sort(key=lambda p: -p.priority)
        return True
    
    def unregister(self, name: str) -> bool:
        """Unregister a plugin by name."""
        for i, plugin in enumerate(self.plugins):
            if plugin.name == name:
                self.plugins.pop(i)
                self.by_type[plugin.type].remove(plugin)
                return True
        return False
    
    def get_plugins(self, plugin_type: PluginType) -> list[BasePlugin]:
        """Get plugins of a specific type."""
        return self.by_type.get(plugin_type, [])
    
    def get_all_plugins(self) -> list[BasePlugin]:
        """Get all registered plugins."""
        return self.plugins.copy()
    
    def enable_plugin(self, name: str) -> bool:
        """Enable a plugin by name."""
        for plugin in self.plugins:
            if plugin.name == name:
                plugin.enabled = True
                return True
        return False
    
    def disable_plugin(self, name: str) -> bool:
        """Disable a plugin by name."""
        for plugin in self.plugins:
            if plugin.name == name:
                plugin.enabled = False
                return True
        return False


# Global registry instance
registry = PluginRegistry()