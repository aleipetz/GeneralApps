"""Preços em dinheiro via Google Flights (biblioteca faster-flights, sem chave).

Para cada par de datas faz uma busca de ida e volta, escolhe as idas mais
baratas e, para cada uma, busca as voltas correspondentes. O resultado são
itinerários completos (ida + volta) com o preço total de ida e volta e os
horários locais de cada trecho.
"""
from dataclasses import dataclass, field
from datetime import datetime

from fast_flights import FlightQuery, create_query, get_flights, select_flight
from fast_flights.fetcher import _get_bundled_leg_results, _get_selected_html_results

from .dates import TripDates


def _hm(value) -> tuple[int, int]:
    """O Google omite componentes zero: [8] = 08:00, [None, 31] = 00:31."""
    padded = [*(value or []), None, None]
    return (padded[0] or 0, padded[1] or 0)


def _stamp(dt) -> str:
    y, m, d = dt.date
    h, mi = _hm(dt.time)
    return f"{y:04d}-{m:02d}-{d:02d} {h:02d}:{mi:02d}"


def _minutes(dt) -> int:
    y, m, d = dt.date
    return int(datetime(y, m, d, *_hm(dt.time)).timestamp() // 60)


def total_minutes(segments) -> int:
    """Voo + esperas nas conexões. Cada espera é calculada no mesmo aeroporto
    (mesmo fuso), então não depende de converter fusos horários."""
    total = sum(s.duration or 0 for s in segments)
    for prev, nxt in zip(segments, segments[1:]):
        total += max(0, _minutes(nxt.departure) - _minutes(prev.arrival))
    return total


def leg(f) -> dict:
    """Um sentido da viagem: trechos com horários locais de cada aeroporto."""
    segs = [{
        "from": s.from_airport.code,
        "to": s.to_airport.code,
        "dep": _stamp(s.departure),     # horário local do aeroporto de partida
        "arr": _stamp(s.arrival),       # horário local do aeroporto de chegada
        "flight": f"{s.airline_code} {s.flight_number}".strip(),
        "duration_min": s.duration,
    } for s in f.flights]
    return {
        "airlines": list(f.airlines),
        "segments": segs,
        "stops": len(segs) - 1,
        "connections": [s["to"] for s in segs[:-1]],
        "total_duration_min": total_minutes(f.flights),
    }


@dataclass
class Itinerary:
    price_brl: int                       # ida e volta, 1 adulto
    outbound: dict
    inbound: dict | None                 # None se não deu para obter a volta
    url: str
    airlines: list[str] = field(default_factory=list)
    eval: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {"price_brl": self.price_brl, "airlines": self.airlines,
                "outbound": self.outbound, "inbound": self.inbound, "url": self.url,
                "eval": self.eval}


def build_query(origin: str, destination: str, trip: TripDates, cabin: str):
    return create_query(
        flights=[
            FlightQuery(date=trip.outbound.isoformat(), from_airport=origin, to_airport=destination),
            FlightQuery(date=trip.inbound.isoformat(), from_airport=destination, to_airport=origin),
        ],
        seat=cabin,
        trip="round-trip",
        language="pt-BR",
        currency="BRL",
    )


def _return_options(q, rq):
    """Voltas para uma ida escolhida, com preço total. Não usa a alternativa da
    biblioteca que cai para busca só de ida (o preço deixaria de ser o total)."""
    expected = q._flights[1]
    res = _get_selected_html_results(rq, expected) or _get_bundled_leg_results(rq)
    return list(res or [])


def search(origin: str, destination: str, trip: TripDates, cabin: str,
           pick_outbounds=None, pick_returns=None, evaluate=None) -> list[Itinerary]:
    """Itinerários completos para um par de datas.

    pick_outbounds(legs, precos) -> índices das idas a explorar;
    pick_returns(ida, legs, precos) -> índices das voltas a guardar;
    evaluate(ida, volta) -> dict guardado em cada itinerário ("eval").
    Sem eles: as 3 idas mais baratas e as 2 voltas mais baratas de cada.
    """
    q = build_query(origin, destination, trip, cabin)
    outs = sorted((f for f in get_flights(q) if f.price and f.flights), key=lambda f: f.price)
    out_legs = [leg(o) for o in outs]
    chosen = (pick_outbounds(out_legs, [o.price for o in outs]) if pick_outbounds
              else list(range(min(3, len(outs)))))
    itins: list[Itinerary] = []
    for i in chosen:
        o, ol = outs[i], out_legs[i]
        rets, rq = [], None
        if o.select_token:
            try:
                rq = select_flight(q, o)
                rets = [r for r in _return_options(q, rq) if r.price and r.flights]
            except Exception:
                rets = []
            # Preço da volta é o total da viagem: nunca menor que o da ida escolhida.
            rets = sorted((r for r in rets if r.price >= o.price * 0.9), key=lambda r: r.price)
        if not rets:
            it = Itinerary(o.price, ol, None, q.url(), list(o.airlines))
            it.eval = evaluate(ol, None) if evaluate else {}
            itins.append(it)
            continue
        ret_legs = [leg(r) for r in rets]
        keep = (pick_returns(ol, ret_legs, [r.price for r in rets]) if pick_returns
                else list(range(min(2, len(rets)))))
        for j in keep:
            r = rets[j]
            try:
                url = select_flight(rq, r).url()
            except Exception:
                url = rq.url()
            airlines = list(dict.fromkeys([*o.airlines, *r.airlines]))
            it = Itinerary(r.price, ol, ret_legs[j], url, airlines)
            it.eval = evaluate(ol, ret_legs[j]) if evaluate else {}
            itins.append(it)
    # sem repetidos (mesmos voos); completos primeiro; depois por preço
    seen, unique = set(), []
    for it in sorted(itins, key=lambda i: (i.inbound is None, i.price_brl)):
        key = tuple((s["flight"], s["dep"]) for l in (it.outbound, it.inbound or {"segments": []})
                    for s in l["segments"])
        if key not in seen:
            seen.add(key)
            unique.append(it)
    return unique
