"""Integration tests: config flow, services, burner sources, persistence."""

from datetime import timedelta

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import ServiceValidationError

from custom_components.heating_oil_tracker.const import DOMAIN

COUNTER = "sensor.demo_boiler_burner_hours"
SWITCH = "binary_sensor.demo_burner_running"


async def _setup(hass: HomeAssistant, **data) -> MockConfigEntry:
    base = {
        "tank_shape": "horizontal_cylinder",
        "diameter_cm": 100.0,
        "length_cm": 200.0,
        "reserve_cm": 5.0,
        "burner_source": "hours_counter",
        "burner_entity": COUNTER,
        "initial_rate": 1.0,
        "calibration_hours": 50.0,
    }
    base.update(data)
    entry = MockConfigEntry(domain=DOMAIN, title="Demo tank", data=base)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _counter(hass: HomeAssistant, freezer: FrozenDateTimeFactory, value: str, hours: float) -> None:
    """Let `hours` of wall-clock time pass, then report a new counter value."""
    freezer.tick(timedelta(hours=hours))
    hass.states.async_set(COUNTER, value)
    await hass.async_block_till_done()


def _f(hass, entity_id):
    return float(hass.states.get(entity_id).state)


async def test_config_flow(hass: HomeAssistant) -> None:
    hass.states.async_set(COUNTER, "1000")
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"name": "Demo tank", "tank_shape": "horizontal_cylinder"}
    )
    assert result["step_id"] == "dimensions"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"diameter_cm": 100, "length_cm": 200, "reserve_cm": 100}
    )
    assert result["errors"] == {"reserve_cm": "reserve_too_high"}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"diameter_cm": 100, "length_cm": 200, "reserve_cm": 5}
    )
    assert result["step_id"] == "burner"
    assert result["description_placeholders"]["capacity"] == "1571"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"burner_source": "hours_counter", "burner_entity": SWITCH, "initial_rate": 1.1, "calibration_hours": 50},
    )
    assert result["errors"] == {"burner_entity": "counter_must_be_sensor"}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"burner_source": "hours_counter", "burner_entity": COUNTER, "initial_rate": 1.1, "calibration_hours": 50, "initial_dip_cm": 50},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert _f(hass, "sensor.demo_tank_oil_in_tank") == pytest.approx(785.4, abs=0.1)
    assert hass.states.get("binary_sensor.demo_tank_good_time_to_order") is None


