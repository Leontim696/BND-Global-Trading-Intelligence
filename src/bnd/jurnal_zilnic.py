"""Jurnalul zilnic al testului (cerut de proprietar pe 3.12.2026): cât a câștigat sau pierdut DeepSeek în FIECARE zi,
fiecare tranzacție documentată și ce s-a întâmplat în ziua respectivă. Gratuit: doar registrul, prețurile și contul.

Două măsurători, separate cinstit:

1. **Portofoliul lui DeepSeek** (doar decizia lui, după roluri și levier): pe fiecare piață se ține poziția din ultimul
   vot, cu o miză fixă de ``STAKE`` $ virtuali × semnal (semnalul 2 = levier 2× = 200 $). Poziția se schimbă doar când
   se schimbă semnalul; câștigul zilei = mișcarea prețului pe pozițiile ținute. Prețurile sunt închiderile zilnice
   (ajustate la divizări: ITA 3:1 din noiembrie ar fi dat altfel +68% fals); intrarea și ieșirea sunt la închiderea
   zilei votului, aproape de deschiderea următoare, când execută contul real. Fără comisioane (ele apar în contul
   real, mai jos). O piață fără prețuri descărcate folosește prețul din registru.
2. **Contul unic** (contul virtual real, unde jumătate e regula și jumătate DeepSeek): valoarea contului pe zi și
   fiecare execuție, cu semnalul lui DeepSeek pe piața respectivă.

    python -m src.bnd.jurnal_zilnic --registry registry.sqlite --data-dir data [--account paper.sqlite] \
        --start 2026-12-03 --end 2026-12-17 --out-dir jurnal
"""

import argparse
import csv
import json
import sqlite3
import sys
from datetime import date, timedelta
from pathlib import Path

from . import council_roles
from .market_data import MarketDataError, load_csv

STAKE = 100.0
SIDE = {"BUY": 1, "SELL": -1, "HOLD": 0}
DIR = {1: "cumpărare (long)", -1: "vânzare (short)"}


def _ro(path):
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True)


def _days(start: date, end: date):
    d = start
    while d <= end:
        yield d
        d += timedelta(days=1)


def load_decisions(registry, start: date, end: date) -> dict:
    """{piață: {zi: decizie}} pentru fereastră. Semnalul: cel final (după roluri și levier); la testele vechi,
    votul lui DeepSeek din consiliul de 5."""
    db = _ro(registry)
    try:
        votes = {(r[0]): (r[1], r[2]) for r in db.execute(
            "SELECT decision_id, vote, confidence FROM votes WHERE agent='deepseek' AND stage='initial'")}
        rows = db.execute("SELECT id, symbol, price, meta FROM decisions WHERE substr(id, 1, 10) BETWEEN ? AND ?",
                          (start.isoformat(), end.isoformat())).fetchall()
    finally:
        db.close()
    out = {}
    for did, symbol, price, meta in rows:
        meta = json.loads(meta or "{}")
        if not council_roles.decided(meta):     # DeepSeek n-a răspuns (plafon atins): nu e o tranzacție
            continue
        vote, confidence = votes.get(did, (None, None))
        if meta.get("signal") is not None:
            signal, source = float(meta["signal"]), "decizia finală (DeepSeek + roluri)"
        elif vote is not None:
            signal, source = float(SIDE.get(vote, 0)), "votul lui DeepSeek"
        else:
            continue
        news = meta.get("news") or {}
        out.setdefault(symbol, {})[did[:10]] = {
            "day": did[:10], "market": symbol, "price": price, "signal": signal, "source": source,
            "vote": vote, "confidence": confidence, "leverage": meta.get("leverage") or 1.0,
            "rule": meta.get("bot_signal"), "blocked_by": news.get("blocked_by", []),
            "reduced_by": news.get("reduced_by", []), "news_items": news.get("items", 0),
            "events": news.get("events", 0), "roles": meta.get("roles") or {},
            "reason": (meta.get("reasons") or {}).get("deepseek", ""), "headlines": meta.get("headlines", []),
            "data_through": ((meta.get("trace") or {}).get("data_through") or did)[:10]}
    return out


def _closes(data_dir, market) -> dict:
    path = Path(data_dir) / f"{market}.csv"
    try:
        return {c.open_time.date().isoformat(): c.close for c in load_csv(path)} if path.exists() else {}
    except (MarketDataError, OSError, ValueError):
        return {}


