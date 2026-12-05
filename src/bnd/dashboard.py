"""Datele pentru aplicația de pe telefon: cele trei conturi virtuale și consiliul AI.

Citește (doar citire) conturile SQLite și registrul consiliului din folderele
date și scrie un singur JSON, apoi îl pune în șablonul HTML al aplicației.
Nimic de aici nu tranzacționează și nu cheamă servicii externe.

    python -m src.bnd.dashboard --paper d1 --crypto d2 --ai d3 --council d4 \\
        --template src/bnd/dashboard_template.html --out aplicatie.html
"""

import argparse
import json
import sqlite3
import sys
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from .decision_registry import DecisionRegistry
from .splits import looks_like_split
from . import chart_data, council_analytics, crypto50, formations, market_groups, model_registry, test_window
from .paper_engine import PaperEngine, PaperEngineError
from .reconcile import reconcile

ACCOUNTS = (("paper", "Reguli matematice (vechi, arhivat)", "Contul vechi pe reguli, oprit pe 1.11 fără tranzacții"),
            ("crypto", "Cripto (AI)", "Consiliul AI pe 5 monede"),
            ("ai", "AI unificat", "Consiliul AI pe 13 piețe"),
            ("rls", "Reguli long/short", "Reguli cu short și leverage"),
            ("unic", "Cont unic", "Regulile și consiliul AI amestecate, long și short"),
            ("control", "Reguli matematice", "Identic cu contul unic, dar doar regulile, fără consiliul AI (din 3.11.2026)"))


STALE_AFTER = timedelta(hours=36)
ARCHIVED = {"paper", "crypto", "ai", "rls"}      # conturile vechi, oprite la 1.11.2026 (înlocuite de „unic”)
LOW_BALANCE_USD = 2.0
KEY_LIMIT_USD = 10.0
# Ancora confirmată de proprietar pe 2026-11-01, după ce a încărcat 30 $ la OpenRouter: din cheie
# rămân 37,97 $, când registrul consiliului arăta 0.36590888092 $ cheltuiți. De aici, rămasul scade cu ce se
# adaugă în registru după acel moment. (Ancora anterioară: 8,05 $ pe 2026-10-31.)
ANCHOR_REMAINING_USD = Decimal("37.97")
ANCHOR_LEDGER_USD = Decimal("0.36590888092")
WATCHED = {"Consiliul AI în umbră": "consiliul AI", "Cont unic (virtual)": "contul unic",
           "Arhivă date de piață": "arhivei de date", "Date macro și context (arhivă)": "colectării de date macro",
           "Smart-Money (colector walleturi)": "colectorului smart-money",
           "Smart-Money descoperire de walleturi": "descoperirii smart-money"}
DRAWDOWN_ALERT_PCT = 5.0           # scădere față de vârful contului, de la care se trimite o alertă


