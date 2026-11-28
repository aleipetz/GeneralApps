"""Relatório completo de uma varredura: matriz ida × volta, detalhe de cada
itinerário (horários locais de cada aeroporto) e CSV com todas as opções."""
import csv
import io
import re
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


RISK_PT = {"seguro": "chega antes do dia", "arriscado": "chega no dia", "perde": "chega tarde demais"}
RISK_ICON = {"seguro": "🟢", "arriscado": "⚠️", "perde": "❌"}


def _num(x: float) -> str:
    return f"{x:.1f}".replace(".", ",").replace(",0", "")


def tags(ev: dict, event_name: str = "casamento") -> list[str]:
    """Resumo da avaliação de um itinerário, em frases curtas."""
    out = []
    if "risk" in ev:
        out.append(f"{RISK_ICON[ev['risk']]} {RISK_PT[ev['risk']]} · margem até o {event_name}: "
                   f"{_num(ev['event_margin_h'])}h")
    w = ev.get("work_h")
    if w is not None:
        if w == 0:
            out.append("💼 0h de trabalho perdidas")
        else:
            days = ", ".join(ev.get("out_work_days", []) + ev.get("ret_work_days", []))
            out.append(f"💼 {_num(w)}h de trabalho perdidas ({days})")
    if "weekend_days" in ev:
        wk = ev["weekend_days"]
        out.append(f"🏖 {len(wk)} dia(s) de fim de semana no Brasil"
                   + (f" ({', '.join(wk)})" if wk else "") + f" · {_num(ev['days_there'])} dias no Brasil")
    return out


def _card(o: Observation, it: dict, origin: str, dest: str, title: str, event_name: str) -> tuple[str, str]:
    ev = it.get("eval") or {}
    t = tags(ev, event_name)
    html = ("<div style='border:1px solid #ccc;border-radius:6px;padding:8px 10px;margin:10px 0'>"
            f"<div style='font-size:15px'>{title}</div>"
            f"<div><b>{brl(it['price_brl'])}</b> · {_day(o.outbound)} → {_day(o.inbound)} · "
            f"{escape(', '.join(it.get('airlines', [])))} · "
            f"<a href=\"{escape(it.get('url') or o.url)}\">ver no Google Flights</a></div>"
            + "".join(f"<div style='font-size:13px'>{escape(x)}</div>" for x in t)
            + _leg_html(f"IDA {origin} → {dest}", it.get("outbound"))
            + _leg_html(f"VOLTA {dest} → {origin}", it.get("inbound"))
            + "</div>")
    plain = re.sub(r"<[^>]+>", "", title)
    text = (f"\n{plain}\n"
            f"{brl(it['price_brl'])} · {_day(o.outbound)} → {_day(o.inbound)} · {', '.join(it.get('airlines', []))}\n"
            + "\n".join(t) + "\n"
            + f" IDA {origin}→{dest}: " + "\n ".join(leg_lines(it.get("outbound"))) + "\n"
            + f" VOLTA {dest}→{origin}: " + "\n ".join(leg_lines(it.get("inbound"))) + "\n"
            + f" {it.get('url') or o.url}\n")
    return html, text


def _short_leg(leg: dict | None) -> str:
    if not leg:
        return "—"
    segs = leg["segments"]
    via = f" via {', '.join(leg['connections'])}" if leg["connections"] else " direto"
    return (f"sai {segs[0]['from']} {_stamp(segs[0]['dep'])} → chega {segs[-1]['to']} "
            f"{_stamp(segs[-1]['arr'])}{via} ({hm(leg['total_duration_min'])})")


PROFILES = [
    ("🟢 Segura e sem folga", "chega antes do dia do casamento e não perde horas de trabalho",
     lambda e: e.get("risk") == "seguro" and e.get("work_h", 1) == 0),
    ("🟢 Segura (com folga)", "chega antes do dia do casamento; a mais barata mesmo perdendo horas de trabalho",
     lambda e: e.get("risk") == "seguro"),
    ("⚠️ Arriscada", "chega no próprio dia 16 — atraso ou cancelamento pode fazer perder o casamento",
     lambda e: e.get("risk") == "arriscado"),
    ("⏱ Última saída que ainda chega a tempo", "a ida que sai mais tarde e ainda chega antes do evento (mais arriscada)",
     "latest"),
    ("🏖 Mais fins de semana no Brasil", "maior número de dias de fim de semana aproveitados; a mais barata entre elas",
     None),
    ("💸 Mais barata de todas", "independente de risco e de horas perdidas", lambda e: e.get("risk") != "perde"),
]