async def test_counter_mode_dip_and_calibration(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    hass.states.async_set(COUNTER, "1000")
    entry = await _setup(hass)
    assert hass.states.get("sensor.demo_tank_oil_in_tank").state == "unknown"

    resp = await hass.services.async_call(
        DOMAIN, "record_dip", {"config_entry_id": entry.entry_id, "liters": 1000}, blocking=True, return_response=True
    )
    assert resp["reason"] == "first_dip"
    assert _f(hass, "sensor.demo_tank_oil_in_tank") == 1000

    # 20 burner hours at 1.0 L/h
    await _counter(hass, freezer, "1020", 48)
    assert _f(hass, "sensor.demo_tank_oil_in_tank") == pytest.approx(980)
    assert _f(hass, "sensor.demo_tank_oil_used") == pytest.approx(20)

    # Interim dip after only 20 h: level corrected, no calibration, period keeps running
    resp = await hass.services.async_call(
        DOMAIN, "record_dip", {"config_entry_id": entry.entry_id, "liters": 975}, blocking=True, return_response=True
    )
    assert resp["calibrated"] is False and resp["reason"] == "too_few_burner_hours"
    assert _f(hass, "sensor.demo_tank_oil_in_tank") == 975

    # 30 more hours (50 since the calibration dip), real use 1.2 L/h => 1000 - 60 = 940
    await _counter(hass, freezer, "1050", 72)
    # Only 30 h since the last (interim) dip, so no new dip is asked for yet ...
    assert hass.states.get("binary_sensor.demo_tank_dip_due").state == "off"
    # ... but the calibration baseline (50 h since the first dip) is long enough.
    resp = await hass.services.async_call(
        DOMAIN, "record_dip", {"config_entry_id": entry.entry_id, "liters": 940}, blocking=True, return_response=True
    )
    assert resp["calibrated"] is True
    assert resp["rate"] == pytest.approx(1.2)
    assert _f(hass, "number.demo_tank_consumption_per_burner_hour") == pytest.approx(1.2)
    assert hass.states.get("binary_sensor.demo_tank_dip_due").state == "off"

    await _counter(hass, freezer, "1060", 24)
    assert _f(hass, "sensor.demo_tank_oil_in_tank") == pytest.approx(928)


async def test_baseline_grows_and_can_be_restarted(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    """Each later dip recalculates the rate over the whole period since the first dip."""
    hass.states.async_set(COUNTER, "0")
    entry = await _setup(hass)

    async def dip(liters: float, **extra: object) -> dict:
        return await hass.services.async_call(
            DOMAIN, "record_dip", {"config_entry_id": entry.entry_id, "liters": liters, **extra},
            blocking=True, return_response=True,
        )

    await dip(1500)
    await _counter(hass, freezer, "50", 120)
    # A reading 10 L too high after 50 h: rate (1500 - 1435) / 50 = 1.3 instead of the true 1.5
    resp = await dip(1435)
    assert resp["calibrated"] and resp["rate"] == pytest.approx(1.3)
    assert resp["baseline_hours"] == pytest.approx(50)
    await _counter(hass, freezer, "250", 480)
    # Exact reading after 250 h in total: true level 1500 - 250 * 1.5 = 1125.
    # The rate is taken over all 250 h, so the earlier reading error no longer counts.
    resp = await dip(1125)
    assert resp["calibrated"] and resp["rate"] == pytest.approx(1.5)
    assert resp["baseline_hours"] == pytest.approx(250)
    assert resp["baseline_liters_used"] == pytest.approx(375)
    assert hass.states.get("binary_sensor.demo_tank_dip_due").state == "off"

    # After a burner service the nozzle burns 1.8 L/h: restart the baseline.
    resp = await dip(1125, restart_calibration=True)
    assert resp["reason"] == "calibration_restarted" and resp["rate"] == pytest.approx(1.5)
    await _counter(hass, freezer, "310", 150)
    resp = await dip(1125 - 60 * 1.8)
    assert resp["calibrated"] and resp["rate"] == pytest.approx(1.8)


async def test_unrecorded_delivery_restarts_baseline(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    """A dip that shows more oil than possible (delivery not recorded) restarts the baseline."""
    hass.states.async_set(COUNTER, "0")
    entry = await _setup(hass)
    await hass.services.async_call(DOMAIN, "record_dip", {"config_entry_id": entry.entry_id, "liters": 300}, blocking=True)
    await _counter(hass, freezer, "60", 150)
    resp = await hass.services.async_call(
        DOMAIN, "record_dip", {"config_entry_id": entry.entry_id, "liters": 1400}, blocking=True, return_response=True
    )
    assert resp["calibrated"] is False and resp["reason"] == "implausible_rate"
    assert _f(hass, "number.demo_tank_consumption_per_burner_hour") == pytest.approx(1.0)
    assert _f(hass, "sensor.demo_tank_oil_in_tank") == 1400
    await _counter(hass, freezer, "110", 150)
    resp = await hass.services.async_call(
        DOMAIN, "record_dip", {"config_entry_id": entry.entry_id, "liters": 1400 - 50 * 1.4},
        blocking=True, return_response=True,
    )
    assert resp["calibrated"] and resp["rate"] == pytest.approx(1.4)


async def test_delivery_and_calibration_across_delivery(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    hass.states.async_set(COUNTER, "0")
    entry = await _setup(hass)
    await hass.services.async_call(DOMAIN, "record_dip", {"config_entry_id": entry.entry_id, "liters": 200}, blocking=True)
    await _counter(hass, freezer, "40", 96)
    resp = await hass.services.async_call(
        DOMAIN, "record_delivery", {"config_entry_id": entry.entry_id, "liters": 1000}, blocking=True, return_response=True
    )
    assert resp["liters"] == pytest.approx(1160)
    await _counter(hass, freezer, "60", 48)
    # True use 1.5 L/h over 60 h = 90 L => 200 + 1000 - 90 = 1110
    resp = await hass.services.async_call(
        DOMAIN, "record_dip", {"config_entry_id": entry.entry_id, "liters": 1110}, blocking=True, return_response=True
    )
    assert resp["calibrated"] is True
    assert resp["rate"] == pytest.approx(1.5)


async def test_counter_glitches_are_ignored(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    hass.states.async_set(COUNTER, "100")
    entry = await _setup(hass)
    await hass.services.async_call(DOMAIN, "record_dip", {"config_entry_id": entry.entry_id, "liters": 500}, blocking=True)
    for value in ("unavailable", "105", "3", "8", "500"):
        await _counter(hass, freezer, value, 6)
    # counted: 100->105 (5 h) and 3->8 after the reset (5 h); 8->500 in 6 h is impossible and ignored
    assert _f(hass, "sensor.demo_tank_oil_in_tank") == pytest.approx(490)


async def test_on_off_mode(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    hass.states.async_set(SWITCH, "off")
    entry = await _setup(hass, burner_source="on_off", burner_entity=SWITCH, initial_rate=2.0)
    await hass.services.async_call(DOMAIN, "record_dip", {"config_entry_id": entry.entry_id, "liters": 800}, blocking=True)
    hass.states.async_set(SWITCH, "on")
    await hass.async_block_till_done()
    freezer.tick(timedelta(minutes=90))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert _f(hass, "sensor.demo_tank_oil_in_tank") == pytest.approx(797, abs=0.05)
    hass.states.async_set(SWITCH, "off")
    await hass.async_block_till_done()
    freezer.tick(timedelta(hours=5))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert _f(hass, "sensor.demo_tank_oil_in_tank") == pytest.approx(797, abs=0.05)
    assert _f(hass, "sensor.demo_tank_burner_hours_since_dip") == pytest.approx(1.5, abs=0.01)


async def test_state_survives_reload(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    hass.states.async_set(COUNTER, "10")
    entry = await _setup(hass)
    await hass.services.async_call(DOMAIN, "record_dip", {"config_entry_id": entry.entry_id, "liters": 700}, blocking=True)
    await _counter(hass, freezer, "15", 8)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert _f(hass, "sensor.demo_tank_oil_in_tank") == pytest.approx(695)
    await _counter(hass, freezer, "20", 8)
    assert _f(hass, "sensor.demo_tank_oil_in_tank") == pytest.approx(690)


async def test_validation_errors(hass: HomeAssistant) -> None:
    hass.states.async_set(COUNTER, "0")
    entry = await _setup(hass)
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "record_dip", {"config_entry_id": entry.entry_id, "dipstick_cm": 101}, blocking=True)
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "record_dip", {"config_entry_id": entry.entry_id, "liters": 5000}, blocking=True)
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "record_dip", {"config_entry_id": entry.entry_id}, blocking=True)
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "record_dip", {"config_entry_id": "nope", "liters": 1}, blocking=True)


async def test_prices_low_and_good_time(hass: HomeAssistant) -> None:
    hass.states.async_set(COUNTER, "0")
    hass.states.async_set("sensor.demo_price_online", "1.12")
    hass.states.async_set("input_number.demo_quote_local_supplier", "0")
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Demo tank",
        data={
            "tank_shape": "rectangular", "height_cm": 100.0, "length_cm": 100.0, "width_cm": 100.0, "reserve_cm": 0,
            "burner_source": "hours_counter", "burner_entity": COUNTER, "initial_rate": 1.0, "calibration_hours": 50.0,
        },
        options={"price_entities": ["sensor.demo_price_online", "input_number.demo_quote_local_supplier"]},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    await hass.services.async_call(DOMAIN, "record_dip", {"config_entry_id": entry.entry_id, "dipstick_cm": 25}, blocking=True)
    assert _f(hass, "sensor.demo_tank_oil_in_tank") == 250
    assert hass.states.get("binary_sensor.demo_tank_oil_low").state == "on"
    best = hass.states.get("sensor.demo_tank_best_price")
    assert float(best.state) == 1.12 and best.attributes["source"] == "sensor.demo_price_online"
    assert hass.states.get("binary_sensor.demo_tank_good_time_to_order").state == "unknown"
    await hass.services.async_call("number", "set_value", {"entity_id": "number.demo_tank_target_price", "value": 1.15}, blocking=True)
    assert hass.states.get("binary_sensor.demo_tank_good_time_to_order").state == "on"
    hass.states.async_set("input_number.demo_quote_local_supplier", "1.05")
    await hass.async_block_till_done()
    assert hass.states.get("sensor.demo_tank_best_price").attributes["source"] == "input_number.demo_quote_local_supplier"
