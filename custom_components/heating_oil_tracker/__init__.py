"""Heating Oil Tracker: know how much oil is in the tank without a tank sensor."""

from __future__ import annotations

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .const import (
    ATTR_DELIVERED,
    ATTR_RESTART_CALIBRATION,
    ATTR_DIPSTICK_CM,
    ATTR_ENTRY_ID,
    ATTR_LITERS,
    CONF_BURNER_ENTITY,
    CONF_BURNER_SOURCE,
    CONF_CALIBRATION_HOURS,
    CONF_DIAMETER,
    CONF_HEIGHT,
    CONF_INITIAL_DIP,
    CONF_INITIAL_RATE,
    CONF_NOZZLE_GPH,
    CONF_PUMP_PRESSURE,
    DEFAULT_PUMP_PRESSURE,
    CONF_LENGTH,
    CONF_PRICE_ENTITIES,
    CONF_RESERVE,
    CONF_TANK_SHAPE,
    CONF_WIDTH,
    DEFAULT_CALIBRATION_HOURS,
    DEFAULT_RATE,
    DOMAIN,
    EVENT_DELIVERY_RECORDED,
    EVENT_DIP_RECORDED,
    SERVICE_RECORD_DELIVERY,
    SERVICE_RECORD_DIP,
)
from .tank import Tank
from .tracker import OilTracker

PLATFORMS: list[Platform] = [Platform.BINARY_SENSOR, Platform.NUMBER, Platform.SENSOR]

type OilTrackerConfigEntry = ConfigEntry[OilTracker]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

RECORD_DIP_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_ENTRY_ID): cv.string,
        vol.Exclusive(ATTR_DIPSTICK_CM, "reading"): vol.All(vol.Coerce(float), vol.Range(min=0)),
        vol.Exclusive(ATTR_LITERS, "reading"): vol.All(vol.Coerce(float), vol.Range(min=0)),
        vol.Optional(ATTR_DELIVERED, default=0): vol.All(vol.Coerce(float), vol.Range(min=0, max=100000)),
        vol.Optional(ATTR_RESTART_CALIBRATION, default=False): cv.boolean,
    }
)
RECORD_DELIVERY_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_ENTRY_ID): cv.string,
        vol.Required(ATTR_LITERS): vol.All(vol.Coerce(float), vol.Range(min=0.1, max=100000)),
    }
)


def build_tank(options: dict) -> Tank:
    """Create a Tank from entry data/options."""
    return Tank(
        shape=options[CONF_TANK_SHAPE],
        diameter=float(options.get(CONF_DIAMETER) or 0),
        height=float(options.get(CONF_HEIGHT) or 0),
        length=float(options.get(CONF_LENGTH) or 0),
        width=float(options.get(CONF_WIDTH) or 0),
    )


def _get_tracker(hass: HomeAssistant, entry_id: str) -> OilTracker:
    entry = hass.config_entries.async_get_entry(entry_id)
    if entry is None or entry.domain != DOMAIN or entry.state is not ConfigEntryState.LOADED:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="entry_not_loaded", translation_placeholders={"entry_id": entry_id}
        )
    return entry.runtime_data


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the services."""

    async def record_dip(call: ServiceCall) -> ServiceResponse:
        tracker = _get_tracker(hass, call.data[ATTR_ENTRY_ID])
        if ATTR_DIPSTICK_CM in call.data:
            depth = call.data[ATTR_DIPSTICK_CM]
            if depth > tracker.tank.max_depth:
                raise ServiceValidationError(
                    translation_domain=DOMAIN,
                    translation_key="dip_too_deep",
                    translation_placeholders={"max": f"{tracker.tank.max_depth:g}"},
                )
            liters = tracker.tank.volume(depth)
        elif ATTR_LITERS in call.data:
            liters = call.data[ATTR_LITERS]
            if liters > tracker.tank.capacity * 1.02:
                raise ServiceValidationError(
                    translation_domain=DOMAIN,
                    translation_key="too_many_liters",
                    translation_placeholders={"max": f"{tracker.tank.capacity:.0f}"},
                )
            liters = min(liters, tracker.tank.capacity)
        else:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="reading_required")
        result = tracker.record_level(
            liters, call.data[ATTR_DELIVERED], restart_calibration=call.data[ATTR_RESTART_CALIBRATION]
        )
        hass.bus.async_fire(EVENT_DIP_RECORDED, {"config_entry_id": tracker.entry_id, **result})
        return result

    async def record_delivery(call: ServiceCall) -> ServiceResponse:
        tracker = _get_tracker(hass, call.data[ATTR_ENTRY_ID])
        level = tracker.record_delivery(call.data[ATTR_LITERS])
        result = {"delivered_liters": call.data[ATTR_LITERS], "liters": None if level is None else round(level, 1)}
        hass.bus.async_fire(EVENT_DELIVERY_RECORDED, {"config_entry_id": tracker.entry_id, **result})
        return result

    hass.services.async_register(
        DOMAIN, SERVICE_RECORD_DIP, record_dip, schema=RECORD_DIP_SCHEMA, supports_response=SupportsResponse.OPTIONAL
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_RECORD_DELIVERY,
        record_delivery,
        schema=RECORD_DELIVERY_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: OilTrackerConfigEntry) -> bool:
    """Set up a tank from a config entry."""
    conf = {**entry.data, **entry.options}
    tracker = OilTracker(
        hass,
        entry.entry_id,
        build_tank(conf),
        float(conf.get(CONF_RESERVE) or 0),
        conf[CONF_BURNER_SOURCE],
        conf[CONF_BURNER_ENTITY],
        float(conf.get(CONF_CALIBRATION_HOURS, DEFAULT_CALIBRATION_HOURS)),
        float(conf.get(CONF_INITIAL_RATE, DEFAULT_RATE)),
        conf.get(CONF_PRICE_ENTITIES, []),
        (float(conf[CONF_NOZZLE_GPH]), float(conf.get(CONF_PUMP_PRESSURE) or DEFAULT_PUMP_PRESSURE))
        if conf.get(CONF_NOZZLE_GPH)
        else None,
    )
    await tracker.async_load()
    initial_dip = entry.data.get(CONF_INITIAL_DIP)
    if initial_dip is not None and tracker.data.anchor_liters is None:
        tracker.record_level(tracker.tank.volume(float(initial_dip)))
    entry.runtime_data = tracker
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _async_reload(hass: HomeAssistant, entry: OilTrackerConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: OilTrackerConfigEntry) -> bool:
    """Unload a config entry."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.async_unload()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Remove stored data when the tank is deleted."""
    from homeassistant.helpers.storage import Store

    from .const import STORAGE_VERSION

    await Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}").async_remove()