def read_account(folder, key: str, title: str, subtitle: str, quotes: dict | None = None) -> dict:
    path = Path(folder) / "paper.sqlite" if folder else None
    base = {"key": key, "title": title, "subtitle": subtitle, "archived": key in ARCHIVED}
    if not path or not path.exists():
        return {**base, "exists": False}
    try:
        engine = PaperEngine.open(path)
    except PaperEngineError:
        return {**base, "exists": False}
    try:
        summary = engine.summary()
        account_row = engine.account()
        settings_rows = engine.journal("runner_settings")
        settings = settings_rows[-1]["payload"] if settings_rows else {}
        daily = engine.journal("daily_run")
        weights = daily[-1]["payload"].get("weights", {}) if daily else {}
        longs = sum(v for v in weights.values() if v > 0)
        shorts = -sum(v for v in weights.values() if v < 0)
        checked = reconcile(engine)
        history = [{"t": e["payload"]["time"], "equity": e["payload"]["equity"]}
                   for e in engine.journal("daily_run")]
        positions, live_equity, live_used = [], summary["equity"], 0
        for p in engine.positions():
            mark = engine.mark(p["symbol"])
            close = mark["price"] if mark else p["avg_price"]
            last = close
            quote = (quotes or {}).get(p["symbol"])
            # Un preț live de exact 2, 3, 4… ori diferit față de ultima închidere e aproape sigur un split încă
            # neprocesat de motor (5.11, ITA): nu-l folosim, altfel apare un câștig sau o pierdere falsă până la rulare.
            if quote and quote[0] > 0 and looks_like_split(close, float(quote[0])):
                quote = None
            if quote and quote[0] > 0:
                last = float(quote[0])
                live_equity += p["quantity"] * (last - close)
                live_used += 1
            positions.append({"symbol": p["symbol"], "group": market_groups.group_of(p["symbol"]),
                              "quantity": p["quantity"],
                              "avg": p["avg_price"], "last": last, "close": close,
                              "value": p["quantity"] * last,
                              "pnl": (last - p["avg_price"]) * p["quantity"],
                              "stop": p["stop_loss"]})
        held = {p["symbol"]: p["quantity"] for p in engine.positions()}
        orders = []
        for o in summary["open_orders"]:
            closing = bool(o["reduce_only"]) or (held.get(o["symbol"], 0) > 0 and o["side"] == "SELL"
                                                 and o["quantity"] <= held[o["symbol"]] + 1e-9) \
                or (held.get(o["symbol"], 0) < 0 and o["side"] == "BUY"
                    and o["quantity"] <= -held[o["symbol"]] + 1e-9)
            kind = "închide" if closing else ("long" if o["side"] == "BUY" else "short")
            orders.append({"symbol": o["symbol"], "group": market_groups.group_of(o["symbol"]),
                           "side": o["side"], "quantity": o["quantity"],
                           "status": o["status"], "kind": kind})
        return {**base, "exists": True, "currency": summary["currency"],
                "initial": summary["initial_capital"], "equity": summary["equity"],
                "cash": summary["cash"], "profit": summary["net_profit"],
                "leverage": summary["gross_leverage"], "kill_switch": summary["kill_switch"],
                "kill_reason": summary["kill_reason"], "fills": summary["fills"],
                "history": history[-60:], "positions": positions, "orders": orders,
                "live_equity": live_equity, "live": bool(live_used),
                "peak": account_row["peak_equity"],
                "rules": {"strategy": settings.get("strategy"), "shorts": not settings.get("no_shorts", False),
                          "max_leverage": settings.get("max_leverage"),
                          "target_vol": settings.get("portfolio_vol"),
                          "financing": settings.get("financing")},
                "plan": {"long": longs, "short": shorts, "gross": longs + shorts, "net": longs - shorts,
                         "weights": {k: round(v, 5) for k, v in weights.items() if abs(v) > 1e-6}},
                "limits": {"max_drawdown_pct": engine.limits().max_drawdown_pct,
                           "max_daily_loss_pct": engine.limits().max_daily_loss_pct,
                           "max_leverage": settings.get("max_leverage"),
                           "max_position_pct": 100 * settings["max_weight"] if settings.get("max_weight") else None,
                           "max_sector_pct": settings.get("max_sector"),
                           "target_vol_pct": settings.get("portfolio_vol")},
                "drawdown_pct": 100 * (1 - live_equity / account_row["peak_equity"])
                if account_row["peak_equity"] > 0 and live_equity < account_row["peak_equity"] else 0.0,
                "reconciled": checked["ok"],
                "costs_total": checked["costs"]["total"],
                "last_run": history[-1]["t"] if history else None}
    finally:
        engine.close()


def _read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def read_formations(folder, quotes: dict | None = None, registry=None) -> list:
    """Conturile-umbră „Formații AI” (ramura formatii-ai), pe scurt, pentru clasament, plus scorul provizoriu
    din voturile consiliului față de prețurile de acum (date reale din prima zi)."""
    have_accounts = bool(folder) and Path(folder).is_dir()
    have_registry = bool(registry) and Path(registry).exists()
    if not have_accounts and not have_registry:
        return []
    prices = {k: v for k, v in (quotes or {}).items()}
    out = []
    for f in formations.FORMATIONS:
        a = read_account(Path(folder) / f["key"], f["key"], f["title"], "", quotes) if have_accounts else {}
        row = {"key": f["key"], "point": f["point"], "title": f["title"], "rules": f["rules"],
               "members": list(f["members"]), "exists": a.get("exists", False),
               "score": formations.vote_score(str(registry), prices, f) if have_registry else None}
        if a.get("exists"):
            history = a["history"]
            row.update({"initial": a["initial"], "equity": a["equity"], "live_equity": a["live_equity"],
                        "live": a["live"], "drawdown_pct": a["drawdown_pct"], "leverage": a["leverage"],
                        "positions": len(a["positions"]), "longs": sum(p["quantity"] > 0 for p in a["positions"]),
                        "shorts": sum(p["quantity"] < 0 for p in a["positions"]), "fills": a["fills"],
                        "kill_switch": a["kill_switch"], "start": history[0]["t"] if history else None,
                        "orders": len(a["orders"]),
                        "history": [{"t": h["t"], "equity": h["equity"]} for h in history]})
        out.append(row)
    return out


