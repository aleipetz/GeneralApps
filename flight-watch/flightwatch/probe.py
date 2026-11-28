"""Fase 0: testa as fontes grátis com poucas buscas e imprime um resumo.

Uso: python -m flightwatch.probe [saida/] [--latam-only | --latam]

Por padrão: amostra do Google Flights + teste A/B de bagagem (sem LATAM, que
bloqueia servidores de nuvem). --latam inclui a LATAM; --latam-only só a LATAM.
"""
import json
import sys
import time
import traceback
from datetime import date
from pathlib import Path

from . import config, dates, google_flights, latam


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    latam_only = "--latam-only" in sys.argv
    with_latam = latam_only or "--latam" in sys.argv
    outdir = Path(args[0] if args else "probe-out")
    outdir.mkdir(parents=True, exist_ok=True)
    cfg = config.load()
    trips = dates.trip_dates(cfg, date.today())
    print(f"{len(trips)} pares de datas na janela; "
          f"{len(trips) * len(cfg.cabins)} buscas por varredura completa")

    # Amostra: ~1, 3 e 6 meses à frente, um de cada padrão.
    sample = [trips[i] for i in (1, 4, 8, 12) if i < len(trips)]
    report = {"google_flights": [], "latam": [], "bags_ab": []}

    # A/B de bagagem: mesma busca sem mala, com 1 mala e sem mala de novo.
    # Se o filtro funciona, "com mala" fica >= "sem mala" e às vezes maior;
    # a repetição sem mala mostra quanto o preço oscila sozinho.
    # Dados brutos de cada opção, para achar a informação de bagagem.
    if not latam_only:
        from fast_flights import fetch_flights_html
        for t in trips[3:7]:
            for bags in (0, 1):
                q = google_flights.build_query(cfg.origin, cfg.destination, t, "economy", bags)
                for attempt in range(3):
                    html = fetch_flights_html(q)
                    if "data:" in html and '"ds:1"' in html or "ds:1" in html:
                        try:
                            from selectolax.lexbor import LexborHTMLParser
                            js = LexborHTMLParser(html).css_first(r"script.ds\:1").text()
                            data = json.loads(js.split("data:", 1)[1].rsplit(",", 1)[0])
                            opts = data[3][0] or []
                        except Exception as e:
                            opts = []
                            print("parse", e)
                        if opts:
                            break
                    time.sleep(8)
                print(f"[RAW] {t.outbound} bags={bags} opções={len(opts)}")
                for k in opts[:6]:
                    flight = k[0]
                    print("[RAW]  ", k[1][0][1], flight[1], "| sem trechos:",
                          json.dumps([x for i, x in enumerate(flight) if i != 2], ensure_ascii=False)[:1500])
                    print("[RAW]   preço/k[1:]:", json.dumps(k[1:], ensure_ascii=False)[:600])
                time.sleep(3)

    if False:
        for t in [trips[i] for i in range(2, min(len(trips), 14), 2)]:
            res = []
            for bags in (0, 1, 0):
                try:
                    offers = google_flights.search(cfg.origin, cfg.destination, t, "economy", bags)
                except Exception as e:
                    offers = []
                    print("erro", e)
                best = offers[0] if offers else None
                res.append({"bags": bags, "price": best.price_brl if best else None,
                            "airlines": best.airlines if best else None,
                            "all": [(o.price_brl, o.airlines) for o in offers[:6]]})
                time.sleep(3)
            report["bags_ab"].append({"outbound": str(t.outbound), "runs": res})
            print(f"[BAGS] {t.outbound} economy  sem mala={res[0]['price']} {res[0]['airlines']}  "
                  f"com 1 mala={res[1]['price']} {res[1]['airlines']}  sem mala de novo={res[2]['price']}")
            print(f"        opções sem mala: {res[0]['all']}")
            print(f"        opções com mala: {res[1]['all']}")

    for t in ([] if latam_only else sample):
        for cabin in cfg.cabins:
            t0 = time.time()
            try:
                offers = google_flights.search(cfg.origin, cfg.destination, t, cabin)
                err = None
            except Exception as e:
                offers, err = [], f"{type(e).__name__}: {e}"[:300]
                traceback.print_exc()
            row = {"outbound": str(t.outbound), "inbound": str(t.inbound),
                   "pattern": t.pattern.name, "cabin": cabin, "n": len(offers),
                   "seconds": round(time.time() - t0, 1), "error": err,
                   "top3": [o.to_dict() for o in offers[:3]]}
            report["google_flights"].append(row)
            best = offers[0] if offers else None
            print(f"[GF] {t.outbound}->{t.inbound} {cabin:8} n={len(offers):3} "
                  f"min=R${best.price_brl if best else '-'} "
                  f"{(best.airlines, best.stops, best.outbound_departure) if best else err}")
            time.sleep(2)

    for cabin in (cfg.cabins if with_latam else []):
        try:
            s = latam.probe(cfg.origin, cfg.destination, sample[2], cabin, outdir)
        except Exception as e:
            s = {"cabin": cabin, "error": f"{type(e).__name__}: {e}"[:300]}
            traceback.print_exc()
        report["latam"].append(s)
        print(f"[LATAM] {cabin}: title={s.get('title')!r} error={s.get('error')}")
        for r in s.get("responses", [])[:40]:
            print("   ", r)

    (outdir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
