"""Sensors for Heating Oil Tracker."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTime, UnitOfVolume
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from . import OilTrackerConfigEntry
from .entity import OilTrackerEntity
from .tracker import OilTracker


def _ts(value: str | None) -> datetime | None:
    return dt_util.parse_datetime(value) if value else None


def _round(value: float | None, digits: int) -> float | None:
    return None if value is None else round(value, digits)


@dataclass(frozen=True, kw_only=True)
class OilSensorDescription(SensorEntityDescription):
    """Describes a tracker sensor."""

    value_fn: Callable[[OilTracker], Any]
    attrs_fn: Callable[[OilTracker], dict[str, Any]] | None = None


SENSORS: tuple[OilSensorDescription, ...] = (
    OilSensorDescription(
        key="level",
        device_class=SensorDeviceClass.VOLUME_STORAGE,
        native_unit_of_measurement=UnitOfVolume.LITERS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        value_fn=lambda t: _round(t.level, 1),
    ),
    OilSensorDescription(
        key="usable",
        device_class=SensorDeviceClass.VOLUME_STORAGE,
        native_unit_of_measurement=UnitOfVolume.LITERS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        value_fn=lambda t: _round(t.usable, 1),
    ),
    OilSensorDescription(
        key="fill_level",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        value_fn=lambda t: _round(t.percent, 1),
    ),
    OilSensorDescription(
        key="capacity",
        device_class=SensorDeviceClass.VOLUME_STORAGE,
        native_unit_of_measurement=UnitOfVolume.LITERS,
        suggested_display_precision=0,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda t: round(t.tank.capacity, 1),
    ),
    OilSensorDescription(
        key="oil_used",
        device_class=SensorDeviceClass.VOLUME,
        native_unit_of_measurement=UnitOfVolume.LITERS,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=1,
        value_fn=lambda t: round(t.data.used_total, 2),
    ),
    OilSensorDescription(
        key="average_daily_use",
        native_unit_of_measurement="L/d",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=lambda t: _round(t.average_daily_use, 2),
        attrs_fn=lambda t: {"days": len(t.data.daily)},
    ),
    OilSensorDescription(
        key="days_remaining",
        native_unit_of_measurement=UnitOfTime.DAYS,
        suggested_display_precision=0,
        value_fn=lambda t: _round(t.days_remaining, 1),
    ),
    OilSensorDescription(
        key="burner_hours_since_dip",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.HOURS,
        suggested_display_precision=1,
        value_fn=lambda t: _round(t.hours_since_dip, 2),
        attrs_fn=lambda t: {"calibration_hours": t.calibration_hours},
    ),
    OilSensorDescription(
        key="last_dip",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda t: _ts(t.data.last_dip),
        attrs_fn=lambda t: {"liters": _round(t.data.last_dip_liters, 1)},
    ),
    OilSensorDescription(
        key="last_calibration",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda t: _ts(t.data.last_calibration),
    ),
)


NOZZLE_SENSOR = OilSensorDescription(
    key="nozzle_flow",
    native_unit_of_measurement="L/h",
    entity_category=EntityCategory.DIAGNOSTIC,
    suggested_display_precision=2,
    value_fn=lambda t: _round(t.nozzle_rate, 3),
    attrs_fn=lambda t: {
        "nozzle_gph": t.nozzle[0] if t.nozzle else None,
        "pump_pressure_bar": t.nozzle[1] if t.nozzle else None,
        "measured_rate": round(t.data.rate, 3),
        "deviation_percent": _round(t.nozzle_deviation, 1),
        "last_nozzle_change": t.data.last_nozzle_change,
    },
)


class OilSensor(OilTrackerEntity, SensorEntity):
    """A tracker value."""

    entity_description: OilSensorDescription

    def __init__(self, entry: OilTrackerConfigEntry, description: OilSensorDescription) -> None:
        """Initialise."""
        super().__init__(entry, entry.runtime_data, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> Any:
        """Current value."""
        return self.entity_description.value_fn(self.tracker)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Extra attributes."""
        fn = self.entity_description.attrs_fn
        return fn(self.tracker) if fn else None


class BestPriceSensor(OilTrackerEntity, SensorEntity):
    """Lowest price among the configured price entities."""

    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 3

    def __init__(self, entry: OilTrackerConfigEntry) -> None:
        """Initialise."""
        super().__init__(entry, entry.runtime_data, "best_price")

    @property
    def native_unit_of_measurement(self) -> str:
        """Currency per litre."""
        return f"{self.hass.config.currency}/{UnitOfVolume.LITERS}"

    @property
    def native_value(self) -> float | None:
        """Lowest price."""
        best = self.tracker.best_price
        return None if best is None else best[0]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Source of the best price and all valid prices."""
        best = self.tracker.best_price
        return {"source": best[1] if best else None, "prices": self.tracker.prices}


async def async_setup_entry(
    hass: HomeAssistant, entry: OilTrackerConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Set up sensors."""
    entities: list[SensorEntity] = [OilSensor(entry, d) for d in SENSORS]
    if entry.runtime_data.nozzle is not None:
        entities.append(OilSensor(entry, NOZZLE_SENSOR))
    if entry.runtime_data.price_entities:
        entities.append(BestPriceSensor(entry))
    async_add_entities(entities)
