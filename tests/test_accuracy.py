"""Accuracy tests.

The formulas are checked against independent calculations (a second closed formula and
numerical integration), against values worked out by hand, and in simulated heating seasons
where the true amount of oil is known at every minute.
"""

from __future__ import annotations

from datetime import timedelta
import math
import os
import random

from freezegun.api import FrozenDateTimeFactory
import numpy as np
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.core import HomeAssistant

from custom_components.heating_oil_tracker.const import (
    DOMAIN,
    SHAPE_HORIZONTAL,
    SHAPE_RECTANGULAR,
    SHAPE_VERTICAL,
)
from custom_components.heating_oil_tracker.tank import Tank, calibrated_rate

# Six seeds per run; set HOT_SEED_BASE to run the same checks on other random cases.
SEEDS = [int(os.environ.get("HOT_SEED_BASE", "0")) + i for i in range(1, 7)]
COUNTER = "sensor.demo_boiler_burner_hours"
SWITCH = "binary_sensor.demo_burner_running"


# --------------------------------------------------------------------------- geometry
def _segment_theta(r: float, h: float) -> float:
    """Second, independent formula: A = r²/2 · (θ − sin θ) with θ = 2·acos((r − h)/r)."""
    theta = 2 * math.acos((r - h) / r)
    return r * r / 2 * (theta - math.sin(theta))


def _segment_numeric(r: float, h: float, n: int = 400_000) -> float:
    """Numerical integration of the liquid surface width over the depth (midpoint rule)."""
    dy = h / n
    y = (np.arange(n) + 0.5) * dy  # height above the bottom
    width = 2 * np.sqrt(np.clip(r * r - (r - y) ** 2, 0, None))
    return float(width.sum() * dy)


def test_horizontal_by_hand() -> None:
    """Worked out by hand: r = 50 cm, L = 200 cm, oil 25 cm deep (a quarter of the diameter)."""
    tank = Tank(SHAPE_HORIZONTAL, diameter=100, length=200)
    # acos(0.5) = π/3; √(2·50·25 − 25²) = √1875
    expected = (2500 * math.pi / 3 - 25 * math.sqrt(1875)) * 200 / 1000
    assert tank.volume(25) == pytest.approx(expected, abs=1e-9)
    assert tank.volume(25) == pytest.approx(307.092, abs=0.001)
    assert tank.volume(50) == pytest.approx(math.pi * 50 * 50 * 200 / 2000, abs=1e-9)  # half full
    assert tank.capacity == pytest.approx(math.pi * 50 * 50 * 200 / 1000, abs=1e-9)  # 1570.796 L
    assert tank.volume(0) == 0


@pytest.mark.parametrize("seed", SEEDS)
def test_horizontal_matches_independent_methods(seed: int) -> None:
    rng = random.Random(seed)
    for _ in range(40):
        d, length = rng.uniform(40, 300), rng.uniform(80, 600)
        tank = Tank(SHAPE_HORIZONTAL, diameter=d, length=length)
        r = d / 2
        for h in [rng.uniform(0, d) for _ in range(5)] + [0.1, r, d - 0.1]:
            ours = tank.volume(h)
            assert ours == pytest.approx(_segment_theta(r, h) * length / 1000, rel=1e-12, abs=1e-9)
            assert ours == pytest.approx(_segment_numeric(r, h) * length / 1000, rel=1e-6, abs=1e-6)


@pytest.mark.parametrize("seed", SEEDS)
def test_horizontal_properties(seed: int) -> None:
    rng = random.Random(seed)
    d, length = rng.uniform(40, 300), rng.uniform(80, 600)
    tank = Tank(SHAPE_HORIZONTAL, diameter=d, length=length)
    r, cap = d / 2, tank.capacity
    depths = sorted(rng.uniform(0, d) for _ in range(500))
    volumes = [tank.volume(h) for h in depths]
    # Never decreasing
    assert all(b >= a for a, b in zip(volumes, volumes[1:]))
    for h in depths[::25]:
        # Mirror symmetry: oil at depth h plus air at depth h fills the tank
        assert tank.volume(h) + tank.volume(d - h) == pytest.approx(cap, abs=1e-9)
        # Slope = surface area: dV/dh = L · 2√(2rh − h²)
        if 0.5 < h < d - 0.5:
            eps = 1e-4
            slope = (tank.volume(h + eps) - tank.volume(h - eps)) / (2 * eps)
            assert slope == pytest.approx(length * 2 * math.sqrt(2 * r * h - h * h) / 1000, rel=1e-6)
    # Readings outside the tank are clamped
    assert tank.volume(-5) == 0 and tank.volume(d + 5) == pytest.approx(cap)


