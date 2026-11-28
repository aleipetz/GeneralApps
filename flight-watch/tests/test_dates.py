from datetime import date

from flightwatch import config, dates


def test_fixed_dates_all_combinations():
    cfg = config.load()
    trips = dates.trip_dates(cfg, date(2026, 11, 28))
    assert len(trips) == len(cfg.outbound_dates) * len(cfg.return_dates) == 20
    assert all(t.inbound > t.outbound for t in trips)
    assert (trips[0].outbound, trips[0].inbound) == (date(2027, 1, 7), date(2027, 1, 17))


def test_past_outbound_dates_skipped():
    cfg = config.load()
    trips = dates.trip_dates(cfg, date(2027, 1, 10))
    assert {t.outbound for t in trips} == {date(2027, 1, 14), date(2027, 1, 15)}
