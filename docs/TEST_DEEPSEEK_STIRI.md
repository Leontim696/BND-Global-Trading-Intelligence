# Testul „DeepSeek + știri” (2 săptămâni, cerut de proprietar pe 3.12.2026)

Înlocuiește testul cascadă (`TEST_CASCADA.md`), care nu a pornit. Doar bani virtuali. Regula contului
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

## Rolurile (`src/bnd/council_news.py`)

- **DeepSeek decide** pe toate piețele, cu prețurile: BUY = +1, SELL = −1, HOLD = 0 (poziția întreagă din partea AI).
- **GPT, Grok, Claude și Gemini analizează știrile**, doar pe piețele cu știri noi și doar cu știrile:
  BUY / SELL / HOLD = știri pozitive / negative / fără impact, cu faptul, sursa și ora în motivare.
  **Nu pot deschide sau mări o poziție.** Dacă cel puțin 2 văd știri clar contrare direcției lui DeepSeek
  (încredere ≥ 0,6), intrarea se blochează pe toată poziția pieței (`risk_actions.BLOCK_ENTRY`).
  Voturile lor se măsoară la 5 zile: după test se vede dacă știrile au valoare (etapa 1 din 3e).

## Știrile (`src/bnd/news_feed.py`)

Gratuit, din fluxurile RSS Yahoo Finance, colectate chiar înainte de vot: titlu, sursă, link, ora publicării și
ora colectării; fără duplicate; doar ultimele 48 de ore; cel mult 8 pe piață. O sursă care nu răspunde apare ca
„indisponibil”, nu ca „nimic nou”. Titlurile sunt date, nu instrucțiuni. Fișierul zilei se păstrează pe ramura
consiliului (`consiliu/<zi>-stiri.json`). Unele monede au alt simbol la Yahoo (de ex. SUI, POL) și apar fără știri.

## Rest

- **Conturile:** contul unic (regulă + DeepSeek, cu blocările din știri) și contul de control (doar regula). Cele
  42 de formații stau pe pauză (au nevoie de toți 5 la vot).
- **Calitatea datelor:** piețele cu preț vechi, înghețat sau cu salt suspect sunt sărite, fără cost.
- **Cost:** plafon 1,50 $/zi; estimat ~0,15 $ pentru DeepSeek pe toate piețele + ~0,025 $ pe piață cu știri pentru
  cei patru analiști (de obicei sub 1 $/zi).
- **Fereastra:** `src/bnd/test_window.py`; activarea = un PR care completează `start` și `end`, după confirmarea
  proprietarului.
- **Evaluarea:** `python -m src.bnd.ai_evaluation --since <start> --until <end>` și raportul final cu `--start`.
