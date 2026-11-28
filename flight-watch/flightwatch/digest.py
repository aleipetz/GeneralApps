"""Relatório completo de uma varredura: matriz ida × volta, detalhe de cada
itinerário (horários locais de cada aeroporto) e CSV com todas as opções."""
import csv
import io
from datetime import date, datetime, timedelta, timezone
from html import escape
from statistics import median

from .detect import Deal
from .email_report import CABIN_PT, WEEKDAY_PT, brl
from .store import Observation

BAG_NOTE = ("Bagagem despachada: NÃO verificada. O Google Flights não informa se a tarifa "
            "inclui mala; confira na página da companhia antes de comprar.")


def hm(minutes: int | None) -> str:
    return "" if not minutes else f"{minutes // 60}h{minutes % 60:02d}"


def _day(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{WEEKDAY_PT[d.weekday()]} {d:%d/%m}"


def _stamp(s: str) -> str:
    """'2027-01-07 06:30' -> 'qui 07/01 06:30'"""
    d, t = s.split(" ")
    return f"{_day(d)} {t}"


def _wait(prev: dict, nxt: dict) -> str:
    a = datetime.fromisoformat(prev["arr"])
    b = datetime.fromisoformat(nxt["dep"])
    return hm(int((b - a).total_seconds() // 60))


def leg_lines(leg: dict | None) -> list[str]:
    if not leg:
        return ["(detalhes da volta indisponíveis nesta busca)"]
    segs = leg["segments"]
    stops = leg["stops"]
    head = (f"{'direto' if stops == 0 else f'{stops} escala' + ('s' if stops > 1 else '')} · "
            f"{hm(leg['total_duration_min'])} no total")
    lines = [head]
    for i, s in enumerate(segs):
        if i:
            lines.append(f"  conexão de {_wait(segs[i - 1], s)} em {s['from']}")
        lines.append(f"  {s['flight'] or '✈'}: sai {s['from']} {_stamp(s['dep'])} → "
                     f"chega {s['to']} {_stamp(s['arr'])}")
    return lines


def _leg_html(title: str, leg: dict | None) -> str:
    lines = leg_lines(leg)
    body = "<br>".join(escape(l).replace("  ", "&nbsp;&nbsp;") for l in lines[1:]) if leg else escape(lines[0])
    sub = f" <small style='color:#666'>· {escape(lines[0])}</small>" if leg else ""
    return f"<div style='margin:4px 0'><b>{title}</b>{sub}<br><span style='font-size:13px'>{body}</span></div>"


def build(obs: list[Observation], deals: list[Deal], origin: str, dest: str,
          cabins: list[str]) -> tuple[str, str, str, bytes]:
    """Devolve (assunto, texto, html, csv)."""
    deal_keys = {d.obs.key: d for d in deals}
    priced = sorted([o for o in obs if o.min_price is not None], key=lambda o: o.min_price)
    best = priced[0] if priced else None
    failed = sum(1 for o in obs if o.error)
    empty = sum(1 for o in obs if o.min_price is None and not o.error)
    collected = ""
    if obs:  # horário de Brasília (UTC-3)
        collected = f"{obs[0].collected.astimezone(timezone(timedelta(hours=-3))):%d/%m/%Y %H:%M} (Brasília)"
    cabin_label = ", ".join(CABIN_PT[c] for c in cabins)

    # ---------- matriz ida × volta ----------
    outs = sorted({o.outbound for o in obs})
    rets = sorted({o.inbound for o in obs})
    cell = {(o.outbound, o.inbound): o for o in obs}
    head = "".join(f"<th>volta {_day(r)}</th>" for r in rets)
    mrows = []
    for d in outs:
        tds = []
        for r in rets:
            o = cell.get((d, r))
            if o is None:
                tds.append("<td></td>")
            elif o.min_price is None:
                tds.append("<td style='color:#999'>sem voos</td>")
            else:
                style = "background:#e6f6e6;font-weight:bold;" if o is best else ""
                star = "★ " if o.key in deal_keys else ""
                tds.append(f"<td style='{style}'>{star}{brl(o.min_price)}</td>")
        mrows.append(f"<tr><th>ida {_day(d)}</th>{''.join(tds)}</tr>")
    matrix = ("<table border=1 cellpadding=6 cellspacing=0 style='border-collapse:collapse;text-align:center'>"
              f"<tr><th></th>{head}</tr>{''.join(mrows)}</table>")

    # ---------- detalhe de cada combinação (mais barata primeiro) ----------
    blocks, txt = [], []
    for o in priced:
        it = o.offers[0]
        star = deal_keys.get(o.key)
        title = (f"{_day(o.outbound)} → {_day(o.inbound)} · <b>{brl(o.min_price)}</b> · "
                 f"{escape(', '.join(it.get('airlines', [])))}"
                 + (f" · <span style='color:#b60'>★ {escape(star.reason)}</span>" if star else ""))
        blocks.append(
            "<div style='border:1px solid #ccc;border-radius:6px;padding:8px 10px;margin:10px 0'>"
            f"<div>{title} · <a href=\"{escape(it.get('url') or o.url)}\">ver no Google Flights</a></div>"
            + _leg_html(f"IDA {origin} → {dest}", it.get("outbound"))
            + _leg_html(f"VOLTA {dest} → {origin}", it.get("inbound"))
            + "</div>")
        txt.append(f"\n{_day(o.outbound)} → {_day(o.inbound)} · {brl(o.min_price)} · "
                   f"{', '.join(it.get('airlines', []))}{' · ★ ' + star.reason if star else ''}")
        txt.append(f" IDA {origin}→{dest}: " + "\n ".join(leg_lines(it.get("outbound"))))
        txt.append(f" VOLTA {dest}→{origin}: " + "\n ".join(leg_lines(it.get("inbound"))))
        txt.append(f" {it.get('url') or o.url}")
    for o in obs:
        if o.min_price is None:
            txt.append(f"\n{_day(o.outbound)} → {_day(o.inbound)} · {'erro' if o.error else 'sem voos'}")

    med = median([o.min_price for o in priced]) if priced else None
    summary = (f"{len(obs)} combinações de datas: {len(priced)} com preço, {empty} sem voos, {failed} com erro. "
               f"Mais barata: <b>{brl(best.min_price)}</b> ({_day(best.outbound)} → {_day(best.inbound)}). "
               f"Mediana: {brl(med)}." if best else f"{len(obs)} buscas, nenhuma com preço.")
    stars = (f"<p>★ = abaixo da média ({len(deals)}).</p>" if deals else "")
    html = (
        "<div style='font-family:sans-serif;font-size:14px;max-width:760px'>"
        f"<p><b>{origin} ⇄ {dest}</b> · {cabin_label} · ida e volta · 1 adulto · coletado {collected}</p>"
        f"<p>{summary}</p>"
        f"<p style='background:#fff4e0;padding:6px 8px;border-radius:4px'>⚠️ {escape(BAG_NOTE)}</p>"
        f"{matrix}{stars}"
        "<h3 style='margin-top:18px'>Itinerários (mais barato primeiro)</h3>"
        "<p style='color:#666;font-size:12px'>Todos os horários são locais de cada aeroporto. "
        "Preço = ida e volta, por pessoa, no momento da coleta.</p>"
        + "".join(blocks) + "</div>")
    text = (f"{origin} ⇄ {dest} · {cabin_label} · coletado {collected}\n"
            + summary.replace("<b>", "").replace("</b>", "") + "\n" + BAG_NOTE + "\n"
            "Horários locais de cada aeroporto.\n" + "\n".join(txt) + "\n")
    subject = (f"✈️ {origin}⇄{dest}: a partir de {brl(best.min_price)} "
               f"({_day(best.outbound)} → {_day(best.inbound)})" if best else f"✈️ {origin}⇄{dest}: sem preços")
    if deals:
        subject += f" · ★ {len(deals)} abaixo da média"
    return subject, text, html, to_csv(obs, deal_keys)


def _leg_cols(leg: dict | None) -> list:
    if not leg:
        return ["", "", "", "", "", ""]
    segs = leg["segments"]
    return [segs[0]["dep"], segs[-1]["arr"], hm(leg["total_duration_min"]), leg["stops"],
            ", ".join(leg["connections"]),
            " | ".join(f"{s['flight']} {s['from']} {s['dep'][5:]} → {s['to']} {s['arr'][5:]}" for s in segs)]


def to_csv(obs: list[Observation], deal_keys: dict) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["coletado_em", "cabine", "data_ida", "data_volta", "opcao", "preco_total_brl",
                "companhias",
                "ida_saida_local", "ida_chegada_local", "ida_duracao_total", "ida_escalas",
                "ida_conexoes", "ida_voos",
                "volta_saida_local", "volta_chegada_local", "volta_duracao_total", "volta_escalas",
                "volta_conexoes", "volta_voos",
                "bagagem_despachada", "abaixo_da_media", "erro", "link"])
    for o in sorted(obs, key=lambda o: (o.outbound, o.inbound)):
        star = "sim" if o.key in deal_keys else ""
        if not o.offers:
            w.writerow([o.ts, CABIN_PT[o.cabin], o.outbound, o.inbound, "", "", ""]
                       + [""] * 12 + ["", star, o.error or "sem voos", o.url])
        for i, it in enumerate(o.offers, 1):
            w.writerow([o.ts, CABIN_PT[o.cabin], o.outbound, o.inbound, i, it.get("price_brl"),
                        ", ".join(it.get("airlines", []))]
                       + _leg_cols(it.get("outbound")) + _leg_cols(it.get("inbound"))
                       + ["não verificada", star if i == 1 else "", o.error or "",
                          it.get("url") or o.url])
    return ("﻿" + buf.getvalue()).encode("utf-8")
