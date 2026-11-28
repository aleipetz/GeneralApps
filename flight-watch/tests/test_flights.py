from fast_flights.model import Airport, SimpleDatetime, SingleFlight

from flightwatch.google_flights import leg, total_minutes


def seg(dep, arr, dur, a="GRU", b="LIS"):
    return SingleFlight(Airport("", a), Airport("", b), SimpleDatetime(*dep), SimpleDatetime(*arr), dur, "",
                        "TP", "88")


def test_total_includes_layover_and_local_times():
    # BER 06:30 -> LIS 09:10 (3h40 voando); LIS [11] (=11:00) -> GRU 17:45 (10h45 voando)
    s1 = seg(((2027, 1, 7), [6, 30]), ((2027, 1, 7), [9, 10]), 220, "BER", "LIS")
    s2 = seg(((2027, 1, 7), [11]), ((2027, 1, 7), [17, 45]), 645, "LIS", "GRU")
    assert total_minutes([s1, s2]) == 220 + 110 + 645

    class F:
        airlines = ["TAP"]
        flights = [s1, s2]
    d = leg(F)
    assert d["segments"][1]["dep"] == "2027-01-07 11:00"
    assert d["connections"] == ["LIS"] and d["stops"] == 1
