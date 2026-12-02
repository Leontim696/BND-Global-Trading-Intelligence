import json, os, sys
from datetime import date
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import longshort as L
W = Path(sys.argv[1])
fs = json.load(open(W / "formsec.json")); ls = json.load(open(W / "levsim.json"))
f2 = lambda x: f"{x:,.2f}"
ro = lambda x, d=1: f"{x:+.{d}f}".replace(".", ",").replace("-", "−")          # +0,7 / −36,1
de = lambda n: f"{n} de" if n % 100 >= 20 or n % 100 == 0 else str(n)                 # „27 de zile”, „12 zile”
CLASE = {"bond": "obligațiuni", "commodity": "mărfuri", "crypto": "crypto", "forex": "forex", "index": "indici",
         "stock": "acțiuni"}
# Toate datele și cifrele din text se calculează din fișiere: scriptul a servit raportul din 17.11 și pe cel din 1.12.
END = date.fromisoformat(os.environ.get("BND_END", "2026-11-16"))
end_ro = f"{END.day}.{END.month:02d}"
FORM_START = date(2026, 11, 4)
form_days = (END - FORM_START).days + 1
period = f"în perioada 30.10 → {end_ro}"
out = []
out.append("## Long față de short (cerut pe 4.11)\n")
out.append(f"Câștig/pierdere realizată + nerealizată pe fiecare parte, din execuțiile reale până la sfârșitul zilei de {end_ro} "
           f"(prețuri de închidere {end_ro}; fără dobânzi și finanțare, de aceea totalul diferă puțin de capital). "
           "„Câștigătoare/pierzătoare” = poziții (de la deschidere până la închidere sau până azi).\n")
out.append("| Cont | Long net $ | Long câștig./pierz. | Short net $ | Short câștig./pierz. |")
out.append("|---|---:|---:|---:|---:|")
for name, path in (("Contul unic (oficial)", W / "unic.sqlite"), ("Reguli matematice (control)", W / "control.sqlite")):
    a = L.analyse(path)["sides"]
    out.append(f"| {name} | {f2(a['long']['net'])} | {a['long']['win']}/{a['long']['loss']} | {f2(a['short']['net'])} | {a['short']['win']}/{a['short']['loss']} |")
out.append("")
a = L.analyse(W / "unic.sqlite")
out.append("Contul unic pe clase de active (realizat + nerealizat, $):\n")
out.append("| Clasă | Long | Short |"); out.append("|---|---:|---:|")
for c, d in sorted(a["by_class"].items()):
    out.append(f"| {c} | {f2(d['long'])} | {f2(d['short'])} |")
b = L.market_baseline(W / "unic.sqlite")
ctrl = L.analyse(W / "control.sqlite")["sides"]
lost = sorted(CLASE.get(c, c) for c, d in a["by_class"].items() if d["long"] < 0)
won = sorted(CLASE.get(c, c) for c, d in a["by_class"].items() if d["long"] > 0)
text = (f"\n**Comparația cu piața (ca să nu ne păcălim):** pe aceleași {de(b['markets'])} piețe tranzacționate de contul unic, "
        f"„long pe tot” (ponderi egale, 30.10 → {end_ro}) ar fi adus {b['long_all_pct']:+.2f}%, iar „short pe tot” {b['short_all_pct']:+.2f}%; "
        f"{de(b['down'])} piețe au scăzut și {b['up']} au urcat. ")
if b["down"] > b["up"] and a["sides"]["short"]["net"] > a["sides"]["long"]["net"]:
    text += (f"Cea mai mare parte a câștigului pe short vine deci din faptul că piața a scăzut {period}, "
             "nu neapărat dintr-o alegere mai bună. ")
if (ctrl["short"]["net"] > ctrl["long"]["net"]) == (a["sides"]["short"]["net"] > a["sides"]["long"]["net"]):
    text += "Contul de control „Reguli matematice” arată același tipar. "
if lost:
    text += (f"Long-urile contului unic au pierdut pe {', '.join(lost)}"
             + (f" și au câștigat pe {', '.join(won)}. " if won else ". "))
out.append(text + "Pe formații, coloanele Long/Short din clasamentul de mai jos arată același lucru.\n")
out.append("## Simulare pe istoric: prudent / ca acum / agresiv și 5x / 10x pe long și pe short (cerută pe 3.11 și 4.11)\n")
out.append(f"Gratuit, fără apeluri AI, fără să atingă vreun cont: semnalele regulii (regime_switch) pe {len(ls['piete'])} piețe din date-piete "
           f"({', '.join(ls['piete'])}), zilnic, {ls['de_la']} → {ls['pana_la']} (~3 ani). Variantele prudent/acum/agresiv = long+short cu "
           "expunere brută 0,6× / 1,2× / 2,4× împărțită egal pe piețe; finanțare 5%/an pe expunerea peste capital. Variantele 5x/10x: "
           "fiecare piață primește 1/13 din cont și deschide doar pe partea cerută, la 5x sau 10x; lichidare la −18% (5x) / −9% (10x) "
           "mișcare adversă într-o zi; **o felie lichidată NU se reface (oprire)**; finanțare 5%/an pe suma împrumutată. Fără funding crypto și "
           "fără chiria titlurilor la short (nu avem date pe 3 ani).\n")