@pytest.mark.parametrize("seed", SEEDS)
def test_vertical_and_rectangular(seed: int) -> None:
    rng = random.Random(seed)
    d, height = rng.uniform(40, 250), rng.uniform(80, 300)
    vertical = Tank(SHAPE_VERTICAL, diameter=d, height=height)
    length, width = rng.uniform(50, 300), rng.uniform(40, 200)
    box = Tank(SHAPE_RECTANGULAR, height=height, length=length, width=width)
    for h in [rng.uniform(0, height) for _ in range(50)]:
        assert vertical.volume(h) == pytest.approx(math.pi * (d / 2) ** 2 * h / 1000, rel=1e-12)
        assert box.volume(h) == pytest.approx(length * width * h / 1000, rel=1e-12)
    # Known values: a 100 × 100 × 100 cm box holds exactly 1000 L; a vertical Ø 100 cm,
    # 100 cm high cylinder holds 785.398 L
    assert Tank(SHAPE_RECTANGULAR, height=100, length=100, width=100).capacity == pytest.approx(1000)
    assert Tank(SHAPE_VERTICAL, diameter=100, height=100).capacity == pytest.approx(785.398, abs=0.001)


def test_calibrated_rate_formula() -> None:
    # 1000 L, 1500 L delivered, 1300 L now, 800 burner hours: used 1200 L => 1.5 L/h
    assert calibrated_rate(1000, 1500, 1300, 800) == pytest.approx(1.5)
    assert calibrated_rate(1000, 0, 1000, 10) is None  # nothing used
    assert calibrated_rate(1000, 0, 1100, 10) is None  # more oil than possible
    assert calibrated_rate(1000, 0, 900, 0) is None  # no burner hours


@pytest.mark.parametrize("seed", SEEDS)
def test_dipstick_error_shrinks_with_baseline(seed: int) -> None:
    """With reading errors of up to ±0.5 cm, the rate over the whole baseline gets more exact
    with every dip, while a rate from the last period only stays just as rough."""
    rng = random.Random(seed)
    tank = Tank(SHAPE_HORIZONTAL, diameter=110, length=240)
    true_rate = rng.uniform(0.9, 2.4)
    liters, hours = tank.volume(90), 0.0
    start_read = tank.volume(rng.uniform(-0.5, 0.5) + _depth_for(tank, liters))
    worst_last_period = 0.0
    prev_read, prev_hours = start_read, 0.0
    delivered_total = 0.0
    for dip in range(1, 13):  # a dip every 50 burner hours
        hours += 50
        liters -= 50 * true_rate
        if liters < 400:  # delivery, recorded exactly (delivery note)
            liters += 1200
            delivered_total += 1200
            delivered_since_prev = 1200
        else:
            delivered_since_prev = 0
        read = tank.volume(_depth_for(tank, liters) + rng.uniform(-0.5, 0.5))
        last_period = calibrated_rate(prev_read, delivered_since_prev, read, hours - prev_hours)
        worst_last_period = max(worst_last_period, abs(last_period - true_rate) / true_rate)
        baseline = calibrated_rate(start_read, delivered_total, read, hours)
        prev_read, prev_hours = read, hours
    baseline_error = abs(baseline - true_rate) / true_rate
    # Two readings of at most 0.5 cm in a tank of up to 26.4 L/cm, over 600 h
    assert baseline_error <= 2 * 0.5 * 26.4 / (600 * true_rate) + 1e-9
    assert baseline_error < 0.045
    assert baseline_error <= worst_last_period


