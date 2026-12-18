"""Core logic: burner hours, level estimate, calibration and daily usage."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import logging
from typing import Any

from homeassistant.const import STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_change,
    async_track_time_interval,
)
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    DAILY_HISTORY_DAYS,
    DEFAULT_LOW_THRESHOLD,
    DEFAULT_ORDER_BELOW_PERCENT,
    DOMAIN,
    MAX_RATE,
    MIN_RATE,
    SOURCE_COUNTER,
    STORAGE_VERSION,
)
from .tank import Tank, calibrated_rate, nozzle_flow

_LOGGER = logging.getLogger(__name__)

SAVE_DELAY = 30
# A counter that reports whole hours can show a step of up to one hour more than the time
# that passed between two observed changes, so allow one full hour on top of the elapsed time.
COUNTER_RESOLUTION_MARGIN_H = 1.0


def signal_update(entry_id: str) -> str:
    """Dispatcher signal for an entry."""
    return f"{DOMAIN}_update_{entry_id}"


@dataclass
class TrackerData:
    """Persistent state of one tank."""

    # Burner hours bookkeeping
    hours_total: float = 0.0  # tracker's own running total of burner hours
    counter_last: float | None = None  # last reading of an hours counter (counter mode)
    counter_last_time: str | None = None  # when that reading was taken
    counter_changed_time: str | None = None  # when the counter value last changed
    on_since: str | None = None  # ISO time the burner switched on (on/off mode)
    # Level anchor: litres at a known moment
    anchor_liters: float | None = None
    anchor_hours: float = 0.0
    used_since_anchor: float = 0.0
    # Calibration anchor: litres at the last dip that started a calibration period
    cal_liters: float | None = None
    cal_hours: float = 0.0
    cal_delivered: float = 0.0
    last_dip: str | None = None
    last_dip_liters: float | None = None
    last_calibration: str | None = None
    # Usage
    rate: float = 1.0
    used_total: float = 0.0
    used_today: float = 0.0
    daily: list[float] = field(default_factory=list)
    today_complete: bool = True  # False on the day tracking started (that day is not a full day)
    # Nozzle
    nozzle_key: str | None = None  # "<gph>@<bar>" of the nozzle the rate belongs to
    last_nozzle_change: str | None = None
    # Settings changed through number entities
    low_threshold: float = DEFAULT_LOW_THRESHOLD
    target_price: float | None = None
    order_below_percent: float = DEFAULT_ORDER_BELOW_PERCENT

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TrackerData:
        """Create from stored data, ignoring unknown keys."""
        known = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**known)


class OilTracker:
    """Tracks one heating oil tank."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry_id: str,
        tank: Tank,
        reserve_cm: float,
        source: str,
        burner_entity: str,
        calibration_hours: float,
        initial_rate: float,
        price_entities: list[str] | None = None,
        nozzle: tuple[float, float] | None = None,
    ) -> None:
        """Initialise the tracker."""
        self.hass = hass
        self.entry_id = entry_id
        self.tank = tank
        self.reserve_liters = tank.volume(reserve_cm) if reserve_cm > 0 else 0.0
        self.source = source
        self.burner_entity = burner_entity
        self.calibration_hours = calibration_hours
        self._initial_rate = initial_rate
        self.price_entities = list(price_entities or [])
        self.nozzle = nozzle  # (rating in US gal/h at 100 psi, pump pressure in bar)
        self.data = TrackerData(rate=initial_rate)
        self._store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry_id}")
        self._unsubs: list[Callable[[], None]] = []

    # ------------------------------------------------------------------ lifecycle
    async def async_load(self) -> None:
        """Load stored state and start listening."""
        stored = await self._store.async_load()
        if stored:
            self.data = TrackerData.from_dict(stored)
            if self.data.on_since:
                # Time up to on_since is already counted (closed on unload or by the last tick).
                # Whether the burner ran while Home Assistant was down is unknown, so that time is
                # not counted; counting restarts from the current burner state.
                self.data.on_since = None
            self._apply_nozzle_setting()
        else:
            self.data = TrackerData(
                rate=self.nozzle_rate or self._initial_rate, today_complete=False, nozzle_key=self._nozzle_key
            )
        self._unsubs.append(
            async_track_state_change_event(self.hass, [self.burner_entity], self._handle_burner)
        )
        if self.price_entities:
            self._unsubs.append(
                async_track_state_change_event(self.hass, self.price_entities, self._handle_price)
            )
        self._unsubs.append(async_track_time_change(self.hass, self._handle_midnight, hour=0, minute=0, second=5))
        if self.source != SOURCE_COUNTER:
            # Keep the estimate moving while the burner runs.
            self._unsubs.append(async_track_time_interval(self.hass, self._handle_tick, timedelta(minutes=1)))
        self._sync_with_burner_state()

    @property
    def _nozzle_key(self) -> str | None:
        return None if self.nozzle is None else f"{self.nozzle[0]:g}@{self.nozzle[1]:g}"

    @property
    def nozzle_rate(self) -> float | None:
        """Rated flow of the nozzle at the set pump pressure, in litres per hour."""
        return None if self.nozzle is None else nozzle_flow(*self.nozzle)

    @property
    def nozzle_deviation(self) -> float | None:
        """Measured consumption compared with the nozzle rating, in percent (after a calibration)."""
        rated = self.nozzle_rate
        if rated is None or self.data.last_calibration is None:
            return None
        if self.data.last_nozzle_change and self.data.last_calibration <= self.data.last_nozzle_change:
            return None
        return (self.data.rate / rated - 1) * 100

    def _apply_nozzle_setting(self) -> None:
        """React to a changed nozzle or pump pressure in the options."""
        key, old = self._nozzle_key, self.data.nozzle_key
        if key == old:
            return
        self.data.nozzle_key = key
        if key is None:
            return  # nozzle removed from the settings: keep the measured rate
        if old is None and self.data.last_calibration is not None:
            return  # nozzle entered for the first time: the measured rate stays the best value
        # A different nozzle burns a different amount: start from its rating and calibrate anew
        # from the next dip on.
        self.data.rate = nozzle_flow(*self.nozzle)
        self.data.cal_liters = None
        self.data.cal_delivered = 0.0
        if old is not None:
            self.data.last_nozzle_change = dt_util.utcnow().isoformat()
        self._save()

    async def async_unload(self) -> None:
        """Stop listening and save."""
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        if self.source != SOURCE_COUNTER and self.data.on_since:
            self._close_running_period(dt_util.utcnow(), keep_running=True)
        await self._store.async_save(self._as_dict())

    def _as_dict(self) -> dict[str, Any]:
        return dict(self.data.__dict__)

    def _save(self) -> None:
        self._store.async_delay_save(self._as_dict, SAVE_DELAY)

    def _notify(self) -> None:
        async_dispatcher_send(self.hass, signal_update(self.entry_id))

    # ------------------------------------------------------------------ burner hours
    @property
    def hours_now(self) -> float:
        """Burner hours including a running on/off period."""
        total = self.data.hours_total
        if self.source != SOURCE_COUNTER and self.data.on_since:
            start = dt_util.parse_datetime(self.data.on_since)
            if start:
                total += max(0.0, (dt_util.utcnow() - start).total_seconds() / 3600)
        return total

    def _add_hours(self, hours: float) -> None:
        if hours <= 0:
            return
        self.data.hours_total += hours
        used = hours * self.data.rate
        self.data.used_total += used
        self.data.used_today += used
        self.data.used_since_anchor += used

    def _close_running_period(self, now: datetime, keep_running: bool) -> None:
        start = dt_util.parse_datetime(self.data.on_since) if self.data.on_since else None
        if start:
            self._add_hours(max(0.0, (now - start).total_seconds() / 3600))
        self.data.on_since = now.isoformat() if keep_running else None

    def _sync_with_burner_state(self) -> None:
        state = self.hass.states.get(self.burner_entity)
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return
        if self.source == SOURCE_COUNTER:
            self._apply_counter(state.state)
        else:
            running = state.state == STATE_ON
            if running and not self.data.on_since:
                self.data.on_since = dt_util.utcnow().isoformat()
            elif not running and self.data.on_since:
                self._close_running_period(dt_util.utcnow(), keep_running=False)
        self._save()
        self._notify()

    def _apply_counter(self, value: str) -> None:
        try:
            reading = float(value)
        except (TypeError, ValueError):
            return
        now = dt_util.utcnow()
        last = self.data.counter_last
        changed = dt_util.parse_datetime(self.data.counter_changed_time or "") or dt_util.parse_datetime(
            self.data.counter_last_time or ""
        )
        self.data.counter_last = reading
        self.data.counter_last_time = now.isoformat()
        if last is None or reading != last:
            self.data.counter_changed_time = now.isoformat()
        if last is None:
            return
        delta = reading - last
        if delta == 0:
            return
        if delta < 0:
            # Counter was reset or replaced: start counting again from the new value.
            _LOGGER.info(
                "Burner hours counter %s went down (%s -> %s); continuing from the new value",
                self.burner_entity, last, reading,
            )
            return
        elapsed = (now - changed).total_seconds() / 3600 if changed else None
        if elapsed is not None and delta > elapsed + COUNTER_RESOLUTION_MARGIN_H:
            # The burner cannot run longer than the time that passed since the counter last moved
            # (plus one counter step for counters that only report whole hours): a glitch or a
            # replaced counter.
            _LOGGER.warning(
                "Ignoring burner hours jump of %.2f h in %.2f h on %s", delta, elapsed, self.burner_entity
            )
            return
        self._add_hours(delta)

    @callback
    def _handle_burner(self, event: Event[EventStateChangedData]) -> None:
        new = event.data["new_state"]
        if new is None or new.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return
        if self.source == SOURCE_COUNTER:
            self._apply_counter(new.state)
        else:
            now = dt_util.utcnow()
            if new.state == STATE_ON and not self.data.on_since:
                self.data.on_since = now.isoformat()
            elif new.state != STATE_ON and self.data.on_since:
                self._close_running_period(now, keep_running=False)
        self._save()
        self._notify()

    @callback
    def _handle_price(self, _event: Event[EventStateChangedData]) -> None:
        self._notify()

    @callback
    def _handle_tick(self, _now: datetime) -> None:
        if self.data.on_since:
            self._close_running_period(dt_util.utcnow(), keep_running=True)
            self._save()
            self._notify()

    @callback
    def _handle_midnight(self, _now: datetime) -> None:
        if self.source != SOURCE_COUNTER and self.data.on_since:
            self._close_running_period(dt_util.utcnow(), keep_running=True)
        if self.data.today_complete:
            self.data.daily = ([*self.data.daily, round(self.data.used_today, 2)])[-DAILY_HISTORY_DAYS:]
        self.data.today_complete = True
        self.data.used_today = 0.0
        self._save()
        self._notify()

    # ------------------------------------------------------------------ level
    def _sync_running(self) -> None:
        if self.source != SOURCE_COUNTER and self.data.on_since:
            self._close_running_period(dt_util.utcnow(), keep_running=True)

    @property
    def level(self) -> float | None:
        """Estimated litres in the tank, or None before the first dip."""
        if self.data.anchor_liters is None:
            return None
        running = 0.0
        if self.source != SOURCE_COUNTER and self.data.on_since:
            running = (self.hours_now - self.data.hours_total) * self.data.rate
        est = self.data.anchor_liters - self.data.used_since_anchor - running
        return min(max(est, 0.0), self.tank.capacity)

    @property
    def usable(self) -> float | None:
        """Litres above the reserve that the burner can no longer reach."""
        lvl = self.level
        return None if lvl is None else max(0.0, lvl - self.reserve_liters)

    @property
    def percent(self) -> float | None:
        """Fill level in percent of the geometric capacity."""
        lvl = self.level
        return None if lvl is None else lvl / self.tank.capacity * 100

    @property
    def hours_since_calibration(self) -> float | None:
        """Burner hours since the dip that started the calibration baseline."""
        if self.data.cal_liters is None:
            return None
        return max(0.0, self.hours_now - self.data.cal_hours)

    @property
    def hours_since_dip(self) -> float | None:
        """Burner hours since the last dip."""
        if self.data.anchor_liters is None:
            return None
        return max(0.0, self.hours_now - self.data.anchor_hours)

    @property
    def dip_due(self) -> bool:
        """True when enough burner hours have passed since the last dip for a new one."""
        hrs = self.hours_since_dip
        return hrs is not None and hrs >= self.calibration_hours

    @property
    def average_daily_use(self) -> float | None:
        """Average litres per day over the stored complete days."""
        if not self.data.daily:
            return None
        return sum(self.data.daily) / len(self.data.daily)

    @property
    def days_remaining(self) -> float | None:
        """Days until the usable oil runs out at the average daily use."""
        avg, usable = self.average_daily_use, self.usable
        if avg is None or usable is None or avg <= 0:
            return None
        return usable / avg

    # ------------------------------------------------------------------ prices
    @property
    def prices(self) -> dict[str, float]:
        """Valid prices per source entity (positive numbers only)."""
        out: dict[str, float] = {}
        for entity_id in self.price_entities:
            state = self.hass.states.get(entity_id)
            if state is None:
                continue
            try:
                value = float(state.state)
            except (TypeError, ValueError):
                continue
            if value > 0:
                out[entity_id] = value
        return out

    @property
    def best_price(self) -> tuple[float, str] | None:
        """Lowest current price and its source entity."""
        prices = self.prices
        if not prices:
            return None
        entity_id = min(prices, key=prices.__getitem__)
        return prices[entity_id], entity_id

    @property
    def good_time_to_order(self) -> bool | None:
        """Best price at or below the target while the tank has room."""
        best, pct = self.best_price, self.percent
        if best is None or pct is None or self.data.target_price is None:
            return None
        return best[0] <= self.data.target_price and pct <= self.data.order_below_percent

    @property
    def low(self) -> bool | None:
        """Usable oil at or below the low threshold."""
        usable = self.usable
        return None if usable is None else usable <= self.data.low_threshold

    def set_setting(self, key: str, value: float | None) -> None:
        """Change a stored setting (number entities)."""
        setattr(self.data, key, value)
        self._save()
        self._notify()

    # ------------------------------------------------------------------ actions
    def set_rate(self, rate: float) -> None:
        """Set litres per burner hour (manual adjustment)."""
        self._sync_running()
        self.data.rate = rate
        self._save()
        self._notify()

    def record_level(
        self, liters: float, delivered: float = 0.0, restart_calibration: bool = False
    ) -> dict[str, Any]:
        """Record a measured level (from a dipstick or a gauge).

        The consumption per burner hour is calculated over the whole calibration baseline: from
        the dip that started it, through every delivery, to this dip. A nozzle burns a fixed
        amount per hour, so a long baseline makes reading errors of the dipstick count less and
        less. The baseline restarts only when asked (after a burner service or nozzle change)
        or when the readings do not add up (for example a delivery that was not recorded).
        """
        self._sync_running()
        now = dt_util.utcnow()
        hours = self.hours_now
        result: dict[str, Any] = {"liters": round(liters, 1), "calibrated": False, "rate": round(self.data.rate, 3)}

        if restart_calibration:
            self._start_calibration(liters, hours)
            result["reason"] = "calibration_restarted"
        elif self.data.cal_liters is not None:
            cal_delivered = self.data.cal_delivered + delivered
            period_hours = hours - self.data.cal_hours
            result["baseline_hours"] = round(period_hours, 2)
            result["baseline_liters_used"] = round(self.data.cal_liters + cal_delivered - liters, 1)
            # Deliveries passed with this dip count for the baseline either way.
            self.data.cal_delivered = cal_delivered
            if period_hours >= self.calibration_hours:
                new_rate = calibrated_rate(self.data.cal_liters, cal_delivered, liters, period_hours)
                if new_rate is not None and MIN_RATE <= new_rate <= MAX_RATE:
                    result["previous_rate"] = round(self.data.rate, 3)
                    self.data.rate = new_rate
                    self.data.last_calibration = now.isoformat()
                    result["calibrated"] = True
                    result["rate"] = round(new_rate, 3)
                    # Keep the baseline: the next dip refines the rate over an even longer period.
                else:
                    result["reason"] = "implausible_rate"
                    self._start_calibration(liters, hours)
            else:
                # Too few burner hours: keep the baseline running.
                result["reason"] = "too_few_burner_hours"
        else:
            self._start_calibration(liters, hours)
            result["reason"] = "first_dip"

        self.data.anchor_liters = liters
        self.data.anchor_hours = hours
        self.data.used_since_anchor = 0.0
        self.data.last_dip = now.isoformat()
        self.data.last_dip_liters = liters
        self._save()
        self._notify()
        return result

    def _start_calibration(self, liters: float, hours: float) -> None:
        self.data.cal_liters = liters
        self.data.cal_hours = hours
        self.data.cal_delivered = 0.0

    def record_delivery(self, liters: float) -> float | None:
        """Add a delivery without a dip. Returns the new level estimate."""
        self._sync_running()
        if self.data.anchor_liters is not None:
            self.data.anchor_liters += liters
        if self.data.cal_liters is not None:
            self.data.cal_delivered += liters
        self._save()
        self._notify()
        return self.level