def read_intraday(folder, quotes: dict | None = None, limit: int = 15) -> dict:
    """Conturile intraday la 10 minute (ramura intraday, 5.11): valoarea, pozițiile și ultimele tranzacții."""
    from . import intraday_live
    root = Path(folder) if folder else None
    if not root or not root.is_dir():
        return {"exists": False}
    status = _read_json(root / "status.json") or {}
    accounts = []
    for key, title in intraday_live.ACCOUNTS.items():
        a = read_account(root / key, key, title, "", quotes)
        row = {"key": key, "title": title, "exists": a.get("exists", False),
               "error": (status.get("accounts", {}).get(key) or {}).get("error")}
        if a.get("exists"):
            engine = PaperEngine.open(root / key / "paper.sqlite")
            try:
                fills = engine.fills()
                runs = engine.journal("intraday_run")
            finally:
                engine.close()
            row.update({"initial": a["initial"], "equity": a["equity"], "live_equity": a["live_equity"],
                        "drawdown_pct": a["drawdown_pct"], "leverage": a["leverage"],
                        "positions": len(a["positions"]),
                        "longs": sum(p["quantity"] > 0 for p in a["positions"]),
                        "shorts": sum(p["quantity"] < 0 for p in a["positions"]),
                        "fills": len(fills), "exits": {r: sum(f["reason"] == r for f in fills)
                                                       for r in ("take_profit", "stop_loss")},
                        "start": runs[0]["payload"]["time"] if runs else None,
                        "last_run": runs[-1]["payload"]["time"] if runs else None,
                        "trades": [{"t": f["time"], "symbol": f["symbol"], "qty": f["quantity"],
                                    "price": f["price"], "reason": f["reason"]} for f in fills[-limit:]][::-1]})
        accounts.append(row)
    return {"exists": True, "time": status.get("time"), "markets": status.get("markets_with_bars"),
            "errors": len(status.get("fetch_errors") or {}), "accounts": accounts}


def read_council(folder, balance: dict | None = None, now: datetime | None = None) -> dict:
    path = Path(folder) / "registry.sqlite" if folder else None
    if not path or not path.exists():
        return {"exists": False}
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        days = [r[0] for r in db.execute(
            "SELECT DISTINCT substr(id, 1, 10) d FROM decisions ORDER BY d DESC LIMIT 1")]
        if not days:
            return {"exists": True, "day": None, "markets": [], "costs": read_costs(folder, balance, now)}
        day = days[0]
        markets = []
        for decision_id, symbol, vote, price in db.execute(
                "SELECT id, symbol, vote, price FROM decisions WHERE id LIKE ? ORDER BY symbol",
                (day + ":%",)):
            votes = {agent: v for agent, v in db.execute(
                "SELECT agent, vote FROM votes WHERE decision_id = ? AND stage = 'final'",
                (decision_id,))}
            info = json.loads(db.execute("SELECT meta FROM decisions WHERE id = ?",
                                         (decision_id,)).fetchone()[0] or "{}")
            conf = {agent: round(c, 2) for agent, c in db.execute(
                "SELECT agent, confidence FROM votes WHERE decision_id = ? AND stage = 'final'", (decision_id,))}
            net = sum({"BUY": 1, "SELL": -1}.get(v, 0) for v in votes.values())
            markets.append({"symbol": symbol, "decision": vote, "price": price, "votes": votes, "conf": conf,
                            "net": net, "bot": info.get("bot_signal") or 0,
                            "group": market_groups.group_of(symbol)})
        history = council_history(db, day)
        settled = db.execute("SELECT COUNT(*) FROM decisions WHERE settled_at IS NOT NULL"
                             ).fetchone()[0]
        total = db.execute("SELECT COUNT(*) FROM decisions").fetchone()[0]
    finally:
        db.close()
    registry = DecisionRegistry(path)
    return {"exists": True, "day": day, "markets": markets, "settled": settled, "history": history,
            "decisions": total, "comparison": registry.comparison(),
            "agents": registry.performance()["agents"], "costs": read_costs(folder, balance, now, day),
            "models": model_registry.build(path, Path(folder) / "costs.sqlite")["agents"],
            "last_round": last_round(path), "analysis": analysis_summary(path)}


HISTORY_DAYS = 14


def council_history(db, day: str) -> dict:
    """Pulsul consiliului pe zile (doar citire): pe zi câte piețe spre cumpărare/vânzare/neutru/dezacord, plus
    înclinația netă a fiecărei piețe în ultimele zile și piețele care și-au schimbat partea față de ziua precedentă."""
    first = (datetime.fromisoformat(day) - timedelta(days=HISTORY_DAYS - 1)).date().isoformat()
    cells: dict = {}
    for decision_id, vote in db.execute(
            "SELECT d.id, v.vote FROM decisions d JOIN votes v ON v.decision_id = d.id AND v.stage = 'final' "
            "WHERE substr(d.id, 1, 10) >= ?", (first,)):
        d, symbol = decision_id[:10], decision_id[11:]
        cell = cells.setdefault((d, symbol), {"net": 0, "buy": False, "sell": False})
        if vote == "BUY":
            cell["net"] += 1
            cell["buy"] = True
        elif vote == "SELL":
            cell["net"] -= 1
            cell["sell"] = True
    days = sorted({d for d, _ in cells})
    summary = []
    for d in days:
        rows = [c for (dd, _), c in cells.items() if dd == d]
        summary.append({"day": d, "n": len(rows), "up": sum(c["net"] > 0 for c in rows),
                        "down": sum(c["net"] < 0 for c in rows), "split": sum(c["buy"] and c["sell"] for c in rows)})
    series = {}
    for (d, symbol), c in cells.items():
        series.setdefault(symbol, {})[d] = c["net"]
    flips = []
    if len(days) >= 2:
        today, before = days[-1], days[-2]
        sign = lambda x: (x > 0) - (x < 0)
        for symbol, by_day in series.items():
            if today in by_day and before in by_day and sign(by_day[today]) != sign(by_day[before]):
                flips.append({"symbol": symbol, "group": market_groups.group_of(symbol),
                              "before": by_day[before], "now": by_day[today]})
        flips.sort(key=lambda f: -abs(f["now"] - f["before"]))
    return {"days": summary, "series": {s: [by_day.get(d) for d in days] for s, by_day in series.items()},
            "series_days": days, "flips": flips[:20], "flips_between": [days[-2], days[-1]] if len(days) >= 2 else None}


