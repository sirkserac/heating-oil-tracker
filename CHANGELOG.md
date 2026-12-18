# Changelog

## 1.0.0 – 2026-12-18

First release.

- Tank level from burner hours: horizontal cylinder, vertical cylinder or rectangular tank.
- Burner data from an hours counter (whole-hour counters supported) or from an on/off entity.
- Self-calibrating consumption per burner hour over a growing baseline of dipstick readings.
- Starting value from the nozzle size and pump pressure; a nozzle change restarts calibration.
- Deliveries, usable oil above the suction pipe, average daily use and days remaining.
- Optional price sources with best price, target price and a "good time to order" signal.
- Services `record_dip` and `record_delivery` with responses and events.
- English, Dutch, French and German.
