from datetime import date

from flightwatch import config, dates


def test_date_windows():
    cfg = config.load()
    trips = dates.trip_dates(cfg, date(2026, 11, 28))
    pairs = {(t.outbound.day, t.inbound.day) for t in trips}
    assert len(trips) == 3 * 2 + 4 * 5 == 26
    assert (7, 17) in pairs and (9, 18) in pairs and (7, 23) not in pairs
    assert (16, 24) in pairs and (13, 17) in pairs
    assert trips == sorted(trips, key=lambda t: (t.outbound, t.inbound))