def analysis_summary(path) -> dict:
    """Rezumat scurt al analizei agenților (doar citire) pentru aplicație."""
    try:
        full = council_analytics.analyse(path)
    except Exception:          # analiza nu are voie să strice aplicația
        return {}
    oos = full["out_of_sample"]
    return {"enough_data": full["enough_data"], "note": full["note"],
            "overconfidence": {a: v["overconfidence"] for a, v in full["agents"].items()
                               if v["overconfidence"] is not None},
            "alpha": {k: full["alpha"][k] for k in ("raw", "alpha_next")},
            "oos": {"evaluated": oos["evaluated"], "note": oos.get("note"),
                    "verdict": oos.get("verdict")}}


def last_round(path) -> dict:
    """Starea fiecărui agent în ultima zi analizată, din urma analizelor.

    4.12.2026: în consiliul cu roluri un AI nu e întrebat pe piețele unde rolul lui nu are material („neintrebat”) și
    pe 3.12 plafonul zilei a oprit apelurile pe 40 de piețe („skipped_budget”). Ambele se numărau ca „eșecuri”, iar
    aplicația arăta toți cei cinci AI ca stricați. Acum: ``failed`` = doar apelurile care chiar au eșuat,
    ``skipped`` = sărite pentru plafon, „neintrebat” nu se numără. Se citesc toate piețele zilei (nu doar 60)."""
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        last = db.execute("SELECT id FROM decisions ORDER BY id DESC LIMIT 1").fetchone()
        rows = db.execute("SELECT id, meta FROM decisions WHERE substr(id, 1, 10) = ?",
                          (last[0][:10],)).fetchall() if last else []
    finally:
        db.close()
    if not rows:
        return {}
    day = rows[0][0][:10]
    state: dict = {}
    for _, meta in rows:
        for agent, a in (json.loads(meta or "{}").get("trace") or {}).get("agents", {}).items():
            status = a.get("status")
            if status == "neintrebat":
                continue
            cell = state.setdefault(agent, {"ok": 0, "failed": 0, "skipped": 0, "latency": []})
            cell["ok" if status == "ok" else "skipped" if status == "skipped_budget" else "failed"] += 1
            if a.get("latency_s") is not None:
                cell["latency"].append(a["latency_s"])
    return {"day": day, "agents": {k: {"ok": v["ok"], "failed": v["failed"], "skipped": v["skipped"],
                                         "mean_latency_s": sum(v["latency"]) / len(v["latency"]) if v["latency"] else None}
                                   for k, v in state.items()}}


BALANCE_MAX_AGE = timedelta(hours=8)


def live_balance(balance: dict | None, now: datetime) -> float | None:
    """Soldul real de la OpenRouter, dacă citirea e recentă și reușită; altfel None."""
    if not balance or not balance.get("ok") or balance.get("effective_remaining") is None:
        return None
    try:
        age = now - datetime.fromisoformat(balance["time"])
    except (KeyError, ValueError):
        return None
    return float(balance["effective_remaining"]) if timedelta(0) <= age <= BALANCE_MAX_AGE else None


def read_costs(folder, balance: dict | None = None, now: datetime | None = None,
               day: str | None = None) -> dict | None:
    """Cât a cheltuit consiliul (registrul de costuri), cât într-o zi anume (`day`) și cât a rămas din cheie."""
    path = Path(folder) / "costs.sqlite"
    if not path.exists():
        return None
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        rows = db.execute("SELECT cost_usd, timestamp FROM usage_records").fetchall()
    finally:
        db.close()
    spent = sum(Decimal(cost) for cost, _ in rows)
    today = datetime.now(timezone.utc).date().isoformat()
    spent_today = sum(Decimal(cost) for cost, stamp in rows if stamp[:10] == today)
    remaining = float(ANCHOR_REMAINING_USD - (spent - ANCHOR_LEDGER_USD))
    real = live_balance(balance, now or datetime.now(timezone.utc))
    spent_day = sum(Decimal(cost) for cost, stamp in rows if day and stamp[:10] == day)
    return {"spent": float(spent), "today": float(spent_today), "day": float(spent_day), "limit": KEY_LIMIT_USD,
            "remaining": real if real is not None else remaining,
            "source": "openrouter" if real is not None else "estimare",
            "balance_time": balance.get("time") if real is not None else None}


