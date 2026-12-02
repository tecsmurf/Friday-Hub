"""Battery warnings while Friday runs."""

from friday.watchers import BatteryWatcher


def test_battery_warnings_once_per_discharge():
    said = []
    readings = iter([(50, False), (20, False), (19, False), (9, False), (9, False), (30, True), (100, True),
                     (100, True), (18, False)])
    watcher = BatteryWatcher(said.append, [20, 10], read=lambda: next(readings))
    for _ in range(9):
        watcher.check()
    assert said == [
        "Battery is at 20%. Please plug in your charger.",
        "Battery is very low, 9%. Plug in now or save your work.",
        "Your battery is fully charged. You can unplug.",
        "Battery is at 18%. Please plug in your charger.",
    ]


def test_dropping_straight_to_very_low_warns_once():
    said = []
    readings = iter([(8, False), (7, False)])
    watcher = BatteryWatcher(said.append, [20, 10], read=lambda: next(readings))
    watcher.check()
    watcher.check()
    assert said == ["Battery is very low, 8%. Plug in now or save your work."]


def test_no_battery_says_nothing():
    said = []
    assert BatteryWatcher(said.append, read=lambda: None).check() is None and said == []
