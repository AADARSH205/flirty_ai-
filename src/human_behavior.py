"""Human-like behavior simulation for anti-detection."""
from __future__ import annotations

import asyncio
import math
import random
import time
from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass
class HumanBehaviorConfig:
    """Configuration for human-like behavior."""
    # Tap behavior
    tap_pressure_variance: float = 0.3
    tap_duration_range: tuple[float, float] = (0.05, 0.15)  # seconds
    tap_position_jitter: float = 0.15  # fraction of element size
    
    # Swipe behavior
    swipe_bezier_control_points: int = 2
    swipe_duration_range: tuple[float, float] = (0.3, 0.6)
    swipe_velocity_variance: float = 0.2
    swipe_pause_probability: float = 0.1
    swipe_pause_duration: tuple[float, float] = (0.05, 0.15)
    
    # Timing distributions
    action_delay_distribution: str = "lognormal"  # "uniform", "normal", "lognormal"
    action_delay_params: tuple[float, float] = (1.5, 0.5)  # mu, sigma for lognormal
    
    # App lifecycle
    background_probability: float = 0.05  # per action
    background_duration_range: tuple[float, float] = (2.0, 8.0)
    app_switch_probability: float = 0.02
    
    # Thermal/battery simulation
    thermal_throttle_threshold: int = 50  # actions before throttle
    thermal_throttle_factor: float = 1.5  # slowdown multiplier
    battery_level_simulation: bool = True


@dataclass
class HumanBehaviorState:
    """Runtime state for human behavior simulation."""
    action_count: int = 0
    last_action_time: float = field(default_factory=time.time)
    thermal_level: int = 0
    last_background_time: float = 0
    consecutive_swipes: int = 0
    session_start: float = field(default_factory=time.time)


class HumanBehaviorSimulator:
    """Simulates human-like behavior patterns for anti-detection."""
    
    def __init__(self, config: Optional[HumanBehaviorConfig] = None):
        self.config = config or HumanBehaviorConfig()
        self.state = HumanBehaviorState()
        self._rng = random.Random()
    
    def _sample_delay(self) -> float:
        """Sample delay from configured distribution."""
        if self.config.action_delay_distribution == "uniform":
            return self._rng.uniform(*self.config.action_delay_params)
        elif self.config.action_delay_distribution == "normal":
            return max(0.1, self._rng.gauss(*self.config.action_delay_params))
        elif self.config.action_delay_distribution == "lognormal":
            mu, sigma = self.config.action_delay_params
            return max(0.1, self._rng.lognormvariate(mu, sigma))
        return 1.0
    
    def _bezier_curve(self, start: tuple[float, float], end: tuple[float, float], 
                      control_points: int = 2) -> list[tuple[float, float]]:
        """Generate bezier curve points for human-like swipe."""
        points = [start]
        for i in range(1, control_points + 1):
            t = i / (control_points + 1)
            # Add randomness to control points
            cx = start[0] + t * (end[0] - start[0]) + self._rng.uniform(-50, 50)
            cy = start[1] + t * (end[1] - start[1]) + self._rng.uniform(-50, 50)
            points.append((cx, cy))
        points.append(end)
        return points
    
    def _bezier_point(self, points: list[tuple[float, float]], t: float) -> tuple[float, float]:
        """Calculate point on bezier curve at parameter t."""
        n = len(points) - 1
        x = y = 0.0
        for i, (px, py) in enumerate(points):
            # Bernstein polynomial
            coeff = math.comb(n, i) * (t ** i) * ((1 - t) ** (n - i))
            x += coeff * px
            y += coeff * py
        return (x, y)
    
    def generate_swipe_path(self, start: tuple[int, int], end: tuple[int, int],
                            control_points: int = 2, num_points: int = 20) -> list[tuple[int, int]]:
        """Generate human-like swipe path with bezier curve."""
        # Convert to float for calculation
        start_f = (float(start[0]), float(start[1]))
        end_f = (float(end[0]), float(end[1]))
        
        # Generate control points with randomness
        ctrl_points = [start_f]
        for i in range(1, control_points + 1):
            t = i / (control_points + 1)
            cx = start_f[0] + t * (end_f[0] - start_f[0]) + self._rng.uniform(-60, 60)
            cy = start_f[1] + t * (end_f[1] - start_f[1]) + self._rng.uniform(-60, 60)
            ctrl_points.append((cx, cy))
        ctrl_points.append(end_f)
        
        # Sample points along bezier curve
        path = []
        for i in range(num_points + 1):
            t = i / num_points
            x = y = 0.0
            n = len(ctrl_points) - 1
            for i, (px, py) in enumerate(ctrl_points):
                coeff = math.comb(n, i) * (t ** i) * ((1 - t) ** (n - i))
                x += coeff * px
                y += coeff * py
            # Add micro-jitter
            x += self._rng.uniform(-1, 1)
            y += self._rng.uniform(-1, 1)
            path.append((int(x), int(y)))
        
        return path
    
    def get_swipe_duration(self, distance: float) -> float:
        """Calculate swipe duration based on distance with human variance."""
        base_duration = distance / 2000.0  # ~2000 px/sec base speed
        base_duration = max(self.config.swipe_duration_range[0], 
                           min(self.config.swipe_duration_range[1], base_duration))
        
        # Add variance
        variance = self.config.swipe_velocity_variance
        duration = base_duration * self._rng.uniform(1 - variance, 1 + variance)
        
        # Thermal throttling
        if self.state.thermal_level >= self.config.thermal_throttle_threshold:
            duration *= self.config.thermal_throttle_factor
        
        return duration
    
    def get_tap_position(self, bounds: tuple[int, int, int, int], 
                         jitter_px: Optional[int] = None) -> tuple[int, int]:
        """Calculate human-like tap position with pressure simulation."""
        x1, y1, x2, y2 = bounds
        cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
        
        # Jitter
        jitter = jitter_px if jitter_px is not None else int(self.config.tap_position_jitter * min(x2 - x1, y2 - y1))
        jitter = max(1, jitter)
        dx = self._rng.randint(-jitter, jitter)
        dy = self._rng.randint(-jitter, jitter)
        
        # Clamp to bounds with margin
        tx = max(x1 + 2, min(x2 - 2, cx + dx))
        ty = max(y1 + 2, min(y2 - 2, cy + dy))
        
        return (tx, ty)
    
    def get_tap_duration(self) -> float:
        """Get human-like tap duration (press time)."""
        return self._rng.uniform(*self.config.tap_duration_range)
    
    async def maybe_background_app(self, device_manager) -> bool:
        """Randomly background the app to simulate human behavior."""
        if self._rng.random() < self.config.background_probability:
            # Simulate pressing home or recent apps
            try:
                await device_manager.press_home()
                await asyncio.sleep(self._rng.uniform(*self.config.background_duration_range))
                # App will be in background, next action will bring it back
                return True
            except Exception:
                pass
        return False
    
    def update_thermal_state(self):
        """Update thermal throttling state."""
        self.state.action_count += 1
        self.state.consecutive_swipes += 1
        
        # Increase thermal level based on action frequency
        time_since_last = time.time() - self.state.last_action_time
        if time_since_last < 2.0:  # Actions too fast
            self.state.thermal_level += 2
        elif time_since_last < 5.0:
            self.state.thermal_level += 1
        else:
            # Cool down
            self.state.thermal_level = max(0, self.state.thermal_level - 1)
        
        self.state.last_action_time = time.time()
    
    def get_action_delay(self) -> float:
        """Get delay before next action."""
        delay = self._sample_delay()
        
        # Thermal throttling
        if self.state.thermal_level >= self.config.thermal_throttle_threshold:
            delay *= self.config.thermal_throttle_factor
        
        return delay
    
    def reset_swipe_counter(self):
        self.state.consecutive_swipes = 0