def alerts_from(accounts: list, runs: list | None, now: datetime) -> list:
    """Texte scurte despre ce cere atenție: opriri de siguranță, date vechi, rulări eșuate."""
    found = []
    for a in accounts:
        if not a.get("exists"):
            continue
        if a.get("reconciled") is False:
            found.append(f"{a['title']}: discrepanță contabilă (reconcilierea independentă nu se potrivește)")
        if a["kill_switch"]:
            found.append(f"{a['title']}: oprire de siguranță activă ({a['kill_reason']})")
        if a["key"] not in ARCHIVED and (a.get("drawdown_pct") or 0) >= DRAWDOWN_ALERT_PCT:
            found.append(f"{a['title']}: scădere de {a['drawdown_pct']:.1f}% față de vârf")
        last = a.get("last_run")
        if a["key"] not in ARCHIVED and last and now - datetime.fromisoformat(last) > STALE_AFTER:
            found.append(f"{a['title']}: ultima rulare e mai veche de 36 de ore")
    latest = {}
    for run in sorted(runs or [], key=lambda r: r.get("createdAt", "")):
        if run.get("event") == "schedule":
            latest[run.get("workflowName")] = run
    for name, run in latest.items():
        if name in WATCHED and run.get("conclusion") not in ("success", "", None, "skipped"):
            found.append(f"Ultima rulare programată a {WATCHED[name]} a eșuat ({run['conclusion']})")
    return found


def collect(paper=None, crypto=None, ai=None, council=None, now: datetime | None = None,
            quotes: dict | None = None, runs: list | None = None, top50=None,
            balance: dict | None = None, rls=None, unic=None, exposure: dict | None = None,
            charts=None, reasons=None, control=None, formations_dir=None, intraday_dir=None,
            journal_dir=None, roles_config=None, roles_state=None) -> dict:
    now = now or datetime.now(timezone.utc)
    folders = {"paper": paper, "crypto": crypto, "ai": ai, "rls": rls, "unic": unic, "control": control}
    prices = (quotes or {}).get("quotes", {})
    accounts = [read_account(folders[k], k, t, s, prices) for k, t, s in ACCOUNTS]
    for account in accounts:
        if account["key"] == "unic" and account.get("exists") and exposure and "error" not in exposure:
            account["exposure"] = exposure
    council_dir = council
    council = read_council(council, balance, now)
    if council.get("exists"):
        council["reasons"] = chart_data.council_reasons(reasons, council.get("day"))
    alerts = alerts_from(accounts, runs, now)
    quotes_time = (quotes or {}).get("time")
    if quotes_time and now - datetime.fromisoformat(quotes_time) > timedelta(hours=6):
        alerts.append("Prețurile de acum sunt mai vechi de 6 ore (feed întârziat)")
    for agent, cell in (council.get("last_round") or {}).get("agents", {}).items() if council.get("exists") else []:
        if cell["failed"]:
            alerts.append(f"Agentul {agent} a eșuat la {cell['failed']} piețe în ultima rundă")
    skipped = max((c.get("skipped", 0) for c in ((council.get("last_round") or {}).get("agents") or {}).values()),
                  default=0) if council.get("exists") else 0
    if skipped:
        alerts.append(f"Plafonul zilnic de cost a fost atins în ultima rundă: apeluri sărite pe până la {skipped} piețe")
    costs = council.get("costs") if council.get("exists") else None
    if costs and costs["remaining"] < LOW_BALANCE_USD:
        alerts.append(f"Soldul cheii AI e mic: au mai rămas {costs['remaining']:.2f} $. Reîncarc-o.")
    eurusd = prices.get("EURUSD")
    eurron = prices.get("EURRON")
    fx = {"eurusd": float(eurusd[0]), "time": eurusd[1]} if eurusd and eurusd[0] > 0 else None
    if fx and eurron and eurron[0] > 0:
        fx["eurron"] = float(eurron[0])
        fx["usdron"] = fx["eurron"] / fx["eurusd"]
    events = events_from(accounts, council if council.get("exists") else None, now)
    chart_series = chart_data.candles(charts)
    symbols = set(chart_series) | {m["symbol"] for m in council.get("markets", [])} if council.get("exists") else set(chart_series)
    for a in accounts:
        symbols |= set((a.get("plan") or {}).get("weights", {})) | {p["symbol"] for p in a.get("positions", [])}
    return {"generated": now.isoformat(timespec="minutes"), "events": events, "fx": fx, "groups": market_groups.labels(),
            "top50": crypto50.summary(top50) if top50 and Path(top50).exists() else [],
            "quotes_time": quotes_time, "system": system_status(runs),
            "schedule": SCHEDULE, "test": test_info(now),
            "journal": read_journal(journal_dir, prices=prices, prices_time=quotes_time, closes=_day_closes(chart_series)), "roles": read_roles(roles_config, roles_state),
            "accounts": accounts, "council": council, "alerts": alerts,
            "independenta_ai": _read_json(Path(formations_dir) / "ortogonalitate.json") if formations_dir else None,
            "formations": read_formations(formations_dir, prices,
                                          Path(council_dir) / "registry.sqlite" if council_dir else None),
            "intraday": read_intraday(intraday_dir, prices),
            "charts": chart_series, "group_of": {s: market_groups.group_of(s) for s in sorted(symbols)}}