def build(obs: list[Observation], deals: list[Deal], origin: str, dest: str,
          cabins: list[str], rules=None) -> tuple[str, str, str, bytes]:
    """Devolve (assunto, texto, html, csv)."""
    deal_keys = {d.obs.key: d for d in deals}
    event_name = getattr(rules, "event_name", "casamento")
    priced = sorted([o for o in obs if o.min_price is not None], key=lambda o: o.min_price)
    best = priced[0] if priced else None
    failed = sum(1 for o in obs if o.error)
    empty = sum(1 for o in obs if o.min_price is None and not o.error)
    collected = ""
    if obs:
        collected = f"{obs[0].collected.astimezone(timezone(timedelta(hours=-3))):%d/%m/%Y %H:%M} (Brasília)"
    cabin_label = ", ".join(CABIN_PT[c] for c in cabins)
    all_its = [(o, it) for o in obs for it in o.offers if it.get("inbound")]

    # ---------- melhores por perfil ----------
    prof_html, prof_txt = [], []
    for name, desc, cond in PROFILES:
        if cond == "latest":
            cands = [(o, it) for o, it in all_its if (it.get("eval") or {}).get("risk") in ("seguro", "arriscado")]
            if cands:
                last_dep = max(it["outbound"]["segments"][0]["dep"] for _, it in cands)
                cands = [(o, it) for o, it in cands if it["outbound"]["segments"][0]["dep"] == last_dep]
        elif cond is None:
            most = max((len(it.get("eval", {}).get("weekend_days", [])) for _, it in all_its), default=0)
            cands = [(o, it) for o, it in all_its
                     if len(it.get("eval", {}).get("weekend_days", [])) == most
                     and it.get("eval", {}).get("risk") != "perde"]
        else:
            cands = [(o, it) for o, it in all_its if cond(it.get("eval") or {})]
        if not cands:
            prof_html.append(f"<p><b>{name}</b>: nenhuma opção encontrada nesta varredura.</p>")
            prof_txt.append(f"\n{name}: nenhuma opção encontrada.")
            continue
        o, it = min(cands, key=lambda x: (x[1]["price_brl"], x[1].get("eval", {}).get("work_h", 0)))
        h, t = _card(o, it, origin, dest, f"<b>{name}</b> <small style='color:#666'>— {desc}</small>", event_name)
        prof_html.append(h)
        prof_txt.append(t)

    # ---------- idas na véspera do evento (logo antes do casamento) ----------
    eve_html, eve_txt = "", ""
    if rules is not None and rules.event_at:
        eve_day = (rules.event_at - timedelta(days=1)).date().isoformat()
        best_by_out: dict[str, tuple] = {}
        for o, it in [(o, it) for o in obs for it in o.offers]:
            if o.outbound != eve_day and not o.outbound == rules.event_at.date().isoformat():
                continue
            key = _short_leg(it.get("outbound"))
            if key not in best_by_out or it["price_brl"] < best_by_out[key][1]["price_brl"]:
                best_by_out[key] = (o, it)
        if best_by_out:
            rows = []
            for o, it in sorted(best_by_out.values(), key=lambda x: x[1]["outbound"]["segments"][0]["dep"]):
                ev = it.get("eval") or {}
                rows.append(
                    "<tr>"
                    f"<td><small>{escape(_short_leg(it.get('outbound')))}</small></td>"
                    f"<td>{RISK_ICON.get(ev.get('risk'), '')} {_num(ev.get('event_margin_h', 0))}h</td>"
                    f"<td><small>{_num(ev.get('out_work_h', 0))}h</small></td>"
                    f"<td><a href=\"{escape(it.get('url') or o.url)}\"><b>{brl(it['price_brl'])}</b></a><br>"
                    f"<small>volta {_day(o.inbound)}</small></td>"
                    f"<td><small>{escape(_short_leg(it.get('inbound')))}</small></td></tr>")
                eve_txt += (f"\n  {_short_leg(it.get('outbound'))} | margem {_num(ev.get('event_margin_h', 0))}h | "
                            f"{_num(ev.get('out_work_h', 0))}h de trabalho na ida | {brl(it['price_brl'])} "
                            f"(volta {_day(o.inbound)}: {_short_leg(it.get('inbound'))})")
            eve_html = (
                f"<h3>⏱ Ida na véspera ({_day(eve_day)}), logo antes do {event_name}</h3>"
                "<p style='color:#666;font-size:12px'>Todas as idas encontradas saindo na véspera, por horário de saída. "
                "Preço = a volta mais barata encontrada com essa ida. ⚠️ = chega no dia do evento.</p>"
                "<table border=1 cellpadding=5 cellspacing=0 style='border-collapse:collapse;font-size:13px'>"
                "<tr><th>Ida</th><th>Margem até o evento</th><th>Trabalho perdido na ida</th><th>Preço</th><th>Volta</th></tr>"
                + "".join(rows) + "</table>")
            eve_txt = f"\n\n== IDA NA VÉSPERA ({_day(eve_day)}) ==" + eve_txt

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
                tds.append("<td style='background:#f4f4f4'></td>")
            elif o.min_price is None:
                tds.append("<td style='color:#999'>sem voos</td>")
            else:
                ev = (o.offers[0].get("eval") or {}) if o.offers else {}
                icon = RISK_ICON.get(ev.get("risk"), "")
                star = "★ " if o.key in deal_keys else ""
                style = "background:#e6f6e6;font-weight:bold;" if o is best else ""
                tds.append(f"<td style='{style}'>{star}{brl(o.min_price)} {icon}</td>")
        mrows.append(f"<tr><th>ida {_day(d)}</th>{''.join(tds)}</tr>")
    matrix = ("<table border=1 cellpadding=6 cellspacing=0 style='border-collapse:collapse;text-align:center;font-size:13px'>"
              f"<tr><th></th>{head}</tr>{''.join(mrows)}</table>"
              "<p style='color:#666;font-size:12px'>Menor preço de cada combinação. 🟢 chega antes do dia 16 · "
              "⚠️ chega no dia 16. Células cinza: combinação não buscada.</p>")

    # ---------- todas as combinações ----------
    combo_html, combo_txt = [], []
    for o in sorted(obs, key=lambda o: (o.outbound, o.inbound)):
        if o.min_price is None:
            combo_html.append(f"<p><b>{_day(o.outbound)} → {_day(o.inbound)}</b>: "
                              f"{'erro na busca' if o.error else 'sem voos'}</p>")
            combo_txt.append(f"\n{_day(o.outbound)} → {_day(o.inbound)}: {'erro' if o.error else 'sem voos'}")
            continue
        rows = []
        combo_txt.append(f"\n{_day(o.outbound)} → {_day(o.inbound)}")
        for it in sorted(o.offers, key=lambda x: x["price_brl"]):
            ev = it.get("eval") or {}
            rows.append(
                "<tr>"
                f"<td><a href=\"{escape(it.get('url') or o.url)}\"><b>{brl(it['price_brl'])}</b></a><br>"
                f"<small>{escape(', '.join(it.get('airlines', [])))}</small></td>"
                f"<td><small>{escape(_short_leg(it.get('outbound')))}</small></td>"
                f"<td><small>{escape(_short_leg(it.get('inbound')))}</small></td>"
                f"<td><small>{'<br>'.join(escape(x) for x in tags(ev, event_name))}</small></td></tr>")
            combo_txt.append(f"  {brl(it['price_brl'])} · {', '.join(it.get('airlines', []))}\n"
                             f"    IDA: {_short_leg(it.get('outbound'))}\n    VOLTA: {_short_leg(it.get('inbound'))}\n    "
                             + " | ".join(tags(ev, event_name)))
        combo_html.append(
            f"<p style='margin:14px 0 4px'><b>{_day(o.outbound)} → {_day(o.inbound)}</b></p>"
            "<table border=1 cellpadding=5 cellspacing=0 style='border-collapse:collapse;font-size:13px'>"
            "<tr><th>Preço</th><th>Ida</th><th>Volta</th><th>Avaliação</th></tr>" + "".join(rows) + "</table>")

    med = median([o.min_price for o in priced]) if priced else None
    summary = (f"{len(obs)} combinações de datas: {len(priced)} com preço, {empty} sem voos, {failed} com erro. "
               f"Mediana do menor preço: {brl(med)}." if priced else f"{len(obs)} buscas, nenhuma com preço.")
    assumptions = ""
    if rules is not None and rules.event_at:
        assumptions = (f"Premissas: {event_name} em {_stamp(rules.event_at.strftime('%Y-%m-%d %H:%M'))} "
                       f"(São Paulo); expediente {rules.work_start}h–{rules.work_end}h de Berlim, seg–sex, "
                       f"também no remoto; {int(rules.before.total_seconds() // 60)} min antes do voo e "
                       f"{int(rules.after.total_seconds() // 60)} min depois do pouso.")
    html = (
        "<div style='font-family:sans-serif;font-size:14px;max-width:820px'>"
        f"<p><b>{origin} ⇄ {dest}</b> · {cabin_label} · ida e volta · 1 adulto · coletado {collected}</p>"
        f"<p>{summary}</p><p style='color:#555;font-size:12px'>{escape(assumptions)}</p>"
        f"<p style='background:#fff4e0;padding:6px 8px;border-radius:4px'>⚠️ {escape(BAG_NOTE)}</p>"
        "<h3>Melhores opções por perfil</h3>" + "".join(prof_html) + eve_html
        + "<h3>Menor preço por combinação</h3>" + matrix
        + "<h3>Todas as combinações</h3>"
        "<p style='color:#666;font-size:12px'>Horários locais de cada aeroporto. Preço = ida e volta por pessoa. "
        "Cada combinação mostra a opção mais barata e as mais baratas que evitam perder trabalho, "
        "chegam antes do dia 16 ou aproveitam mais o fim de semana.</p>"
        + "".join(combo_html) + "</div>")
    text = (f"{origin} ⇄ {dest} · {cabin_label} · coletado {collected}\n{summary}\n{assumptions}\n{BAG_NOTE}\n"
            "Horários locais de cada aeroporto.\n\n== MELHORES OPÇÕES POR PERFIL ==" + "".join(prof_txt) + eve_txt
            + "\n== TODAS AS COMBINAÇÕES ==" + "\n".join(combo_txt) + "\n")
    safe = [(o, it) for o, it in all_its if (it.get("eval") or {}).get("risk") == "seguro"]
    if safe:
        o, it = min(safe, key=lambda x: x[1]["price_brl"])
        subject = (f"✈️ {origin}⇄{dest}: chegando antes do dia 16 a partir de {brl(it['price_brl'])} "
                   f"({_day(o.outbound)} → {_day(o.inbound)})")
    elif best:
        subject = f"✈️ {origin}⇄{dest}: a partir de {brl(best.min_price)}"
    else:
        subject = f"✈️ {origin}⇄{dest}: sem preços"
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
                "risco_casamento", "margem_ate_casamento_h", "horas_trabalho_perdidas",
                "dias_com_trabalho_perdido", "dias_fim_de_semana_no_brasil", "dias_no_brasil",
                "bagagem_despachada", "abaixo_da_media", "erro", "link"])
    for o in sorted(obs, key=lambda o: (o.outbound, o.inbound)):
        star = "sim" if o.key in deal_keys else ""
        if not o.offers:
            w.writerow([o.ts, CABIN_PT[o.cabin], o.outbound, o.inbound, "", "", ""]
                       + [""] * 18 + ["", star, o.error or "sem voos", o.url])
        for i, it in enumerate(sorted(o.offers, key=lambda x: x["price_brl"]), 1):
            ev = it.get("eval") or {}
            w.writerow([o.ts, CABIN_PT[o.cabin], o.outbound, o.inbound, i, it.get("price_brl"),
                        ", ".join(it.get("airlines", []))]
                       + _leg_cols(it.get("outbound")) + _leg_cols(it.get("inbound"))
                       + [RISK_PT.get(ev.get("risk"), ""), _num(ev["event_margin_h"]) if "event_margin_h" in ev else "",
                          _num(ev.get("work_h", 0)),
                          ", ".join(ev.get("out_work_days", []) + ev.get("ret_work_days", [])),
                          ", ".join(ev.get("weekend_days", [])),
                          _num(ev["days_there"]) if "days_there" in ev else "",
                          "não verificada", star if i == 1 else "", o.error or "",
                          it.get("url") or o.url])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")
