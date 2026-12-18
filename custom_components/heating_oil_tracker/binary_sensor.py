"""Binary sensors for Heating Oil Tracker."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import OilTrackerConfigEntry
from .entity import OilTrackerEntity


class LowSensor(OilTrackerEntity, BinarySensorEntity):
    """On when the usable oil is at or below the low threshold."""

    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    def __init__(self, entry: OilTrackerConfigEntry) -> None:
        """Initialise."""
        super().__init__(entry, entry.runtime_data, "low")

    @property
    def is_on(self) -> bool | None:
        """Low or not."""
        return self.tracker.low


class DipDueSensor(OilTrackerEntity, BinarySensorEntity):
    """On when enough burner hours have passed for a calibration dip."""

    def __init__(self, entry: OilTrackerConfigEntry) -> None:
        """Initialise."""
        super().__init__(entry, entry.runtime_data, "dip_due")

    @property
    def is_on(self) -> bool:
        """Dip due or not."""
        return self.tracker.dip_due


class GoodTimeToOrderSensor(OilTrackerEntity, BinarySensorEntity):
    """On when the best price is at or below the target and the tank has room."""

    def __init__(self, entry: OilTrackerConfigEntry) -> None:
        """Initialise."""
        super().__init__(entry, entry.runtime_data, "good_time_to_order")

    @property
    def is_on(self) -> bool | None:
        """Good moment or not."""
        return self.tracker.good_time_to_order


async def async_setup_entry(
    hass: HomeAssistant, entry: OilTrackerConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Set up binary sensors."""
    entities: list[BinarySensorEntity] = [LowSensor(entry), DipDueSensor(entry)]
    if entry.runtime_data.price_entities:
        entities.append(GoodTimeToOrderSensor(entry))
    async_add_entities(entities)