def _close_on(closes: dict, day: str):
    """Ultima închidere până la ``day`` inclusiv (weekendurile bursiere păstrează vineri)."""
    best = None
    for d in closes:
        if d <= day and (best is None or d > best):
            best = d
    return (best, closes[best]) if best else (None, None)


def deepseek_book(decisions: dict, data_dir, start: date, end: date, stake: float = STAKE) -> dict:
    """Câștigul pe zi, pe piață, și tranzacțiile portofoliului lui DeepSeek."""
    daily = {d.isoformat(): {"pnl": 0.0, "by_market": {}, "open": 0, "gross": 0.0} for d in _days(start, end)}
    trades = []
    for market, by_day in decisions.items():
        closes = _closes(data_dir, market)
        pos = None                                  # {signal, qty, last, entry, opened, decision, pnl}
        for day in daily:
            dec = by_day.get(day)
            _, close = _close_on(closes, day)
            price = close if closes else (dec["price"] if dec else (pos["last"] if pos else None))
            if pos and price:
                pnl = pos["qty"] * (price - pos["last"])
                pos["pnl"] += pnl
                pos["last"] = price
                daily[day]["pnl"] += pnl
                daily[day]["by_market"][market] = daily[day]["by_market"].get(market, 0.0) + pnl
            if dec and price and (pos is None or dec["signal"] != pos["signal"]):
                if pos:
                    trades.append(_closed(pos, day, price, stake))
                    pos = None
                if dec["signal"]:
                    pos = {"signal": dec["signal"], "qty": dec["signal"] * stake / price, "last": price,
                           "entry": price, "opened": day, "decision": dec, "pnl": 0.0}
            if pos:
                daily[day]["open"] += 1
                daily[day]["gross"] += abs(pos["qty"] * pos["last"])
        if pos:
            trades.append({**_closed(pos, None, pos["last"], stake), "status": "deschisă"})
    total, curve = 0.0, []
    for day, row in daily.items():
        total += row["pnl"]
        row["cumulative"] = total
        curve.append((day, row["pnl"], total))
    trades.sort(key=lambda t: (t["opened"], t["market"]))
    return {"daily": daily, "trades": trades, "stake": stake}


def _closed(pos, day, price, stake):
    dec = pos["decision"]
    notional = abs(pos["signal"]) * stake
    return {"market": dec["market"], "opened": pos["opened"], "closed": day, "status": "închisă" if day else "deschisă",
            "direction": DIR[1 if pos["signal"] > 0 else -1], "signal": pos["signal"], "leverage": dec["leverage"],
            "stake": notional, "entry": pos["entry"], "exit": price, "pnl": pos["pnl"],
            "pnl_pct": 100 * pos["pnl"] / notional if notional else 0.0,
            "days": (date.fromisoformat(day) - date.fromisoformat(pos["opened"])).days if day else None,
            "confidence": dec["confidence"], "reason": dec["reason"], "source": dec["source"],
            "reduced_by": dec["reduced_by"], "headlines": dec["headlines"], "rule": dec["rule"]}


def day_facts(decisions: dict, day: str) -> dict:
    """Ce s-a întâmplat în consiliu în ziua respectivă."""
    decs = [by_day[day] for by_day in decisions.values() if day in by_day]
    roles = {}
    for d in decs:
        for agent, label in d["roles"].items():
            if label not in ("neîntrebat",):
                roles[agent] = label
    return {"votes": len(decs), "buy": sum(d["vote"] == "BUY" for d in decs),
            "sell": sum(d["vote"] == "SELL" for d in decs), "hold": sum(d["vote"] == "HOLD" for d in decs),
            "blocked": sorted((d["market"], d["vote"], d["blocked_by"]) for d in decs if d["blocked_by"]),
            "reduced": sorted((d["market"], d["reduced_by"]) for d in decs if d["reduced_by"]),
            "leveraged": sorted((d["market"], d["leverage"]) for d in decs if (d["leverage"] or 1) > 1),
            "news": sum(d["news_items"] or 0 for d in decs), "roles": roles,
            "events": max((d["events"] or 0 for d in decs), default=0)}


