"""Constants for Heating Oil Tracker."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "heating_oil_tracker"

CONF_TANK_SHAPE: Final = "tank_shape"
CONF_DIAMETER: Final = "diameter_cm"
CONF_HEIGHT: Final = "height_cm"
CONF_LENGTH: Final = "length_cm"
CONF_WIDTH: Final = "width_cm"
CONF_RESERVE: Final = "reserve_cm"
CONF_BURNER_SOURCE: Final = "burner_source"
CONF_BURNER_ENTITY: Final = "burner_entity"
CONF_INITIAL_RATE: Final = "initial_rate"
CONF_CALIBRATION_HOURS: Final = "calibration_hours"
CONF_INITIAL_DIP: Final = "initial_dip_cm"
CONF_PRICE_ENTITIES: Final = "price_entities"
CONF_NOZZLE_GPH: Final = "nozzle_gph"
CONF_PUMP_PRESSURE: Final = "pump_pressure_bar"

SHAPE_HORIZONTAL: Final = "horizontal_cylinder"
SHAPE_VERTICAL: Final = "vertical_cylinder"
SHAPE_RECTANGULAR: Final = "rectangular"
SHAPES: Final = [SHAPE_HORIZONTAL, SHAPE_VERTICAL, SHAPE_RECTANGULAR]

SOURCE_COUNTER: Final = "hours_counter"
SOURCE_SWITCH: Final = "on_off"
SOURCES: Final = [SOURCE_COUNTER, SOURCE_SWITCH]

DEFAULT_RATE: Final = 1.0
DEFAULT_PUMP_PRESSURE: Final = 10.0
DEFAULT_CALIBRATION_HOURS: Final = 50.0
DEFAULT_LOW_THRESHOLD: Final = 300.0
DEFAULT_ORDER_BELOW_PERCENT: Final = 60.0

# A calibrated rate outside this band is treated as a measurement error and ignored.
MIN_RATE: Final = 0.1
MAX_RATE: Final = 10.0

DAILY_HISTORY_DAYS: Final = 14

SERVICE_RECORD_DIP: Final = "record_dip"
SERVICE_RECORD_DELIVERY: Final = "record_delivery"
ATTR_ENTRY_ID: Final = "config_entry_id"
ATTR_DIPSTICK_CM: Final = "dipstick_cm"
ATTR_LITERS: Final = "liters"
ATTR_DELIVERED: Final = "delivered_liters"
ATTR_RESTART_CALIBRATION: Final = "restart_calibration"

EVENT_DIP_RECORDED: Final = f"{DOMAIN}_dip_recorded"
EVENT_DELIVERY_RECORDED: Final = f"{DOMAIN}_delivery_recorded"

STORAGE_VERSION: Final = 1