# Convenience functions for easy integration with DeviceManager (sync or async)

async def human_tap(device_manager, bounds: tuple[int, int, int, int], 
                    simulator: HumanBehaviorSimulator) -> bool:
    """Perform human-like tap. Works with both sync and async device managers."""
    tx, ty = simulator.get_tap_position(bounds)
    duration = simulator.get_tap_duration()
    
    try:
        # Check if device manager has async interface (has _d attribute and _loop)
        if hasattr(device_manager, '_d') and hasattr(device_manager, '_run_sync'):
            await device_manager._run_sync(device_manager._d.click, tx, ty)
        else:
            device_manager.human_tap(bounds)
        await asyncio.sleep(duration)
        return True
    except Exception:
        return False


async def human_swipe(device_manager, start: tuple[int, int], end: tuple[int, int],
                      simulator: HumanBehaviorSimulator) -> bool:
    """Perform human-like swipe with bezier curve. Works with both sync and async device managers."""
    path = simulator.generate_swipe_path(start, end)
    distance = math.hypot(end[0] - start[0], end[1] - start[1])
    duration = simulator.get_swipe_duration(distance)
    
    try:
        # Check if device manager has async interface
        if hasattr(device_manager, '_d') and hasattr(device_manager, '_run_sync'):
            await device_manager.human_swipe_from_to(start, end, duration)
        else:
            # Use sync swipe
            device_manager.human_scroll_down()
        simulator.update_thermal_state()
        simulator.reset_swipe_counter()
        return True
    except Exception:
        return False


# Add helper method to AsyncDeviceManager for swipe with custom duration
# This would be added to AsyncDeviceManager class:
# 
# async def human_swipe_from_to(self, start: tuple[int, int], end: tuple[int, int], duration: float) -> bool:
#     """Swipe from start to end with custom duration."""
#     if not self._d:
#         return False
#     try:
#         await self._run_sync(self._d.swipe, start[0], start[1], end[0], end[1], duration=duration)
#         return True
#     except Exception:
#         return False