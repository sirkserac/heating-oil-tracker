"""Config and options flow for Heating Oil Tracker."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_NAME, Platform
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import (
    CONF_BURNER_ENTITY,
    CONF_BURNER_SOURCE,
    CONF_CALIBRATION_HOURS,
    CONF_DIAMETER,
    CONF_HEIGHT,
    CONF_INITIAL_DIP,
    CONF_INITIAL_RATE,
    CONF_LENGTH,
    CONF_NOZZLE_GPH,
    CONF_PUMP_PRESSURE,
    CONF_PRICE_ENTITIES,
    CONF_RESERVE,
    CONF_TANK_SHAPE,
    CONF_WIDTH,
    DEFAULT_CALIBRATION_HOURS,
    DEFAULT_PUMP_PRESSURE,
    DEFAULT_RATE,
    DOMAIN,
    SHAPE_HORIZONTAL,
    SHAPE_RECTANGULAR,
    SHAPE_VERTICAL,
    SHAPES,
    SOURCE_COUNTER,
    SOURCES,
)
from .tank import Tank


def _cm() -> selector.NumberSelector:
    return selector.NumberSelector(
        selector.NumberSelectorConfig(min=1, max=2000, step=0.5, unit_of_measurement="cm", mode=selector.NumberSelectorMode.BOX)
    )


def _dims_schema(shape: str, defaults: dict[str, Any]) -> vol.Schema:
    num = _cm()
    fields: dict[Any, Any] = {}
    if shape in (SHAPE_HORIZONTAL, SHAPE_VERTICAL):
        fields[vol.Required(CONF_DIAMETER, default=defaults.get(CONF_DIAMETER, vol.UNDEFINED))] = num
    if shape in (SHAPE_VERTICAL, SHAPE_RECTANGULAR):
        fields[vol.Required(CONF_HEIGHT, default=defaults.get(CONF_HEIGHT, vol.UNDEFINED))] = num
    fields[vol.Required(CONF_LENGTH, default=defaults.get(CONF_LENGTH, vol.UNDEFINED))] = num
    if shape == SHAPE_RECTANGULAR:
        fields[vol.Required(CONF_WIDTH, default=defaults.get(CONF_WIDTH, vol.UNDEFINED))] = num
    fields[vol.Optional(CONF_RESERVE, default=defaults.get(CONF_RESERVE, 0))] = selector.NumberSelector(
        selector.NumberSelectorConfig(min=0, max=100, step=0.5, unit_of_measurement="cm", mode=selector.NumberSelectorMode.BOX)
    )
    return vol.Schema(fields)


def _burner_schema(defaults: dict[str, Any], with_initial_dip: bool) -> vol.Schema:
    """Burner settings. The starting rate and first dip are only asked when the tank is added."""
    source = defaults.get(CONF_BURNER_SOURCE, SOURCE_COUNTER)
    fields: dict[Any, Any] = {
        vol.Required(CONF_BURNER_SOURCE, default=source): selector.SelectSelector(
            selector.SelectSelectorConfig(options=SOURCES, translation_key=CONF_BURNER_SOURCE, mode=selector.SelectSelectorMode.LIST)
        ),
        vol.Required(CONF_BURNER_ENTITY, default=defaults.get(CONF_BURNER_ENTITY, vol.UNDEFINED)): selector.EntitySelector(
            selector.EntitySelectorConfig(domain=[Platform.SENSOR, Platform.BINARY_SENSOR, Platform.SWITCH, "input_boolean"])
        ),
        vol.Required(
            CONF_CALIBRATION_HOURS, default=defaults.get(CONF_CALIBRATION_HOURS, DEFAULT_CALIBRATION_HOURS)
        ): selector.NumberSelector(
            selector.NumberSelectorConfig(min=5, max=500, step=1, unit_of_measurement="h", mode=selector.NumberSelectorMode.BOX)
        ),
    }
    nozzle = defaults.get(CONF_NOZZLE_GPH)
    fields[vol.Optional(CONF_NOZZLE_GPH, description={"suggested_value": nozzle})] = selector.NumberSelector(
        selector.NumberSelectorConfig(min=0.1, max=10, step=0.01, unit_of_measurement="US gal/h", mode=selector.NumberSelectorMode.BOX)
    )
    fields[
        vol.Optional(CONF_PUMP_PRESSURE, default=defaults.get(CONF_PUMP_PRESSURE, DEFAULT_PUMP_PRESSURE))
    ] = selector.NumberSelector(
        selector.NumberSelectorConfig(min=4, max=30, step=0.1, unit_of_measurement="bar", mode=selector.NumberSelectorMode.BOX)
    )
    if with_initial_dip:
        fields[vol.Required(CONF_INITIAL_RATE, default=defaults.get(CONF_INITIAL_RATE, DEFAULT_RATE))] = selector.NumberSelector(
            selector.NumberSelectorConfig(min=0.1, max=10, step=0.01, unit_of_measurement="L/h", mode=selector.NumberSelectorMode.BOX)
        )
        fields[vol.Optional(CONF_INITIAL_DIP)] = selector.NumberSelector(
            selector.NumberSelectorConfig(min=0, max=2000, step=0.5, unit_of_measurement="cm", mode=selector.NumberSelectorMode.BOX)
        )
    return vol.Schema(fields)


def _validate_dims(shape: str, data: dict[str, Any]) -> dict[str, str]:
    try:
        Tank(
            shape=shape,
            diameter=float(data.get(CONF_DIAMETER) or 0),
            height=float(data.get(CONF_HEIGHT) or 0),
            length=float(data.get(CONF_LENGTH) or 0),
            width=float(data.get(CONF_WIDTH) or 0),
        )
    except ValueError:
        return {"base": "invalid_dimensions"}
    depth = data.get(CONF_DIAMETER) if shape == SHAPE_HORIZONTAL else data.get(CONF_HEIGHT)
    if float(data.get(CONF_RESERVE) or 0) >= float(depth or 0):
        return {CONF_RESERVE: "reserve_too_high"}
    return {}


def _validate_burner(hass_states: Any, data: dict[str, Any], max_depth: float | None) -> dict[str, str]:
    entity_id: str = data[CONF_BURNER_ENTITY]
    domain = entity_id.split(".")[0]
    if data[CONF_BURNER_SOURCE] == SOURCE_COUNTER and domain != "sensor":
        return {CONF_BURNER_ENTITY: "counter_must_be_sensor"}
    if data[CONF_BURNER_SOURCE] != SOURCE_COUNTER and domain == "sensor":
        return {CONF_BURNER_ENTITY: "on_off_must_not_be_sensor"}
    dip = data.get(CONF_INITIAL_DIP)
    if dip is not None and max_depth is not None and float(dip) > max_depth:
        return {CONF_INITIAL_DIP: "dip_too_deep"}
    return {}


class HeatingOilTrackerConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up a tank."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialise."""
        self._data: dict[str, Any] = {}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Name and shape."""
        if user_input is not None:
            self._data.update(user_input)
            return await self.async_step_dimensions()
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_NAME, default="Heating oil tank"): selector.TextSelector(),
                    vol.Required(CONF_TANK_SHAPE, default=SHAPE_HORIZONTAL): selector.SelectSelector(
                        selector.SelectSelectorConfig(options=SHAPES, translation_key=CONF_TANK_SHAPE, mode=selector.SelectSelectorMode.LIST)
                    ),
                }
            ),
        )

    async def async_step_dimensions(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Inner dimensions."""
        errors: dict[str, str] = {}
        shape = self._data[CONF_TANK_SHAPE]
        if user_input is not None:
            errors = _validate_dims(shape, user_input)
            if not errors:
                self._data.update(user_input)
                return await self.async_step_burner()
        return self.async_show_form(
            step_id="dimensions", data_schema=_dims_schema(shape, user_input or {}), errors=errors
        )

    async def async_step_burner(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Burner hours source and rate."""
        errors: dict[str, str] = {}
        tank = Tank(
            shape=self._data[CONF_TANK_SHAPE],
            diameter=float(self._data.get(CONF_DIAMETER) or 0),
            height=float(self._data.get(CONF_HEIGHT) or 0),
            length=float(self._data.get(CONF_LENGTH) or 0),
            width=float(self._data.get(CONF_WIDTH) or 0),
        )
        if user_input is not None:
            errors = _validate_burner(self.hass.states, user_input, tank.max_depth)
            if not errors:
                self._data.update(user_input)
                name = self._data.pop(CONF_NAME)
                return self.async_create_entry(title=name, data=self._data)
        return self.async_show_form(
            step_id="burner",
            data_schema=_burner_schema(user_input or {}, with_initial_dip=True),
            errors=errors,
            description_placeholders={"capacity": f"{tank.capacity:.0f}", "max_depth": f"{tank.max_depth:g}"},
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Options flow."""
        return HeatingOilTrackerOptionsFlow()


class HeatingOilTrackerOptionsFlow(OptionsFlow):
    """Change dimensions, burner settings and price sources."""

    def __init__(self) -> None:
        """Initialise."""
        self._options: dict[str, Any] = {}

    @property
    def _current(self) -> dict[str, Any]:
        return {**self.config_entry.data, **self.config_entry.options}

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Dimensions."""
        cur = self._current
        shape = cur[CONF_TANK_SHAPE]
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = _validate_dims(shape, user_input)
            if not errors:
                self._options.update(user_input)
                return await self.async_step_burner()
        return self.async_show_form(step_id="init", data_schema=_dims_schema(shape, user_input or cur), errors=errors)

    async def async_step_burner(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Burner, calibration and prices."""
        cur = self._current
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = _validate_burner(self.hass.states, user_input, None)
            if not errors:
                self._options.update(user_input)
                # An emptied field is missing from the input: store that the nozzle was removed.
                self._options.setdefault(CONF_NOZZLE_GPH, None)
                self._options.setdefault(CONF_PRICE_ENTITIES, [])
                return self.async_create_entry(data=self._options)
        schema = _burner_schema(user_input or cur, with_initial_dip=False).extend(
            {
                vol.Optional(CONF_PRICE_ENTITIES, default=cur.get(CONF_PRICE_ENTITIES, [])): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain=[Platform.SENSOR, "input_number"], multiple=True)
                )
            }
        )
        return self.async_show_form(step_id="burner", data_schema=schema, errors=errors)
