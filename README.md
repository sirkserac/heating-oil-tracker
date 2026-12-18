# Heating Oil Tracker

**Know how much heating oil is in your tank, without a sensor in the tank.**

Heating Oil Tracker is a Home Assistant integration that calculates the oil in your tank from
the burner hours of your boiler and an occasional dipstick reading. It learns how much your
burner really uses per hour, tells you when the oil runs low, and when it is a good time to order.

*Created by KC•NOVA*

![Example dashboard](docs/images/dashboard.png)

## Features

- **No tank sensor needed**: uses a burner hours counter from your boiler, or any entity that is
  on while the burner runs.
- **Horizontal, vertical or rectangular tanks**, from their inner dimensions.
- **Self-calibrating**: every dipstick reading refines the consumption per burner hour over all
  readings since the start, so it gets more exact over time.
- **Nozzle aware**: enter the nozzle size and pump pressure for a good starting value. Change the
  nozzle in the settings after a service and calibration starts anew. The measured consumption is
  compared with the nozzle rating, which shows a worn nozzle or a changed pump pressure.
- **Deliveries**, usable oil above the suction pipe, average daily use and days remaining.
- **Prices** (optional): combine price sensors and quotes you type in, get the best price and a
  "good time to order" signal based on a target price and the fill level.
- Runs locally, no cloud, no external requests.
- English, Dutch, French and German.

## Installation

**Marketplace (Home Assistant 2026.11 and later) or HACS**

1. Open **Settings → Marketplace** (or HACS on older versions).
2. Add this repository as a custom repository:
   `https://github.com/sirkserac/heating-oil-tracker`, type **Integration**.
3. Install **Heating Oil Tracker** and restart Home Assistant.

**By hand**

Copy `custom_components/heating_oil_tracker` to the `custom_components` folder of your
Home Assistant configuration and restart Home Assistant.

## Setup

Go to **Settings → Devices & services → Add integration** and choose **Heating Oil Tracker**.

1. **Name and shape** of the tank.
2. **Inner dimensions** in cm, and the height of the suction pipe above the bottom (oil below it
   cannot be used).
3. **Burner**: the hours counter or on/off entity, the nozzle size and pump pressure (both on the
   service report), and optionally the current dipstick reading.

![Setup: burner step](docs/images/setup-burner.png)

Everything except the tank shape can be changed later with **Configure**.

## Entities

![Device page](docs/images/device.png)

| Entity | What it shows |
|---|---|
| Oil in tank | Estimated litres in the tank |
| Usable oil | Litres above the suction pipe |
| Fill level | Percentage of the capacity |
| Days remaining | Usable oil divided by the average daily use |
| Average daily use | Average over the last 14 full days |
| Oil used | Total used since setup, kept in the long-term statistics |
| Burner hours since dip | Burner hours since the last dipstick reading |
| Last dip | When the last reading was recorded |
| Dip due | On when enough burner hours have passed for a new reading |
| Oil low | On when the usable oil is at or below the low threshold |
| Consumption per burner hour | The calibrated consumption; you can also set it by hand |
| Low threshold | Litres at which *Oil low* turns on |
| Rated nozzle flow | The nozzle rating at your pump pressure, with the deviation of the measured consumption |
| Best price, Good time to order, Target price, Order only below fill level | Only when price sources are set |
| Capacity, Last calibration | Diagnostics |

## Recording a dip or a delivery

Use **Developer tools → Actions**, a script, or a button on your dashboard.

```yaml
action: heating_oil_tracker.record_dip
data:
  config_entry_id: <your tank>   # pick it from the list in the UI
  dipstick_cm: 48.5              # or: liters: 1180
```

```yaml
action: heating_oil_tracker.record_delivery
data:
  config_entry_id: <your tank>
  liters: 1500                   # from the delivery note
```

`record_dip` also accepts `delivered_liters` (a delivery you did not record separately) and
`restart_calibration: true` (after a burner service). Both actions return the result, for
example the new consumption per burner hour, and fire the events
`heating_oil_tracker_dip_recorded` and `heating_oil_tracker_delivery_recorded`.

**Tips for a good reading**: read at the same spot every time, to half a centimetre, and wait
an hour after a delivery so the oil can settle.

## Examples

- [Example dashboard](examples/dashboard.yaml) (the one in the screenshot)
- [Example automations](examples/automations.yaml): dip reminder, running low, good time to order

## Accuracy

The formulas are tested against independent calculations, published nozzle tables and
simulated heating seasons. See [How exact is it?](docs/accuracy.md) for the formulas, what limits
the accuracy in practice and how to run the tests.

## Privacy

All calculations run in Home Assistant. The integration makes no network requests and stores
its state in Home Assistant's own storage.

## License

MIT © 2026 KC•NOVA. See [LICENSE](LICENSE).

---

*Created by KC•NOVA*