def _depth_for(tank: Tank, liters: float) -> float:
    """Invert the volume by bisection (only used to make readings in the tests)."""
    lo, hi = 0.0, tank.max_depth
    for _ in range(100):
        mid = (lo + hi) / 2
        if tank.volume(mid) < liters:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


# --------------------------------------------------------------------------- simulated seasons
async def _setup(hass: HomeAssistant, **data) -> MockConfigEntry:
    base = {
        "tank_shape": "horizontal_cylinder",
        "diameter_cm": 110.0,
        "length_cm": 240.0,
        "reserve_cm": 6.0,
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


def _burner_plan(rng: random.Random, days: int) -> list[bool]:
    """Minute-by-minute burner state: runs of 4–40 min, pauses of 8–150 min."""
    plan: list[bool] = []
    on = False
    while len(plan) < days * 1440:
        plan += [on] * (rng.randint(4, 40) if on else rng.randint(8, 150))
        on = not on
    return plan[: days * 1440]


async def _season(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    seed: int,
    *,
    source: str,
    resolution: float = 0.01,
    poll_minutes: int = 5,
) -> dict:
    """Run 45 simulated days and compare the tracker with the true tank at every dip."""
    rng = random.Random(seed)
    true_rate = rng.uniform(0.9, 2.4)
    plan = _burner_plan(rng, 45)
    true_hours = 1234.0 + rng.random()
    true_liters = 1500.0

    if source == "hours_counter":
        hass.states.async_set(COUNTER, f"{math.floor(true_hours / resolution) * resolution:.4f}")
        entry = await _setup(hass)
    else:
        hass.states.async_set(SWITCH, "off")
        entry = await _setup(hass, burner_source="on_off", burner_entity=SWITCH)
    tracker = entry.runtime_data

    async def dip(**extra: object) -> dict:
        return await hass.services.async_call(
            DOMAIN, "record_dip", {"config_entry_id": entry.entry_id, "liters": true_liters, **extra},
            blocking=True, return_response=True,
        )

    await dip()
    dips = {10 * 1440, 22 * 1440, 33 * 1440, 45 * 1440 - 1}
    delivery_at = 27 * 1440 + 600
    errors, rates = [], []
    prev_state = False
    for minute, running in enumerate(plan):
        # The burner state of this minute is set at its start, then the minute passes.
        if source == "on_off" and running != prev_state:
            hass.states.async_set(SWITCH, "on" if running else "off")
            await hass.async_block_till_done()
        prev_state = running
        freezer.tick(timedelta(minutes=1))
        if running:
            true_hours += 1 / 60
            true_liters -= true_rate / 60
        if source == "hours_counter" and minute % poll_minutes == 0:
            value = math.floor(true_hours / resolution + 1e-9) * resolution
            hass.states.async_set(COUNTER, f"{value:.4f}")
            await hass.async_block_till_done()
        if minute == delivery_at:
            # Fill up to 90 % (a delivery note gives the exact amount)
            amount = round(0.9 * tracker.tank.capacity - true_liters)
            true_liters += amount
            await hass.services.async_call(
                DOMAIN, "record_delivery", {"config_entry_id": entry.entry_id, "liters": amount}, blocking=True
            )
        if minute in dips:
            if source == "hours_counter":  # read the counter right before the dip, as a user would
                value = math.floor(true_hours / resolution + 1e-9) * resolution
                hass.states.async_set(COUNTER, f"{value:.4f}")
                await hass.async_block_till_done()
            if tracker.data.last_calibration is not None:  # only compare once calibrated
                errors.append(tracker.level - true_liters)
            resp = await dip()
            if resp["calibrated"]:
                rates.append(resp["rate"])
    return {"true_rate": true_rate, "errors": errors, "rates": rates, "final_rate": tracker.data.rate}


@pytest.mark.parametrize("seed", SEEDS)
async def test_season_on_off_is_exact(hass: HomeAssistant, freezer: FrozenDateTimeFactory, seed: int) -> None:
    """With an on/off signal the burner time is known to the second: after the first
    calibration, estimate and true level are the same."""
    res = await _season(hass, freezer, seed, source="on_off")
    assert res["final_rate"] == pytest.approx(res["true_rate"], rel=1e-9)
    assert res["errors"], "never calibrated"
    for err in res["errors"]:
        assert abs(err) < 1e-6


@pytest.mark.parametrize("seed", SEEDS)
async def test_season_fine_counter(hass: HomeAssistant, freezer: FrozenDateTimeFactory, seed: int) -> None:
    """Counter in 0.01 h steps, read every 5 minutes."""
    res = await _season(hass, freezer, seed, source="hours_counter", resolution=0.01)
    assert res["final_rate"] == pytest.approx(res["true_rate"], rel=0.001)
    # The counter step (0.01 h) at the start and the end is all that can differ
    assert res["errors"], "never calibrated"
    for err in res["errors"]:
        assert abs(err) < 0.1


@pytest.mark.parametrize("seed", SEEDS)
async def test_season_whole_hour_counter(hass: HomeAssistant, freezer: FrozenDateTimeFactory, seed: int) -> None:
    """Counter in whole hours, read every 10 minutes: no hour may be lost, and the only error
    left is the counter step itself (at most 1 h of burning at the start and the end of the baseline)."""
    res = await _season(hass, freezer, seed, source="hours_counter", resolution=1.0, poll_minutes=10)
    rate = res["true_rate"]
    # The first calibration has a baseline of at least 50 h: at most 1 h counter step at each end
    assert res["rates"], "no calibration happened"
    assert abs(res["final_rate"] - rate) / rate < 0.02
    assert res["errors"], "never calibrated"
    for err in res["errors"]:
        assert abs(err) < 2.5 * rate + 0.02 * 400


async def test_on_off_restart_does_not_count_downtime(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    hass.states.async_set(SWITCH, "off")
    entry = await _setup(hass, burner_source="on_off", burner_entity=SWITCH)
    await hass.services.async_call(DOMAIN, "record_dip", {"config_entry_id": entry.entry_id, "liters": 1000}, blocking=True)
    hass.states.async_set(SWITCH, "on")
    await hass.async_block_till_done()
    freezer.tick(timedelta(minutes=30))
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    freezer.tick(timedelta(hours=3))  # Home Assistant was down; burner state unknown
    hass.states.async_set(SWITCH, "off")
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data.data.hours_total == pytest.approx(0.5)
    assert entry.runtime_data.level == pytest.approx(999.5)


async def test_first_partial_day_is_not_averaged(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    hass.states.async_set(COUNTER, "100")
    entry = await _setup(hass)
    tracker = entry.runtime_data
    assert tracker.data.today_complete is False
    tracker._handle_midnight(None)
    assert tracker.data.daily == []
    tracker.data.used_today = 12.5
    tracker._handle_midnight(None)
    assert tracker.data.daily == [12.5]


# --------------------------------------------------------------------------- nozzle
from custom_components.heating_oil_tracker.tank import nozzle_flow  # noqa: E402

GAL = 3.785411784


@pytest.mark.parametrize(
    ("gph", "psi", "expected_gph"),
    [
        # Published tables (Wayne burner manual table 8, NORA Silver chapter 5), rounded to 0.01 gph
        (0.50, 120, 0.55), (0.50, 145, 0.60), (0.60, 145, 0.72), (1.00, 120, 1.10),
        (1.00, 145, 1.20), (1.00, 150, 1.23), (1.00, 200, 1.41), (0.50, 1200, 1.73),
    ],
)
def test_nozzle_matches_published_tables(gph: float, psi: float, expected_gph: float) -> None:
    bar = psi * 0.0689475729317831  # 1 psi in bar
    assert nozzle_flow(gph, bar) / GAL == pytest.approx(expected_gph, abs=0.006)


def test_nozzle_exact_values() -> None:
    # At its rating pressure a nozzle gives exactly its rating
    assert nozzle_flow(1.0, 6.894757293168361) == pytest.approx(GAL, rel=1e-12)
    # 0.50 gph at 10 bar: 0.5 × 3.785411784 × √(10 / 6.894757293) = 2.2795 L/h
    assert nozzle_flow(0.5, 10) == pytest.approx(0.5 * GAL * math.sqrt(10 / 6.894757293168361), rel=1e-12)
    assert nozzle_flow(0.5, 10) == pytest.approx(2.2795, abs=0.0001)
    # Four times the pressure doubles the flow
    assert nozzle_flow(0.65, 28) == pytest.approx(2 * nozzle_flow(0.65, 7), rel=1e-12)
    with pytest.raises(ValueError):
        nozzle_flow(0, 10)


async def test_nozzle_sets_start_rate_and_change_restarts_calibration(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    hass.states.async_set(COUNTER, "0")
    entry = await _setup(hass, nozzle_gph=0.5, pump_pressure_bar=10.0)
    tracker = entry.runtime_data
    assert tracker.data.rate == pytest.approx(nozzle_flow(0.5, 10))
    assert float(hass.states.get("sensor.demo_tank_rated_nozzle_flow").state) == pytest.approx(2.28, abs=0.005)

    async def dip(liters: float) -> dict:
        return await hass.services.async_call(
            DOMAIN, "record_dip", {"config_entry_id": entry.entry_id, "liters": liters}, blocking=True, return_response=True
        )

    await dip(1800)
    freezer.tick(timedelta(days=5))
    hass.states.async_set(COUNTER, "60")
    await hass.async_block_till_done()
    resp = await dip(1800 - 60 * 2.4)  # measured 2.4 L/h: 5.3 % above the rating
    assert resp["calibrated"]
    attrs = hass.states.get("sensor.demo_tank_rated_nozzle_flow").attributes
    assert attrs["deviation_percent"] == pytest.approx((2.4 / nozzle_flow(0.5, 10) - 1) * 100, abs=0.05)

    # Unrelated option change: the measured rate stays
    hass.config_entries.async_update_entry(entry, options={**entry.data, "calibration_hours": 60.0})
    await hass.async_block_till_done()
    tracker = entry.runtime_data
    assert tracker.data.rate == pytest.approx(2.4)

    # The service technician fits a 0.60 nozzle: start from its rating, baseline starts at the next dip
    hass.config_entries.async_update_entry(entry, options={**entry.options, "nozzle_gph": 0.6})
    await hass.async_block_till_done()
    tracker = entry.runtime_data
    assert tracker.data.rate == pytest.approx(nozzle_flow(0.6, 10))
    assert tracker.data.cal_liters is None and tracker.data.last_nozzle_change is not None
    assert hass.states.get("sensor.demo_tank_rated_nozzle_flow").attributes["deviation_percent"] is None
    level_before = tracker.level
    resp = await dip(level_before)
    assert resp["reason"] == "first_dip"
    freezer.tick(timedelta(days=5))
    hass.states.async_set(COUNTER, "120")
    await hass.async_block_till_done()
    resp = await dip(level_before - 60 * 2.8)
    assert resp["calibrated"] and resp["rate"] == pytest.approx(2.8)

    # Nozzle removed from the settings: sensor disappears, measured rate stays
    hass.config_entries.async_update_entry(entry, options={**entry.options, "nozzle_gph": None})
    await hass.async_block_till_done()
    assert entry.runtime_data.nozzle is None
    assert entry.runtime_data.data.rate == pytest.approx(2.8)


async def test_nozzle_added_later_keeps_measured_rate(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    hass.states.async_set(COUNTER, "0")
    entry = await _setup(hass)
    await hass.services.async_call(DOMAIN, "record_dip", {"config_entry_id": entry.entry_id, "liters": 1800}, blocking=True)
    freezer.tick(timedelta(days=5))
    hass.states.async_set(COUNTER, "60")
    await hass.async_block_till_done()
    await hass.services.async_call(DOMAIN, "record_dip", {"config_entry_id": entry.entry_id, "liters": 1680}, blocking=True)
    assert entry.runtime_data.data.rate == pytest.approx(2.0)
    hass.config_entries.async_update_entry(entry, options={**entry.data, "nozzle_gph": 0.5, "pump_pressure_bar": 10.0})
    await hass.async_block_till_done()
    assert entry.runtime_data.data.rate == pytest.approx(2.0)
    assert entry.runtime_data.data.cal_liters == pytest.approx(1800)
