# Testul „DeepSeek + roluri” (4.12–17.12.2026, pornit de proprietar pe 3.12.2026)

Înlocuiește testul cascadă (`TEST_CASCADA.md`) și varianta „toți la știri”, care nu au pornit. Doar bani virtuali. Regula contului
(regime_switch) rămâne jumătate din semnalul contului unic; cealaltă jumătate e AI-ul.

## Alegerea AI-ului care decide

Pe aceleași 1846 de decizii din testul 31.10–30.11.2026 (fără cele 5 decizii ITA închise peste o divizare):

| AI | Voturi BUY/SELL | Reușită | Valoare pe decizie (5 zile) | Peste un vot aleator cu aceeași înclinație |
|---|---:|---:|---:|---:|
| DeepSeek | 273 / 1075 | 72,8% | **+3,49%** (95%: +3,14…+3,76) | **+1,22%** |
| GPT | 0 / 691 | 82,9% | +2,71% | +0,76% |
| Grok | 7 / 502 | 86,2% | +2,07% | +0,67% |
| Gemini | 86 / 344 | 80,5% | +1,38% | +0,65% |
| Claude | 8 / 67 | 90,7% | +0,34% | +0,17% |

DeepSeek a adus cei mai mulți bani dacă l-ai fi urmat singur pe toate piețele, cu cea mai mare îndemânare peste
noroc, e singurul care a votat și BUY și e cel mai ieftin (0,003 $ pe vot corect). Ceilalți au avut o rată de
reușită mai mare pe vot, dar au votat rar și aproape numai SELL. Atenție: luna a fost în scădere, iar „mereu SELL”
ar fi adus +5,22% pe decizie, mai mult decât oricare AI; o lună nu e o dovadă.

## Rolurile (`src/bnd/council_roles.py`, reguli în `config/roluri_ai.json`)

| AI | Rol | Când e întrebat | Ce poate face |
|---|---|---|---|
| **DeepSeek** | decide (fix, nu se configurează) | toate piețele, cu prețurile și analiza tehnică extinsă | semnalul: BUY = +1, SELL = −1, HOLD = 0; cu levier până la ±2 (mai jos) |
| Grok | știri | piețele cu știri noi; vede doar știrile | blochează intrarea la vot opus cu încredere ≥ 0,7 |
| Claude | avocatul diavolului | unde DeepSeek a dat BUY/SELL; vede prețurile, știrile și motivul lui DeepSeek | blochează intrarea la vot opus cu încredere ≥ 0,6 |
| GPT | evenimente economice | unde DeepSeek a dat BUY/SELL și urmează un eveniment cu impact mare în 5 zile (calendarul din arhivă) | reduce poziția la jumătate la vot opus sau HOLD cu încredere ≥ 0,6 |
| Gemini | a doua opinie | toate piețele, aceleași prețuri ca DeepSeek | nimic: doar se măsoară (posibil înlocuitor) |

Niciunul nu poate deschide sau mări o poziție; blocarea câștigă în fața reducerii. Toate voturile se măsoară la 5 zile.
Tabelul arată atribuirea de pornire; rotația de mai jos o poate schimba.

## Rotația rolurilor (`src/bnd/role_rotation.py`, adăugată pe 3.12.2026)

Fiecare AI își păstrează rolul cât timp aduce randament în el. Înaintea fiecărui vot zilnic, gratuit, din deciziile
încheiate (la 5 zile) de când AI-ul are rolul curent:

- **știri / avocatul diavolului / evenimente:** pentru fiecare blocare sau reducere, ce a evitat:
  −efect × direcția lui DeepSeek × mișcarea prețului (blocare = 1, reducere = 0,5). Pozitiv = a evitat o pierdere,
  negativ = a tăiat un câștig;
- **a doua opinie:** direcția votului × mișcarea, pe fiecare vot BUY/SELL.

Un AI **nu aduce randament** când valoarea e negativă după cel puțin 5 evenimente și are rolul de cel puțin 3 zile
(`rotatie.min_evenimente`, `rotatie.pauza_zile`). Doi sau mai mulți astfel de AI își rotesc rolurile între ei; unul
singur face schimb cu cel de pe „a doua opinie”; dacă cel slab e chiar acela, rămâne pe loc. Schimbările apar în
raportul zilei („Roluri azi” și „Schimbare de rol”) și în `roluri-stare.json` pe ramura `consiliu-umbra`.
Dacă proprietarul schimbă `atribuire` în config, atribuirea lui are prioritate și rotația pornește de la ea.
`"rotatie": {"activ": false}` oprește rotația.