def account_days(path, start: date, end: date, decisions: dict) -> dict:
    """Contul unic pe zi: valoarea, schimbarea și execuțiile (cu semnalul lui DeepSeek pe piață)."""
    db = _ro(path)
    try:
        initial = db.execute("SELECT initial_capital FROM account").fetchone()[0]
        runs = [json.loads(p) for (p,) in db.execute("SELECT payload FROM journal WHERE kind='daily_run' ORDER BY id")]
        fills = db.execute("SELECT symbol, quantity, price, fee, reason, time FROM fills ORDER BY id").fetchall()
    finally:
        db.close()
    equity = {}
    for r in runs:
        equity[r["time"][:10]] = r["equity"]
    first = start.isoformat()
    prev = ([v for d, v in sorted(equity.items()) if d < first] or [initial])[-1]
    out = {}
    for d in _days(start, end):
        day = d.isoformat()
        rows = []
        for symbol, qty, price, fee, reason, time in fills:
            if str(time)[:10] != day:
                continue
            ordered = (d - timedelta(days=1)).isoformat()
            dec = _latest(decisions.get(symbol, {}), ordered)
            rows.append({"market": symbol, "side": "cumpără" if qty > 0 else "vinde", "qty": abs(qty),
                         "price": price, "value": abs(qty) * price, "fee": fee, "reason": reason,
                         "deepseek": dec["signal"] if dec else None})
        value = equity.get(day)
        out[day] = {"equity": value, "change": (value - prev) if value is not None else None,
                    "change_pct": 100 * (value / prev - 1) if value is not None and prev else None, "fills": rows}
        if value is not None:
            prev = value
    return out


def _latest(by_day: dict, day: str):
    keys = [k for k in by_day if k <= day]
    return by_day[max(keys)] if keys else None


# --- scrierea ---------------------------------------------------------------------------------------------------

def _n(x, digits=2, sign=False):
    return f"{x:{'+' if sign else ''},.{digits}f}".replace(",", "\u202f")


def _usd(x):
    return "–" if x is None else f"{_n(x, sign=True)} $"


def _p(x):
    return "–" if x is None else (f"{x:.4g}" if abs(x) < 1000 else _n(x))


def _cell(text, n=160):
    text = " ".join(str(text or "").split()).replace("|", "/")
    return text if len(text) <= n else text[:n - 1] + "…"


