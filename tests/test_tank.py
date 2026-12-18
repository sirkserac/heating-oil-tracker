"""Geometry and calibration maths."""

import math

import pytest

from custom_components.heating_oil_tracker.tank import Tank, calibrated_rate


def test_horizontal_cylinder_full_half_empty():
    tank = Tank("horizontal_cylinder", diameter=100, length=200)
    full = math.pi * 50 * 50 * 200 / 1000
    assert tank.capacity == pytest.approx(full)
    assert tank.volume(50) == pytest.approx(full / 2)
    assert tank.volume(0) == 0
    assert tank.volume(500) == pytest.approx(full)  # clamped


def test_horizontal_cylinder_segment_is_symmetric():
    tank = Tank("horizontal_cylinder", diameter=120, length=250)
    assert tank.volume(20) + tank.volume(100) == pytest.approx(tank.capacity)


def test_vertical_and_rectangular():
    assert Tank("vertical_cylinder", diameter=100, height=150).volume(30) == pytest.approx(math.pi * 2500 * 30 / 1000)
    assert Tank("rectangular", height=100, length=200, width=80).capacity == pytest.approx(1600)


@pytest.mark.parametrize(
    "kwargs", [{"shape": "horizontal_cylinder", "diameter": 0, "length": 10}, {"shape": "sphere"}]
)
def test_invalid_tank(kwargs):
    with pytest.raises(ValueError):
        Tank(**kwargs)


def test_calibrated_rate():
    assert calibrated_rate(1000, 0, 940, 50) == pytest.approx(1.2)
    assert calibrated_rate(200, 1500, 1640, 50) == pytest.approx(1.2)
    assert calibrated_rate(1000, 0, 1000, 50) is None
    assert calibrated_rate(1000, 0, 900, 0) is None
