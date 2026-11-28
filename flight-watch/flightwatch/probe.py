"""Diagnóstico das fontes. Uso: python -m flightwatch.probe [saida/] [--latam | --latam-only]

Por padrão: uma busca completa de ida e volta no Google Flights (mostra os
itinerários) e uma inspeção da página de reserva atrás de informação de
bagagem. --latam inclui o teste do site da LATAM; --latam-only só ele.
"""
import json
import re
import sys
import time
import traceback
from datetime import date
from pathlib import Path

from . import config, dates, digest, google_flights, latam

BAG_WORDS = re.compile(r"(bagag|mala|bag(?:s|gage)?\b|checked|despach|carry)", re.I)


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    latam_only = "--latam-only" in sys.argv
    with_latam = latam_only or "--latam" in sys.argv
    outdir = Path(args[0] if args else "probe-out")
    outdir.mkdir(parents=True, exist_ok=True)
    cfg = config.load()
    trips = dates.trip_dates(cfg, date.today())
    print(f"{len(trips)} pares de datas")

    if not latam_only and trips:
        t = trips[0]
        t0 = time.time()
        its = []
        for attempt in range(4):
            try:
                its = google_flights.search(cfg.origin, cfg.destination, t, "economy")
            except Exception as e:
                print(f"[GF] tentativa {attempt + 1}: {type(e).__name__}: {str(e)[:120]}")
            if its:
                break
            time.sleep(8)
        print(f"[GF] {t.outbound}->{t.inbound}: {len(its)} itinerários em {time.time() - t0:.0f}s")
        for it in its:
            print(f"[GF] R$ {it.price_brl} {it.airlines}")
            for title, l in (("IDA", it.outbound), ("VOLTA", it.inbound)):
                print(f"[GF]   {title}: " + "\n[GF]     ".join(digest.leg_lines(l)))
            print(f"[GF]   {it.url}")

        # Página de reserva do itinerário mais barato: procura texto de bagagem.
        if its:
            url = its[0].url
            print(f"[BAG] página: {url}")
            try:
                from primp import Client
                html = Client(impersonate="chrome_145", impersonate_os="macos").get(url).text
                (outdir / "booking.html").write_text(html)
                hits = [m.start() for m in BAG_WORDS.finditer(html)]
                print(f"[BAG] {len(html)} caracteres, {len(hits)} ocorrências de palavras de bagagem")
                seen = set()
                for pos in hits:
                    snip = re.sub(r"\s+", " ", html[max(0, pos - 160): pos + 200])
                    key = snip[140:220]
                    if key in seen:
                        continue
                    seen.add(key)
                    print(f"[BAG] ...{snip}...")
                    if len(seen) >= 25:
                        break
            except Exception:
                traceback.print_exc()

    for cabin in (cfg.cabins if with_latam and trips else []):
        try:
            s = latam.probe(cfg.origin, cfg.destination, trips[0], cabin, outdir)
        except Exception as e:
            s = {"cabin": cabin, "error": f"{type(e).__name__}: {e}"[:300]}
            traceback.print_exc()
        print(f"[LATAM] {cabin}: title={s.get('title')!r} error={s.get('error')}")


if __name__ == "__main__":
    main()