# Orele rulărilor zilnice (UTC), aceleași ca în cron-urile workflow-urilor; aplicația numără timpul până la următoarea.
SCHEDULE = [{"name": "Consiliul AI", "utc": "21:40"}, {"name": "Cont unic", "utc": "22:25"}]
OLD_TEST_MILESTONES = [{"date": "2026-11-06", "label": "Comparație intermediară"},
                       {"date": "2026-11-17", "label": "Raport preliminar"},
                       {"date": "2026-11-30", "label": "Sfârșitul testului"},
                       {"date": "2026-12-01", "label": "Raport final"}]


def test_info(now: datetime | None = None) -> dict:
    """Testul activ sau ultimul încheiat (test_window), pentru panoul „Test” al aplicației."""
    test = test_window.latest((now or datetime.now(timezone.utc)).date())
    if test.start == date(2026, 10, 31):
        milestones = OLD_TEST_MILESTONES
    else:
        milestones = [{"date": (test.start + timedelta(days=5)).isoformat(), "label": "Se închid primele decizii"},
                      {"date": test.end.isoformat(), "label": "Sfârșitul testului"},
                      {"date": test.report_day().isoformat(), "label": "Raport final"}]
    return {"name": test.name, "start": test.start.isoformat(), "end": test.end.isoformat(),
            "report": test.report_day().isoformat(), "milestones": milestones, "council": test.council,
            "days": test.days}


def _day_closes(series: dict) -> dict:
    """{piață: {zi: închidere}} din seriile graficelor (chart_data: s = prima zi, d = zile de la s, c = închideri)."""
    out = {}
    for market, s in (series or {}).items():
        try:
            start = date.fromisoformat(s["s"])
            out[market] = {(start + timedelta(days=d)).isoformat(): c for d, c in zip(s["d"], s["c"])}
        except (KeyError, TypeError, ValueError):
            continue
    return out


def read_journal(folder, limit_trades: int = 400, prices: dict | None = None, prices_time: str | None = None,
                 closes: dict | None = None) -> dict:
    """Jurnalul zilnic al lui DeepSeek (``jurnal_zilnic``, ramura cont-unic): câștigul pe zi și tranzacțiile.

    5.12.2026: jurnalul se scrie doar după rularea de seară a contului (pe închiderile zilnice), așa că între rulări
    pozițiile deschise apar cu 0. Cu ``prices`` ({piață: [preț, oră]}, quotes.json) se adaugă și valoarea de acum.
    Votul e seara, deci jurnalul scris imediat după vot pune intrarea la închiderea zilei anterioare (lumânarea zilei nu
    e gata); la rularea următoare intrarea devine închiderea zilei votului. ``closes`` ({piață: {zi: închidere}}) face
    aceeași corecție aici, ca valoarea de acum să nu includă mișcarea de dinaintea votului."""
    import csv
    base = Path(folder) if folder else None
    if not base or not (base / "zile.csv").exists():
        return {"exists": False}
    try:
        with open(base / "zile.csv", encoding="utf-8") as f:
            days = [{"day": r["zi"], "pnl": float(r["deepseek_pnl_usd"]), "cum": float(r["deepseek_cumulat_usd"]),
                     "open": int(r["pozitii"]), "gross": float(r["expunere_usd"])} for r in csv.DictReader(f)]
        trades = []
        if (base / "tranzactii.csv").exists():
            with open(base / "tranzactii.csv", encoding="utf-8") as f:
                for r in csv.DictReader(f):
                    trades.append({"market": r["piata"], "opened": r["deschisa"], "closed": r["inchisa"] or None,
                                   "open": r["stare"] != "închisă", "side": 1 if float(r["semnal"]) > 0 else -1,
                                   "signal": float(r["semnal"]), "stake": float(r["miza_usd"]),
                                   "entry": float(r["pret_intrare"]), "exit": float(r["pret_iesire"] or 0) or None,
                                   "days": int(r["zile"]) if r["zile"] else None, "pnl": float(r["rezultat_usd"]),
                                   "pct": float(r["rezultat_pct"]),
                                   "conf": float(r["incredere"]) if r["incredere"] else None,
                                   "reduced": r["redusa_de"], "reason": r["motiv"][:220], "news": r["stiri"][:160]})
    except (OSError, KeyError, ValueError) as exc:
        return {"exists": False, "error": f"jurnalul nu se poate citi: {exc}"}
    live_total, live_n = 0.0, 0
    for t in trades:
        quote = (prices or {}).get(t["market"]) if t["open"] else None
        if quote and t["entry"]:
            entry, mark, base = t["entry"], t["exit"] or t["entry"], t["pnl"]   # ultimul preț din jurnal
            fixed = (closes or {}).get(t["market"], {}).get(t["opened"])
            if fixed and days and t["opened"] == days[-1]["day"]:
                entry, mark, base = fixed, fixed, 0.0               # intrarea reală: închiderea zilei votului
                t["entry"] = fixed
            t["now"] = base + t["side"] * t["stake"] / entry * (quote[0] - mark)   # miza = |semnal| × 100 $
            t["now_pct"] = 100 * t["now"] / t["stake"] if t["stake"] else 0.0
            live_total += t["now"] - t["pnl"]
            live_n += 1
    trades.sort(key=lambda t: (t["closed"] or "9999", t["opened"]), reverse=True)
    closed = [t for t in trades if not t["open"]]
    return {"exists": bool(days), "days": days, "trades": trades[:limit_trades], "trades_total": len(trades),
            "total": days[-1]["cum"] if days else 0.0, "wins": sum(d["pnl"] > 0 for d in days),
            "losses": sum(d["pnl"] < 0 for d in days), "closed": len(closed),
            "closed_wins": sum(t["pnl"] > 0 for t in closed), "open_now": len(trades) - len(closed),
            "stake": max((t["stake"] / abs(t["signal"]) for t in trades if t["signal"]), default=100.0),
            "live": {"change": live_total, "total": (days[-1]["cum"] if days else 0.0) + live_total,
                     "priced": live_n, "time": prices_time} if live_n else None}