def day_section(day: str, book: dict, facts: dict, acc: dict | None) -> list:
    row = book["daily"][day]
    opened = [t for t in book["trades"] if t["opened"] == day]
    closed = [t for t in book["trades"] if t["closed"] == day]
    lines = [f"## {day}", "",
             f"**DeepSeek: {_usd(row['pnl'])}** în ziua asta (cumulat {_usd(row['cumulative'])}); "
             f"{row['open']} poziții ținute la final de zi, expunere {_n(row['gross'], 0)} $.", ""]
    if acc and acc.get(day, {}).get("equity") is not None:
        a = acc[day]
        lines += [f"**Contul unic:** {_n(a['equity'])} $ ({_usd(a['change'])}, {a['change_pct']:+.2f}%).", ""]
    elif acc:
        lines += ["**Contul unic:** fără rulare în ziua asta.", ""]
    lines.append("Ce s-a întâmplat:")
    if facts["votes"]:
        lines.append(f"- {facts['votes']} voturi: {facts['buy']} BUY, {facts['sell']} SELL, {facts['hold']} HOLD; "
                     f"{facts['news']} știri citite; evenimente cu impact mare în următoarele 5 zile: {facts['events']}.")
    else:
        lines.append("- Niciun vot în ziua asta (nu era zi de test, sau rularea nu a avut loc).")
    if facts["roles"]:
        lines.append("- Roluri: " + ", ".join(f"{a} = {r}" for a, r in sorted(facts["roles"].items())) + ".")
    for market, vote, who in facts["blocked"]:
        lines.append(f"- {market}: DeepSeek a vrut {vote}, intrarea a fost **blocată** de {', '.join(who)}.")
    for market, who in facts["reduced"]:
        lines.append(f"- {market}: poziție **redusă la jumătate** de {', '.join(who)}.")
    if facts["leveraged"]:
        lines.append("- Levier: " + ", ".join(f"{m} {l:g}×" for m, l in facts["leveraged"]) + ".")
    movers = sorted(row["by_market"].items(), key=lambda kv: kv[1])
    if movers:
        worst, best = movers[:3], movers[-3:][::-1]
        lines.append("- Cele mai mari câștiguri: " + (", ".join(f"{m} {_usd(v)}" for m, v in best if v > 0) or "–") + ".")
        lines.append("- Cele mai mari pierderi: " + (", ".join(f"{m} {_usd(v)}" for m, v in worst if v < 0) or "–") + ".")
    if opened:
        lines += ["", f"Tranzacții deschise ({len(opened)}):", "",
                  "| Piață | Direcție | Miză | Preț intrare | Încredere | Motivul lui DeepSeek | Știri |",
                  "|---|---|---:|---:|---:|---|---|"]
        for t in opened:
            conf = "–" if t["confidence"] is None else f"{t['confidence']:.2f}"
            note = f" (redusă de {', '.join(t['reduced_by'])})" if t["reduced_by"] else ""
            lines.append(f"| {t['market']} | {t['direction']}{note} | {t['stake']:.0f} $"
                         f"{' ×' + format(t['leverage'], 'g') if (t['leverage'] or 1) > 1 else ''} | {_p(t['entry'])} | "
                         f"{conf} | {_cell(t['reason']) or '–'} | {_cell('; '.join(t['headlines']), 120) or '–'} |")
    if closed:
        lines += ["", f"Tranzacții închise ({len(closed)}):", "",
                  "| Piață | Direcție | Deschisă | Preț intrare | Preț ieșire | Zile | Rezultat |",
                  "|---|---|---|---:|---:|---:|---:|"]
        for t in closed:
            lines.append(f"| {t['market']} | {t['direction']} | {t['opened']} | {_p(t['entry'])} | {_p(t['exit'])} | "
                         f"{t['days']} | {_usd(t['pnl'])} ({t['pnl_pct']:+.1f}%) |")
    if acc and acc.get(day, {}).get("fills"):
        fills = acc[day]["fills"]
        lines += ["", f"Execuții în contul unic ({len(fills)}, ordinele date în seara precedentă):", "",
                  "| Piață | Sens | Cantitate | Preț | Valoare | Comision | Semnalul lui DeepSeek |",
                  "|---|---|---:|---:|---:|---:|---:|"]
        for f in fills:
            ds = "–" if f["deepseek"] is None else f"{f['deepseek']:+g}"
            lines.append(f"| {f['market']} | {f['side']} | {f['qty']:.6g} | {_p(f['price'])} | {_n(f['value'])} $ | "
                         f"{f['fee']:.2f} $ | {ds} |")
    return lines + [""]


def render(book: dict, decisions: dict, acc: dict | None, start: date, end: date, title: str) -> tuple[str, dict]:
    days = list(book["daily"])
    wins = sum(1 for d in days if book["daily"][d]["pnl"] > 0)
    losses = sum(1 for d in days if book["daily"][d]["pnl"] < 0)
    closed = [t for t in book["trades"] if t["status"] == "închisă"]
    lines = [f"# {title}", "",
             f"Fereastra {start.isoformat()} – {end.isoformat()} (UTC). Bani virtuali. Miza: {book['stake']:.0f} $ pe "
             "tranzacție × semnal (levierul 2× = dublu). Metoda: `src/bnd/jurnal_zilnic.py`.", "",
             f"**Total DeepSeek: {_usd(days and book['daily'][days[-1]]['cumulative'])}**; zile pe plus {wins}, "
             f"pe minus {losses}; tranzacții închise {len(closed)} (câștigătoare "
             f"{sum(t['pnl'] > 0 for t in closed)}), deschise acum {len(book['trades']) - len(closed)}.", "",
             *(["Contul unic e evaluat la rularea de seară (22:25 UTC), pe ultima zi încheiată, deci mișcările lui apar de "
                "obicei cu o zi după cele ale lui DeepSeek din tabel.", ""] if acc else []),
             "## Pe zile", "",
             "| Zi | DeepSeek azi | DeepSeek cumulat | Poziții | Deschise | Închise | Blocate | Levier |"
             + (" Contul unic | Schimbare cont |" if acc else ""),
             "|---|---:|---:|---:|---:|---:|---:|---:|" + ("---:|---:|" if acc else "")]
    per_day = {}
    for day in days:
        r = book["daily"][day]
        facts = day_facts(decisions, day)
        per_day[day] = facts
        row = (f"| {day} | {_usd(r['pnl'])} | {_usd(r['cumulative'])} | {r['open']} | "
               f"{sum(t['opened'] == day for t in book['trades'])} | {sum(t['closed'] == day for t in book['trades'])} | "
               f"{len(facts['blocked'])} | {len(facts['leveraged'])} |")
        if acc:
            a = acc.get(day, {})
            row += (f" {_n(a['equity'])} $ | {_usd(a['change'])} |" if a.get("equity") is not None
                    else " – | – |")
        lines.append(row)
    lines.append("")
    sections = {}
    for day in reversed(days):
        sec = day_section(day, book, per_day[day], acc)
        sections[day] = sec
        lines += sec
    return "\n".join(lines), {d: "\n".join([f"# {title}: ziua {d}", ""] + s) for d, s in sections.items()}


