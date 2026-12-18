"""Tank geometry: dipstick reading (cm) to volume (litres).

All dimensions are inner dimensions in centimetres. 1 litre = 1000 cm³.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .const import SHAPE_HORIZONTAL, SHAPE_RECTANGULAR, SHAPE_VERTICAL


@dataclass(frozen=True)
class Tank:
    """A tank with a known shape and inner dimensions."""

    shape: str
    diameter: float = 0.0
    height: float = 0.0
    length: float = 0.0
    width: float = 0.0

    def __post_init__(self) -> None:
        """Validate dimensions."""
        if self.shape == SHAPE_HORIZONTAL:
            if self.diameter <= 0 or self.length <= 0:
                raise ValueError("diameter and length must be positive")
        elif self.shape == SHAPE_VERTICAL:
            if self.diameter <= 0 or self.height <= 0:
                raise ValueError("diameter and height must be positive")
        elif self.shape == SHAPE_RECTANGULAR:
            if self.height <= 0 or self.length <= 0 or self.width <= 0:
                raise ValueError("height, length and width must be positive")
        else:
            raise ValueError(f"unknown tank shape: {self.shape}")

    @property
    def max_depth(self) -> float:
        """Highest possible dipstick reading in cm."""
        return self.diameter if self.shape == SHAPE_HORIZONTAL else self.height

    @property
    def capacity(self) -> float:
        """Geometric capacity in litres."""
        return self.volume(self.max_depth)

    def volume(self, depth_cm: float) -> float:
        """Return the volume in litres for an oil depth in cm."""
        h = min(max(depth_cm, 0.0), self.max_depth)
        if self.shape == SHAPE_HORIZONTAL:
            r = self.diameter / 2
            # Area of a circular segment of height h, times the length.
            area = r * r * math.acos((r - h) / r) - (r - h) * math.sqrt(max(0.0, 2 * r * h - h * h))
            return area * self.length / 1000
        if self.shape == SHAPE_VERTICAL:
            r = self.diameter / 2
            return math.pi * r * r * h / 1000
        return self.length * self.width * h / 1000


LITERS_PER_US_GALLON = 3.785411784  # exact by definition
NOZZLE_RATING_BAR = 6.894757293168361  # nozzles are rated at 100 psi


def nozzle_flow(gph: float, pressure_bar: float) -> float:
    """Litres per hour of a nozzle rated `gph` US gal/h at 100 psi, run at `pressure_bar`.

    The flow through a nozzle rises with the square root of the pump pressure. For several
    nozzles firing at the same time, pass the sum of their ratings.
    """
    if gph <= 0 or pressure_bar <= 0:
        raise ValueError("nozzle rating and pump pressure must be positive")
    return gph * LITERS_PER_US_GALLON * (pressure_bar / NOZZLE_RATING_BAR) ** 0.5


def calibrated_rate(
    previous_liters: float,
    delivered_liters: float,
    current_liters: float,
    burner_hours: float,
) -> float | None:
    """Litres per burner hour between two dips, or None when it cannot be computed."""
    if burner_hours <= 0:
        return None
    used = previous_liters + delivered_liters - current_liters
    if used <= 0:
        return None
    return used / burner_hours