def read_roles(config_path=None, state_path=None) -> dict:
    """Rolurile AI (config/roluri_ai.json + starea rotației), levierul și piețele retrase, pentru panoul testului."""
    from . import council_roles
    from .universe import RETIRED
    out = {"retired": dict(RETIRED)}
    try:
        config = council_roles.load_config(config_path)
    except council_roles.ConfigError as exc:
        return {**out, "error": str(exc), "stopped": True}
    state = _read_json(state_path) if state_path and Path(state_path).exists() else None
    assignment = (state or {}).get("atribuire") or config["atribuire"]
    if (state or {}).get("baza") not in (None, config["atribuire"]):
        assignment = config["atribuire"]            # proprietarul a schimbat atribuirea: are prioritate
    history = [h for h in (state or {}).get("istoric", []) if h.get("schimbari")][-5:]
    return {**out, "stopped": config["oprit"], "decider": council_roles.DECIDER,
            "assignment": {a: council_roles.LABELS[r] for a, r in assignment.items() if a not in config["inactivi"]},
            "since": (state or {}).get("din", {}), "inactive": config["inactivi"], "history": history,
            "rules": {council_roles.LABELS[r]: v for r, v in config["roluri"].items()},
            "rotation": config["rotatie"], "leverage": config["levier"]}


def system_status(runs: list | None) -> list:
    """Ultima rulare programată a fiecărui flux urmărit: nume, rezultat, ora (pentru panoul „Stare sistem”)."""
    latest = {}
    for run in sorted(runs or [], key=lambda r: r.get("createdAt", "")):
        if run.get("event") == "schedule" and run.get("workflowName") in WATCHED:
            latest[run["workflowName"]] = run
    return [{"name": WATCHED[name], "conclusion": run.get("conclusion") or "în curs", "time": run.get("createdAt")}
            for name, run in latest.items()]


DAILY_MOVE_ALERT_PCT = 2.0        # variație zilnică a contului de la care se trimite o notificare


def events_from(accounts: list, council: dict | None, now: datetime) -> list:
    """Evenimente importante, trimise o SINGURĂ dată fiecare (textul le face unice): nu sunt probleme, sunt vești."""
    events = []
    for a in accounts:
        if not a.get("exists") or a["key"] in ARCHIVED:
            continue
        if a.get("fills"):
            events.append(f"{a['title']}: s-au executat primele ordine ({len(a['positions'])} poziții deschise)")
        history = a.get("history") or []
        if len(history) >= 2 and history[-2]["equity"] > 0:
            change = 100 * (history[-1]["equity"] / history[-2]["equity"] - 1)
            if abs(change) >= DAILY_MOVE_ALERT_PCT:
                events.append(f"{a['title']}: variație zilnică {change:+.1f}% (valoare {history[-1]['equity']:,.0f} "
                              f"{a['currency']}) la {history[-1]['t'][:10]}")
    if council and council.get("exists") and council.get("day"):
        costs = council.get("costs") or {}
        # Textul e cheia „o singură dată” din alerting: trebuie să rămână identic toată ziua și după miezul
        # nopții. Costul „de azi” (0 $ după 00:00 UTC) și soldul (se schimbă) ar retrimite mesajul.
        line = f"Consiliul AI {council['day']}: {len(council.get('markets', []))} piețe votate"
        if costs and costs.get("day"):
            line += f", cost {costs['day']:.2f} $"
        events.append(line)
    test = test_window.latest(now.date())
    if test.end and now.date() >= test.end:
        # Textul e cheia „o singură dată”: pentru testul vechi rămâne exact cel deja trimis.
        days = f"{test.days} de zile" if test.days >= 20 else f"{test.days} zile"
        report = test.report_day()
        events.append(f"Testul de {days} s-a încheiat: raportul final urmează ({report.day}.{report.month})")
    return events