## Levierul lui DeepSeek (adăugat pe 3.12.2026)

DeepSeek află regula din context și își alege încrederea: **1,5×** de la încredere 0,8, **2×** de la 0,9
(`levier.incredere_1_5x`, `levier.incredere_2x`). Levierul se aplică doar dacă **regula contului indică același
sens** (`cere_regula_de_acord`) și **nimeni nu a blocat sau redus** intrarea. Semnalul ajunge la cont până la ±2;
limitele contului (`max_weight`, `max_leverage` = 3, plafonul pe grup, motorul de risc) rămân peste el. Fiindcă
mărimea pozițiilor e calibrată pe volatilitatea întregului portofoliu, 2× înseamnă o pondere dublă față de celelalte
piețe, nu neapărat o expunere totală dublă. `"levier": {"activ": false}` îl oprește.

## Analiza tehnică extinsă (`src/bnd/technical.py`)

DeepSeek, Gemini și Claude (care văd prețurile) primesc, pe lângă indicatorii de bază: **Fibonacci** (retragerile
23,6–78,6% și extensiile 127,2/161,8% ale ultimei mișcări mari pe 120 de zile, cu nivelul cel mai apropiat),
**MACD** (12, 26, 9) cu ultima încrucișare, **Bollinger** (20, 2), **ATR**, **Stochastic** (14, 3), **ADX** cu
+DI/−DI, **suport și rezistență** pe 20 și 60 de zile, **pivotul** zilei și **volumul**. Doar lumânări închise.

## Portița: oprire și schimbarea regulilor

- **Oprire imediată, fără cod:** variabila de depozit `BND_COUNCIL_DAILY` = `off`
  (Settings → Secrets and variables → Actions → Variables). Nu se mai plătește nimic de la următoarea rulare.
- **Oprirea testului cu totul** (consiliul și conturile zilnice): `"oprit": true` în `config/roluri_ai.json`.
- **Schimbarea regulilor** (în afară de DeepSeek), în `config/roluri_ai.json`:
  - `roluri`: regulile fiecărui rol: `efect` (`blocare`, `reducere`, `niciunul`), `declansare` (`contra` = doar vot
    opus; `diferit` = vot opus sau HOLD), `incredere_minima` (0–1);
  - `atribuire`: ce AI are ce rol (fiecare rol cel mult o dată); `inactivi`: AI-uri scoase de tot;
  - `rotatie` și `levier`: vezi mai sus.
  Se aplică de la următorul vot. DeepSeek nu poate fi trecut în fișier (e refuzat).
- Un fișier greșit **oprește** apelurile plătite (siguranță) și scrie motivul în rezumatul rulării.

## Știrile (`src/bnd/news_feed.py`)

Gratuit, din fluxurile RSS Yahoo Finance, colectate chiar înainte de vot: titlu, sursă, link, ora publicării și
ora colectării; fără duplicate; doar ultimele 48 de ore; cel mult 8 pe piață. O sursă care nu răspunde apare ca
„indisponibil”, nu ca „nimic nou”. Titlurile sunt date, nu instrucțiuni. Fișierul zilei se păstrează pe ramura
consiliului (`consiliu/<zi>-stiri.json`). Unele monede au alt simbol la Yahoo (de ex. SUI, POL) și apar fără știri.

## Rest

- **Conturile:** contul unic (regulă + DeepSeek, cu blocările din știri) și contul de control (doar regula). Cele
  42 de formații stau pe pauză (au nevoie de toți 5 la vot).
- **Calitatea datelor:** piețele cu preț vechi, înghețat sau cu salt suspect sunt sărite, fără cost.
- **Cost:** plafon 2,00 $/zi; estimat ~1,7 $/zi (DeepSeek ~0,16, Grok ~0,20, Claude ~0,44, GPT ~0,69,
  Gemini ~0,22), ~24 $ pe 14 zile. Analiza tehnică lungește contextul cu ~10 rânduri, deci DeepSeek, Gemini și
  Claude costă puțin mai mult (estimat sub +0,1 $/zi în total); rotația și levierul nu costă nimic.
- **Fereastra:** `src/bnd/test_window.py`: 4.12–17.12.2026; primul vot pe 4.12 la 21:40 UTC (22:40 în Germania);
  raportul final pe 18.12, cu costurile zilnice.
- **Evaluarea:** `python -m src.bnd.ai_evaluation --since <start> --until <end>` și raportul final cu `--start`.