def write(out_dir, text: str, days: dict, book: dict) -> None:
    out = Path(out_dir)
    (out / "zile").mkdir(parents=True, exist_ok=True)
    (out / "JURNAL.md").write_text(text, encoding="utf-8")
    for day, body in days.items():
        (out / "zile" / f"{day}.md").write_text(body, encoding="utf-8")
    with open(out / "zile.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["zi", "deepseek_pnl_usd", "deepseek_cumulat_usd", "pozitii", "expunere_usd"])
        for day, r in book["daily"].items():
            w.writerow([day, f"{r['pnl']:.2f}", f"{r['cumulative']:.2f}", r["open"], f"{r['gross']:.2f}"])
    with open(out / "tranzactii.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["piata", "deschisa", "inchisa", "stare", "directie", "semnal", "miza_usd", "pret_intrare",
                    "pret_iesire", "zile", "rezultat_usd", "rezultat_pct", "incredere", "redusa_de", "motiv", "stiri"])
        for t in book["trades"]:
            w.writerow([t["market"], t["opened"], t["closed"] or "", t["status"], t["direction"], t["signal"],
                        f"{t['stake']:.2f}", t["entry"], t["exit"], t["days"] if t["days"] is not None else "",
                        f"{t['pnl']:.2f}", f"{t['pnl_pct']:.2f}", t["confidence"] if t["confidence"] is not None else "",
                        ",".join(t["reduced_by"]), _cell(t["reason"], 300), _cell("; ".join(t["headlines"]), 300)])


def main(argv=None) -> int:
    from .test_window import TESTS
    p = argparse.ArgumentParser(prog="jurnal_zilnic")
    p.add_argument("--registry", required=True)
    p.add_argument("--data-dir", required=True)
    p.add_argument("--account", help="paper.sqlite al contului unic (opțional)")
    p.add_argument("--start", help="implicit începutul ultimului test")
    p.add_argument("--end", help="implicit azi sau sfârșitul testului, care e mai devreme")
    p.add_argument("--stake", type=float, default=STAKE)
    p.add_argument("--title", default="Jurnalul zilnic al testului DeepSeek + roluri")
    p.add_argument("--out-dir", required=True)
    args = p.parse_args(argv)
    test = TESTS[-1]
    start = date.fromisoformat(args.start) if args.start else test.start
    end = date.fromisoformat(args.end) if args.end else min(test.end, date.today())
    if end < start:
        print("Testul nu a început încă: nimic de scris.")
        return 0
    try:
        decisions = load_decisions(args.registry, start, end)
        book = deepseek_book(decisions, args.data_dir, start, end, args.stake)
        acc = account_days(args.account, start, end, decisions) if args.account and Path(args.account).exists() else None
    except (sqlite3.Error, OSError, KeyError, ValueError) as exc:
        print(f"Jurnalul nu se poate genera: {exc}", file=sys.stderr)
        return 1
    text, days = render(book, decisions, acc, start, end, args.title)
    write(args.out_dir, text, days, book)
    last = list(book["daily"])[-1]
    print(f"{last}: DeepSeek {_usd(book['daily'][last]['pnl'])} azi, {_usd(book['daily'][last]['cumulative'])} cumulat")
    return 0


if __name__ == "__main__":
    sys.exit(main())