def status_summary(data: dict) -> dict:
    """JSON mic, plat, pentru senzori (de exemplu Home Assistant): o valoare simplă pe cont."""
    accounts = {}
    for a in data["accounts"]:
        if not a.get("exists"):
            continue
        value = a["live_equity"] if a["live"] else a["equity"]
        accounts[a["key"]] = {"equity": round(value, 2), "currency": a["currency"],
                              "return_pct": round(100 * (value / a["initial"] - 1), 3),
                              "drawdown_pct": round(a["drawdown_pct"], 3),
                              "positions": len(a["positions"]), "orders": len(a["orders"]),
                              "kill_switch": a["kill_switch"], "reconciled": a["reconciled"]}
    costs = (data["council"] or {}).get("costs") or {}
    return {"generated": data["generated"], "ok": not data["alerts"], "alerts": data["alerts"],
            "events": data.get("events", []),
            "accounts": accounts, "ai_balance_usd": costs.get("remaining"),
            "ai_spent_today_usd": costs.get("today")}


def render(data: dict, template: str) -> str:
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    if "/*DATA*/null" not in template:
        raise ValueError("Șablonul nu are locul pentru date (/*DATA*/null)")
    return template.replace("/*DATA*/null", payload, 1)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="dashboard")
    for name in ("paper", "crypto", "ai", "council", "rls", "unic", "control"):
        parser.add_argument(f"--{name}")
    parser.add_argument("--intraday", help="folderul ramurii intraday (P26–P28, execuție la 10 minute)")
    parser.add_argument("--formations", help="folderul ramurii formatii-ai (14 conturi-umbră, câte un subfolder)")
    parser.add_argument("--quotes", help="JSON de la quotes_snapshot (prețuri de acum)")
    parser.add_argument("--runs", help="JSON de la `gh run list --json workflowName,event,conclusion,createdAt`")
    parser.add_argument("--balance", help="JSON de la openrouter_balance (soldul real al cheii)")
    parser.add_argument("--exposure", help="JSON de la exposure (expuneri corelate, contul unic)")
    parser.add_argument("--top50", help="folderul cu CSV-urile top 50 cripto (arhiva)")
    parser.add_argument("--charts", nargs="*", default=[], help="foldere cu CSV-uri zilnice pentru grafice (zilnic/, crypto50/)")
    parser.add_argument("--reasons", help="folderul consiliu/ cu raportul zilei (motivele agenților)")
    parser.add_argument("--journal", help="folderul jurnal/ de pe cont-unic (jurnal_zilnic: zile.csv, tranzactii.csv)")
    parser.add_argument("--roles-config", help="config/roluri_ai.json (implicit cel din depozit)")
    parser.add_argument("--roles-state", help="roluri-stare.json de pe consiliu-umbra (rotația rolurilor)")
    parser.add_argument("--template", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--status-json", help="scrie și un JSON mic pentru senzori (Home Assistant)")
    args = parser.parse_args(argv)
    try:
        quotes = json.loads(Path(args.quotes).read_text()) if args.quotes and Path(args.quotes).exists() else None
        runs = json.loads(Path(args.runs).read_text()) if args.runs and Path(args.runs).exists() else None
        balance = json.loads(Path(args.balance).read_text()) if args.balance and Path(args.balance).exists() else None
        exposure = json.loads(Path(args.exposure).read_text()) if args.exposure and Path(args.exposure).exists() else None
        data = collect(args.paper, args.crypto, args.ai, args.council, quotes=quotes, runs=runs,
                       top50=args.top50, balance=balance, rls=args.rls, unic=args.unic, exposure=exposure,
                       charts=args.charts, reasons=args.reasons, control=args.control,
                       formations_dir=args.formations, intraday_dir=args.intraday, journal_dir=args.journal,
                       roles_config=args.roles_config, roles_state=args.roles_state)
        html = render(data, Path(args.template).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError) as exc:
        print("Error:", exc, file=sys.stderr)
        return 2
    Path(args.out).write_text(html, encoding="utf-8")
    if args.status_json:
        Path(args.status_json).write_text(json.dumps(status_summary(data), indent=2,
                                                     ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
