"""Avalia cada itinerário para a viagem: horas de trabalho perdidas, margem até
o evento (casamento) e dias de fim de semana aproveitados no destino.

Todos os horários dos voos vêm do Google no horário local de cada aeroporto;
aqui são convertidos com o fuso de cada aeroporto do config ([airports]).
"""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

WEEKDAY_PT = ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"]


@dataclass
class Rules:
    airports: dict[str, ZoneInfo]
    event_at: datetime | None
    event_name: str
    work_tz: ZoneInfo
    work_start: int
    work_end: int
    work_days: set[int]
    before: timedelta
    after: timedelta
    weekend_hours: tuple[int, int]

    @classmethod
    def from_config(cls, cfg) -> "Rules":
        t = cfg.trip or {}
        ev = None
        if t.get("event_at"):
            ev = datetime.fromisoformat(t["event_at"]).replace(tzinfo=ZoneInfo(t.get("event_tz", "UTC")))
        wh = t.get("work_hours", [9, 18])
        return cls(
            airports={k: ZoneInfo(v) for k, v in (cfg.airports or {}).items()},
            event_at=ev,
            event_name=t.get("event_name", "evento"),
            work_tz=ZoneInfo(t.get("work_tz", "UTC")),
            work_start=wh[0], work_end=wh[1],
            work_days=set(t.get("work_days", [0, 1, 2, 3, 4])),
            before=timedelta(minutes=t.get("buffer_before_min", 150)),
            after=timedelta(minutes=t.get("buffer_after_min", 90)),
            weekend_hours=tuple(t.get("weekend_day_hours", [9, 18])),
        )

    def tz(self, airport: str) -> ZoneInfo:
        return self.airports.get(airport, ZoneInfo("UTC"))


def leg_times(leg: dict, rules: Rules) -> tuple[datetime, datetime]:
    s0, s1 = leg["segments"][0], leg["segments"][-1]
    dep = datetime.fromisoformat(s0["dep"]).replace(tzinfo=rules.tz(s0["from"]))
    arr = datetime.fromisoformat(s1["arr"]).replace(tzinfo=rules.tz(s1["to"]))
    return dep, arr


def work_lost(start: datetime, end: datetime, rules: Rules) -> tuple[float, list[str]]:
    """Horas de expediente (no fuso do trabalho) dentro de [start, end]."""
    a, b = start.astimezone(rules.work_tz), end.astimezone(rules.work_tz)
    total, days = 0.0, []
    d = a.date()
    while d <= b.date():
        if d.weekday() in rules.work_days:
            ws = datetime.combine(d, time(rules.work_start), rules.work_tz)
            we = datetime.combine(d, time(rules.work_end), rules.work_tz)
            ov = (min(b, we) - max(a, ws)).total_seconds() / 3600
            if ov > 0:
                total += ov
                days.append(f"{WEEKDAY_PT[d.weekday()]} {d:%d/%m} ({ov:.1f}h)".replace(".", ","))
        d += timedelta(days=1)
    return round(total, 1), days


def evaluate(out_leg: dict | None, ret_leg: dict | None, rules: Rules) -> dict:
    ev: dict = {}
    if out_leg:
        dep, arr = leg_times(out_leg, rules)
        ev["out_work_h"], ev["out_work_days"] = work_lost(dep - rules.before, arr + rules.after, rules)
        ev["arrival"] = arr.isoformat()
        if rules.event_at:
            margin = (rules.event_at - (arr + rules.after)).total_seconds() / 3600
            ev["event_margin_h"] = round(margin, 1)
            arr_local = arr.astimezone(rules.event_at.tzinfo)
            if margin < 0:
                ev["risk"] = "perde"
            elif arr_local.date() >= rules.event_at.date():
                ev["risk"] = "arriscado"
            else:
                ev["risk"] = "seguro"
    if ret_leg:
        dep, arr = leg_times(ret_leg, rules)
        ev["ret_work_h"], ev["ret_work_days"] = work_lost(dep - rules.before, arr + rules.after, rules)
        ev["departure_back"] = dep.isoformat()
    if out_leg and ret_leg:
        o_dep, o_arr = leg_times(out_leg, rules)
        r_dep, _ = leg_times(ret_leg, rules)
        here, leave = o_arr + rules.after, r_dep - rules.before
        tz = o_arr.tzinfo
        ev["days_there"] = round((leave - here).total_seconds() / 86400, 1)
        wk, d = [], here.astimezone(tz).date()
        while d <= leave.astimezone(tz).date():
            if d.weekday() >= 5:
                s = datetime.combine(d, time(rules.weekend_hours[0]), tz)
                e = datetime.combine(d, time(rules.weekend_hours[1]), tz)
                if here <= s and leave >= e:
                    wk.append(f"{WEEKDAY_PT[d.weekday()]} {d:%d/%m}")
            d += timedelta(days=1)
        ev["weekend_days"] = wk
    ev["work_h"] = round(ev.get("out_work_h", 0) + ev.get("ret_work_h", 0), 1)
    return ev


# ---------- escolha de candidatos dentro dos resultados do Google ----------

def _cheapest(idx, prices):
    return min(idx, key=lambda i: prices[i]) if idx else None


def pick_outbounds(legs: list[dict], prices: list[int], rules: Rules, n: int = 6) -> list[int]:
    """Idas a explorar: a mais barata viável, a mais barata sem perder trabalho,
    a mais barata chegando antes do dia do evento, a mais barata que junta as duas,
    a mais barata chegando no dia (arriscada), a que perde menos horas de trabalho
    e a última saída que ainda chega a tempo (logo antes do evento)."""
    evs = [evaluate(l, None, rules) for l in legs]
    viable = [i for i, e in enumerate(evs) if e.get("risk") != "perde"]
    no_work = [i for i in viable if evs[i]["out_work_h"] == 0]
    safe = [i for i in viable if evs[i].get("risk", "seguro") == "seguro"]
    both = [i for i in safe if evs[i]["out_work_h"] == 0]
    risky = [i for i in viable if evs[i].get("risk") == "arriscado"]
    least_work = min(viable, key=lambda i: (evs[i]["out_work_h"], prices[i])) if viable else None
    latest = max(viable, key=lambda i: (legs[i]["segments"][0]["dep"], -prices[i])) if viable else None
    out = []
    for i in (_cheapest(viable, prices), _cheapest(no_work, prices), _cheapest(safe, prices),
              _cheapest(both, prices), _cheapest(risky, prices), least_work, latest,
              *sorted(viable, key=lambda i: prices[i])):
        if i is not None and i not in out:
            out.append(i)
        if len(out) >= n:
            break
    return out


def pick_returns(out_leg: dict, legs: list[dict], prices: list[int], rules: Rules, n: int = 3) -> list[int]:
    """Voltas: a mais barata, a mais barata sem perder trabalho e a mais barata
    entre as que aproveitam mais dias de fim de semana."""
    evs = [evaluate(out_leg, l, rules) for l in legs]
    idx = list(range(len(legs)))
    no_work = [i for i in idx if evs[i]["ret_work_h"] == 0]
    most = max((len(e.get("weekend_days", [])) for e in evs), default=0)
    wk = [i for i in idx if len(evs[i].get("weekend_days", [])) == most]
    out = []
    for i in (_cheapest(idx, prices), _cheapest(no_work, prices), _cheapest(wk, prices)):
        if i is not None and i not in out:
            out.append(i)
    return out[:n]