out.append("| Variantă | Câștig mediu / lună | Cea mai bună zi | Cea mai rea zi | Pierdere maximă | Total 3 ani | Lichidări | Finanțare | Cont rămas |")
out.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|")
for r in ls["rezultate"]:
    out.append(f"| {r['varianta']} | {r['castig_mediu_luna_pct']:+.2f}% | {r['cea_mai_buna_zi_pct']:+.2f}% | {r['cea_mai_rea_zi_pct']:+.2f}% | "
               f"{r['pierdere_maxima_pct']:.1f}% | {r['total_pct']:+.1f}% | {r.get('lichidari', '–')} | {r['cost_finantare_pct']:.1f}% | "
               f"{(str(round(r['cont_ramas_pct'])) + '%') if 'cont_ramas_pct' in r else '–'} |")
lev = [r for r in ls["rezultate"] if "lichidari" in r]
out.append("\n| Variantă | În lunile cu S&P 500 în creștere | În lunile cu S&P 500 în scădere |"); out.append("|---|---:|---:|")
for r in lev:
    out.append(f"| {r['varianta']} | {r['in_luni_cu_SP500_in_crestere_pct']:+.1f} puncte | {r['in_luni_cu_SP500_in_scadere_pct']:+.1f} puncte |")
R = {r["varianta"]: r for r in ls["rezultate"]}
months = [r["castig_mediu_luna_pct"] for r in ls["rezultate"] if "lichidari" not in r]
x10 = [r for r in lev if r["varianta"].startswith("10x")]
x5 = [r for r in lev if r["varianta"].startswith("5x")]
fin_long = [R[k]["cost_finantare_pct"] for k in ("5x doar long", "10x doar long") if k in R]
best_ratio = max(ls["rezultate"], key=lambda r: r["total_pct"] / max(r["pierdere_maxima_pct"], 0.1))
positive_lev = [r["varianta"] for r in lev if r["total_pct"] > 0]
out.append(f"\n**De ce leverage-ul mare golește contul:** câștigul mediu pe lună crește cu expunerea (de la {ro(min(months), 2)}% "
           f"la {ro(max(months), 2)}% la variantele fără lichidare), dar totalul pe 3 ani al variantelor 5x/10x este "
           f"{', '.join(ro(r['total_pct'], 0) + '% (' + r['varianta'] + ')' for r in lev)}. "
           f"La 10x, o zi cu −9% împotrivă înseamnă lichidarea feliei (s-a întâmplat de "
           f"{' și de '.join(str(r['lichidari']) + ' ori ' + ('pe long' if 'long' in r['varianta'] else 'pe short') for r in x10)}), "
           "iar o zi cu −10% coboară felia cu 100% din miză, după care +10% nu mai recuperează nimic "
           "(pierderea e asimetrică: după −50% îți trebuie +100%). "
           + (f"Finanțarea la 5x/10x a costat {min(fin_long):.0f}–{max(fin_long):.0f}% din cont pe long. " if fin_long else "")
           + "Câștigurile de 2–10% pe zi nu sunt realiste: cele mai bune zile de mai sus vin împreună cu zile la fel de rele, "
           f"iar pierderea maximă la 10x a fost de {min(r['pierdere_maxima_pct'] for r in x10):.0f}–"
           f"{max(r['pierdere_maxima_pct'] for r in x10):.0f}%. "
           + ("Pe 3 ani, regula singură n-a câștigat nici doar pe long, nici doar pe short cu leverage mare; "
              if not positive_lev else f"Pe 3 ani, cu leverage mare au ieșit pe plus doar: {', '.join(positive_lev)}; ")
           + f"cel mai bun raport câștig/pierdere maximă l-a avut varianta „{best_ratio['varianta']}”.\n")
out.append(f"## Formații AI: clasament de la pornire (4.11) până la {end_ro} (cerut pe 4.11)\n")
o = fs["official"]
out.append(f"Reper: contul oficial {o['return_pct']:+.2f}% de la 31.10, pierdere maximă {o['dd']:.2f}%. Criteriul fixat în docs/CONTURI.md: "
           "câștigă randamentul cel mai mare, DOAR dacă pierderea maximă ≤ cea a contului oficial și formația a câștigat și în zilele de creștere "
           "ale pieței (S&P 500 în urcare)."
           + (f" Nu intră încă (sub 2 zile de date): {', '.join(r['key'] for r in fs['rank'] if r['days'] < 2)}."
              if any(r["days"] < 2 for r in fs["rank"]) else "") + "\n")
