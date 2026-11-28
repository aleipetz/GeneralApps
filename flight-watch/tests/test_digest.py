from flightwatch import digest
from flightwatch.store import Observation


def leg(dep, arr, frm, to, via="FRA"):
    return {"airlines": ["Lufthansa"], "stops": 1, "connections": [via], "total_duration_min": 1000,
            "segments": [
                {"from": frm, "to": via, "dep": dep, "arr": dep[:11] + "07:40", "flight": "LH 171", "duration_min": 70},
                {"from": via, "to": to, "dep": dep[:11] + "10:00", "arr": arr, "flight": "LH 506", "duration_min": 720},
            ]}


def o(out, inb, price):
    offers = [] if price is None else [{
        "price_brl": price, "airlines": ["Lufthansa"], "url": "https://x",
        "outbound": leg(f"{out} 06:30", f"{out} 18:30", "BER", "GRU"),
        "inbound": leg(f"{inb} 06:30", f"{inb[:8]}{int(inb[8:]) + 1:02d} 05:10", "GRU", "BER"),
    }]
    return Observation(ts="2026-11-28T10:17:00+00:00", source="google_flights", cabin="economy",
                       outbound=out, inbound=inb, pattern="datas fixas", min_price=price,
                       offers=offers, url="https://x", route="BER-GRU")


def test_digest_matrix_and_local_times():
    obs = [o("2027-01-07", "2027-01-17", 5200), o("2027-01-08", "2027-01-17", None)]
    subj, text, html, csv_bytes = digest.build(obs, [], "BER", "GRU", ["economy"])
    assert "R$ 5.200" in subj
    assert "sai BER qui 07/01 06:30" in text and "chega GRU qui 07/01 18:30" in text
    assert "conexão de 2h20 em FRA" in text
    assert "sem voos" in html and "NÃO verificada" in html
    lines = csv_bytes.decode("utf-8-sig").strip().splitlines()
    assert len(lines) == 3
