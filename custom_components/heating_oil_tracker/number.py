"""Number entities for Heating Oil Tracker settings."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfVolume
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import OilTrackerConfigEntry
from .const import MAX_RATE, MIN_RATE
from .entity import OilTrackerEntity


class RateNumber(OilTrackerEntity, NumberEntity):
    """Litres per burner hour. Calibration dips update it automatically."""

    _attr_native_min_value = MIN_RATE
    _attr_native_max_value = MAX_RATE
    _attr_native_step = 0.001
    _attr_native_unit_of_measurement = "L/h"
    _attr_mode = NumberMode.BOX
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, entry: OilTrackerConfigEntry) -> None:
        """Initialise."""
        super().__init__(entry, entry.runtime_data, "consumption_rate")

    @property
    def native_value(self) -> float:
        """Current rate."""
        return round(self.tracker.data.rate, 3)

    async def async_set_native_value(self, value: float) -> None:
        """Set the rate."""
        self.tracker.set_rate(value)


class SettingNumber(OilTrackerEntity, NumberEntity):
    """A stored setting."""

    _attr_mode = NumberMode.BOX
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, entry: OilTrackerConfigEntry, key: str, field: str) -> None:
        """Initialise."""
        super().__init__(entry, entry.runtime_data, key)
        self._field = field

    @property
    def native_value(self) -> float | None:
        """Current value."""
        return getattr(self.tracker.data, self._field)

    async def async_set_native_value(self, value: float) -> None:
        """Store the value."""
        self.tracker.set_setting(self._field, value)


class LowThresholdNumber(SettingNumber):
    """Usable litres at which the tank counts as low."""

    _attr_native_min_value = 0
    _attr_native_max_value = 100000
    _attr_native_step = 10
    _attr_native_unit_of_measurement = UnitOfVolume.LITERS

    def __init__(self, entry: OilTrackerConfigEntry) -> None:
        """Initialise."""
        super().__init__(entry, "low_threshold", "low_threshold")


class TargetPriceNumber(SettingNumber):
    """Price per litre you consider a good deal."""

    _attr_native_min_value = 0
    _attr_native_max_value = 10
    _attr_native_step = 0.001

    def __init__(self, entry: OilTrackerConfigEntry) -> None:
        """Initialise."""
        super().__init__(entry, "target_price", "target_price")

    @property
    def native_unit_of_measurement(self) -> str:
        """Currency per litre."""
        return f"{self.hass.config.currency}/{UnitOfVolume.LITERS}"


class OrderBelowNumber(SettingNumber):
    """Only suggest ordering when the tank is at or below this fill level."""

    _attr_native_min_value = 0
    _attr_native_max_value = 100
    _attr_native_step = 1
    _attr_native_unit_of_measurement = PERCENTAGE

    def __init__(self, entry: OilTrackerConfigEntry) -> None:
        """Initialise."""
        super().__init__(entry, "order_below_percent", "order_below_percent")


async def async_setup_entry(
    hass: HomeAssistant, entry: OilTrackerConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Set up number entities."""
    entities: list[NumberEntity] = [RateNumber(entry), LowThresholdNumber(entry)]
    if entry.runtime_data.price_entities:
        entities += [TargetPriceNumber(entry), OrderBelowNumber(entry)]
    async_add_entities(entities)
