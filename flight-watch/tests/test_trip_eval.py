from flightwatch import config, trip_eval

RULES = trip_eval.Rules.from_config(config.load())


def leg(dep, arr, frm="BER", to="GRU"):
    return {"segments": [{"from": frm, "to": to, "dep": dep, "arr": arr, "flight": "X 1", "duration_min": 0}],
            "connections": [], "stops": 0, "total_duration_min": 0, "airlines": ["X"]}


def test_thursday_evening_flight_after_work():
    # sai qui 14/01 19:30 Berlim (17:00 com folga -> 1h de expediente),
    # chega sex 15/01 06:30 SP (+1h30 = 08:00 SP = 12:00 Berlim -> 3h de sexta)
    ev = trip_eval.evaluate(leg("2027-01-14 19:30", "2027-01-15 06:30"), None, RULES)
    assert ev["out_work_h"] == 4.0
    assert ev["risk"] == "seguro" and ev["event_margin_h"] == 32.0


def test_arriving_on_wedding_day_is_risky():
    ev = trip_eval.evaluate(leg("2027-01-15 20:00", "2027-01-16 10:00"), None, RULES)
    assert ev["risk"] == "arriscado" and ev["event_margin_h"] == 4.5


def test_arriving_after_wedding_is_lost():
    ev = trip_eval.evaluate(leg("2027-01-16 06:00", "2027-01-16 18:00"), None, RULES)
    assert ev["risk"] == "perde"


def test_weekends_and_return_on_sunday_night():
    out = leg("2027-01-14 19:30", "2027-01-15 06:30")
    ret = leg("2027-01-24 23:15", "2027-01-25 18:00", "GRU", "BER")
    ev = trip_eval.evaluate(out, ret, RULES)
    assert ev["weekend_days"] == ["sáb 16/01", "dom 17/01", "sáb 23/01", "dom 24/01"]
    # volta: segunda 25/01 chegando 18:00 + 1h30 em Berlim -> 9h de segunda perdidas
    assert ev["ret_work_h"] == 9.0


def test_pick_outbounds_prefers_profiles():
    legs = [leg("2027-01-15 06:00", "2027-01-15 20:00"),   # barata, perde sexta
            leg("2027-01-14 19:30", "2027-01-15 06:30"),   # noite de quinta
            leg("2027-01-15 20:00", "2027-01-16 10:00"),   # arriscada
            leg("2027-01-16 06:00", "2027-01-16 18:00")]   # perde o casamento
    picked = trip_eval.pick_outbounds(legs, [5000, 6000, 4000, 3000], RULES)
    assert 3 not in picked and set(picked) >= {0, 1, 2}


def test_pick_outbounds_keeps_latest_departure():
    legs = [leg("2027-01-15 06:00", "2027-01-15 20:00"),
            leg("2027-01-15 18:40", "2027-01-16 06:00"),   # logo antes do casamento, cara
            leg("2027-01-15 17:10", "2027-01-16 06:50")]
    picked = trip_eval.pick_outbounds(legs, [5000, 9000, 6000], RULES)
    assert 1 in picked
