# Testul cascadă (2 săptămâni, aprobat de proprietar pe 3.12.2026)

> **Înlocuit pe 3.12.2026** de testul „DeepSeek + știri” (`TEST_DEEPSEEK_STIRI.md`), înainte să pornească.

Al doilea test, după testul oficial 31.10–30.11.2026. Doar bani virtuali. Regula contului (regime_switch) rămâne
motorul; AI-urile filtrează și verifică, fiecare cu rolul lui (`src/bnd/council_cascade.py`).

| AI | Rol | Când e întrebat | Intră în semnal? |
|---|---|---|---|
| DeepSeek | filtru | pe toate piețele | da |
| GPT | vot principal | doar unde regula are semnal și DeepSeek a votat BUY/SELL | da |
| Grok | crypto | pe crypto și memecoin | da |
| Claude | verificarea riscului | doar când voturile dau o poziție întreagă (net ≥ 2) | nu votează: opus = blocare, HOLD = jumătate |
| Gemini | în umbră | pe toate piețele | nu (doar notat și evaluat) |

- **Semnalul** pentru contul unic rămâne cel de până acum: net = BUY − SELL al votanților; 1 = jumătate de poziție,
  2+ = poziție întreagă; contul amestecă 50% regula și 50% consiliul (strategia „hibrid”).
- **Conturile:** contul unic (reguli + consiliu în cascadă) și contul de control „Reguli matematice” (doar reguli)
  continuă de unde au rămas; comparația se face pe fereastra testului (`final_report --start`).
  Cele 42 de formații stau pe pauză: au nevoie de votul tuturor celor 5 agenți.
- **Vetoul lui Claude** (opus): decizia primește `risk_action = BLOCK_ENTRY`, iar contul unic nu deschide, nu întoarce
  și nu mărește poziția pe acea piață, nici din partea regulii (`src/bnd/risk_actions.py`).
- **Calitatea datelor:** o piață cu preț vechi (pe zile de bursă), înghețat sau cu salt suspect e sărită cu motivul scris,
  fără vot și fără cost (`src/bnd/data_quality.py`).
- **Evaluarea:** `python -m src.bnd.ai_evaluation --since <start> --until <end>` (sau workflow-ul manual „Comparația
  cu regula reală”): reușită, MAE/MFE, degradare, cost pe vot corect, rolurile, vetourile și oportunitățile respinse.
- **Cost:** plafon 1,50 $/zi (înainte 3,00 $); estimat ~1 $/zi, față de ~2,3 $/zi cu toți 5 pe toate piețele.
- **Fereastra:** `src/bnd/test_window.py`. Până la activare `start` e gol și nu rulează nimic plătit. Activarea = un
  PR care completează `start` și `end` (14 zile), după confirmarea proprietarului.
- **Raportul final:** `python -m src.bnd.final_report --start <start> --end <end> --name "Testul cascadă" ...`
