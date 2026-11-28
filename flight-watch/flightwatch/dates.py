from dataclasses import dataclass
from datetime import date, timedelta

from .config import Config, DatePattern


@dataclass(frozen=True)
class TripDates:
    outbound: date
    inbound: date
    pattern: DatePattern


FIXED = DatePattern(name="datas fixas", outbound_weekday=-1, trip_days=0)


def trip_dates(cfg: Config, today: date) -> list[TripDates]:
    """Todos os pares (ida, volta), em ordem de data. Com datas fixas no config,
    são todas as combinações de ida × volta (volta depois da ida, ida no futuro)."""
    windows = list(cfg.date_windows)
    if cfg.outbound_dates:
        windows.append({"outbound_dates": cfg.outbound_dates, "return_dates": cfg.return_dates})
    if windows:
        pairs = {(date.fromisoformat(o), date.fromisoformat(r))
                 for w in windows for o in w["outbound_dates"] for r in w["return_dates"]}
        return sorted((TripDates(o, r, FIXED) for o, r in pairs if r > o >= today),
                      key=lambda t: (t.outbound, t.inbound))
    start = today + timedelta(days=cfg.min_days_ahead)
    end = today + timedelta(days=cfg.max_days_ahead)
    out: list[TripDates] = []
    for p in cfg.patterns:
        d = start + timedelta(days=(p.outbound_weekday - start.weekday()) % 7)
        while d <= end:  # a janela limita a data de ida
            out.append(TripDates(d, d + timedelta(days=p.trip_days), p))
            d += timedelta(days=7)
    return sorted(out, key=lambda t: t.outbound)
