# How exact is it?

Heating Oil Tracker estimates the oil in your tank from two things: the burner hours since the
last dipstick reading and the oil the burner uses per hour. This page explains the formulas, how
they are tested and what limits the accuracy in practice.

## The formulas

**Volume from a dipstick reading** (all inner dimensions in cm, 1 L = 1000 cm³):

| Tank | Volume at oil depth *h* |
|---|---|
| Horizontal cylinder, radius *r*, length *L* | *L* · ( *r*² · acos((*r* − *h*)/*r*) − (*r* − *h*) · √(2*rh* − *h*²) ) |
| Vertical cylinder, radius *r* | π · *r*² · *h* |
| Rectangular, length *L*, width *W* | *L* · *W* · *h* |

The horizontal formula assumes flat ends. For a tank with elliptical (domed) ends, enter the
length of the straight part plus two thirds of the depth of each dome. That is exact when the
tank is full and when it is half full; in between it is off by up to about 7 L per dome for a
tank of 110 cm diameter (checked by numerical integration).

**Rated nozzle flow** (nozzles are rated in US gallons per hour at 100 psi = 6.895 bar; the flow
rises with the square root of the pump pressure):

  litres per hour = rating × 3.785 × √(pump pressure in bar ÷ 6.895)

A 0.50 nozzle on a pump set to 10 bar gives 2.28 L/h.

**Consumption per burner hour** (calibration):

  rate = (litres at the first dip + litres delivered since − litres now) ÷ burner hours since the first dip

**Level between dips**:

  level = litres at the last dip (+ deliveries) − burner hours since that dip × rate

## Why the calibration uses all dips

A dipstick is read to about half a centimetre. In a lying tank of 110 cm × 240 cm, one centimetre
around half full holds about 26 litres, so a single reading can be 13 L off. Over 50 burner hours
the burner uses only around 70 L, so a rate taken from two readings 50 hours apart can easily be
30 % wrong.

A nozzle burns a fixed amount per hour: it only changes when the nozzle, the pump pressure or the
oil changes. So the rate is calculated over the whole period since the first dip, through every
delivery. The reading error stays the same size while the period grows, and the rate gets more
exact with every dip. After a burner service or a nozzle change, start a new calibration (change
the nozzle in the settings, or pass `restart_calibration: true` with a dip).

If a dip shows more oil than is possible (for example after a delivery that was not recorded),
the calibration restarts from that dip and the rate is left unchanged.

## What still limits the accuracy

- **Dipstick readings**: read at the same spot, to half a centimetre, after the oil has settled
  for an hour following a delivery. The error spreads over the whole calibration period.
- **Counter step**: an hours counter in whole hours can be up to one hour off at each end of the
  calibration period. Over a season of 500 burner hours that is 0.2 %.
- **Deliveries**: use the amount on the delivery note.
- **Home Assistant downtime**: an hours counter keeps counting while Home Assistant is down, so
  nothing is lost. With an on/off entity, the burner time while Home Assistant is down is unknown
  and not counted; the next dip corrects the level.

## How it is tested

The test suite (`tests/test_accuracy.py`) checks:

- the horizontal-cylinder formula against a second, independent closed formula and against
  numerical integration, for random tanks and depths, plus values worked out by hand;
- symmetry, monotony and the slope (surface area) of the volume curve;
- the nozzle formula against published nozzle tables;
- simulated heating seasons of 45 days, minute by minute, with deliveries and dips, for an on/off
  entity (exact to a millionth of a litre), a counter in 0.01 h steps and a counter in whole hours;
- restarts, glitches and resets of the counter, nozzle changes and unrecorded deliveries.

Every random check runs with six seeds. Set `HOT_SEED_BASE` to run the same checks on other
random cases:

```bash
pip install -r requirements_test.txt
pytest
HOT_SEED_BASE=100 pytest
```