out.append("| # | Formație | Randament | Câștig $ | Pierdere max. | Câștig în zilele de creștere $ | Long net $ | Short net $ | Trece criteriul |")
out.append("|---:|---|---:|---:|---:|---:|---:|---:|---|")
i = 0
for r in fs["rank"]:
    if r["days"] < 2:
        continue
    i += 1
    out.append(f"| {i} | {r['key']} ({r['title']}) | {r['return_pct']:+.2f}% | {f2(r['pnl'])} | {r['dd']:.2f}% | {f2(r['up_gain'])} | "
               f"{f2(r['long_net'])} | {f2(r['short_net'])} | {'da' if r['eligible'] else 'nu'} |")
ranked = [r for r in fs["rank"] if r["days"] >= 2]
elig = [r for r in ranked if r["eligible"]]
lucky = [r for r in ranked[:3] if not r["eligible"]]
text = (f"\nDupă criteriu ar ieși acum **{elig[0]['key']}** ({elig[0]['return_pct']:+.2f}%, pierdere maximă {elig[0]['dd']:.2f}%); "
        +
        ("e singura formație care trece ambele condiții. " if len(elig) == 1
         else f"{len(elig)} formații trec ambele condiții. ") if elig else "\nNicio formație nu trece acum ambele condiții. ")
if lucky:
    text += (f"Dintre primele din clasament, {', '.join(r['key'] for r in lucky)} nu trec criteriul: "
             "au câștigat mult pe piața în scădere, dar nu și în zilele de creștere. ")
out.append(text + f"Cu {de(len(ranked))} conturi comparate, unul iese primul și din noroc; după ~{de(form_days)} zile e doar un indiciu.\n")
out.append("## Leverage pe formații: ce ar „alege” fiecare (regula fixată în docs/CONTURI.md)\n")
out.append(f"Din deciziile încheiate ale consiliului (orizont 5 zile, până la {end_ro}), semnalele fiecărei formații simulate la 2x / 5x / 10x, "
           "100 $ pe semnal, lichidare la −18% / −9%, finanțare 5%/an. Regula: L > 2 doar cu ≥ 20 decizii încheiate pe direcție, reușită > 55%, "
           "p < 0,05, fără lichidare la L, pierdere maximă ≤ 25% și câștig peste 2x; dintre nivelurile care trec, cel mai mic. "
           "**Atenție:** filtrele de funding, sursele noi (P17, P20, P29–P33), take profit/stop și reciclarea nu se pot reface din voturi, așa "
           "că acele formații apar cu semnalele de bază; deciziile de pe zile consecutive cu orizont de 5 zile se suprapun, deci p-urile sunt "
           "prea optimiste. E doar o recomandare: limitele conturilor nu se schimbă.\n")
out.append("| Formație | Long: decizii / reușită / alege | Short: decizii / reușită / alege | Short: lichidări 5x / 10x |")
out.append("|---|---|---|---|")
for r in fs["lev"]:
    if "note" in r:
        out.append(f"| {r['key']} | {r['note']} | | |"); continue
    lo, sh = r["long"], r["short"]
    rr = lambda x: f"{x['n']} / {(round(x['rata']) if x['rata'] is not None else 0)}% / {x['alege']}x"
    out.append(f"| {r['key']} | {rr(lo)} | {rr(sh)} | {sh['lichidari']['5']} / {sh['lichidari']['10']} |")
rows = [r for r in fs["lev"] if "note" not in r]
long_up = [r["key"] for r in rows if r["long"]["alege"] > 2]
short_up = [r["key"] for r in rows if r["short"]["alege"] > 2]
s5 = R.get("5x doar short")
text = ("\nPe long, " + ("nicio formație nu trece pragul: rămân la 2x. " if not long_up
                       else f"trec pragul {len(long_up)} din {de(len(rows))} formații ({', '.join(long_up)}). "))
if short_up:
    text += (f"Pe short, {len(short_up)} din {de(len(rows))} formații ar „alege” mai mult de 2x, dar asta reflectă o piață în scădere "
             f"{period}, nu o abilitate dovedită"
             + (f": pe 3 ani de istoric, 5x doar short a dat {ro(s5['total_pct'])}% (vezi simularea de mai sus)" if s5 else "") + ". ")
out.append(text + "Recomandarea mea: nicio creștere de leverage până nu se vede același rezultat și într-o piață în creștere.\n")
Path(W / "extra.md").write_text("\n".join(out), encoding="utf-8")
print("ok", len(out))
