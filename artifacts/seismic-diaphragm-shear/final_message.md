Final package is on disk and re-verified from the zip itself. Summary below.

## Deliverables (all at `/filesystem/.../output/`, zipped flat, no folder)

`output/submission.zip` — 49,455 bytes, exactly 5 members at the archive root:

| member | size | status |
|---|---|---|
| `design_record.json` | 7,895 | valid JSON, key-for-key identical to the template (only placeholder keys `<case id>`/`<conflict key>` removed, `_what` retained), no empty/null/`TBD`/`<…>` tokens |
| `diaphragm_plan.dxf` | 80,640 | DXF R2010+, `$INSUNITS = 6` (feet), all 7 required layers + template layers, TEXT/MTEXT on every one (DECK_ZONE 96, CHORD 24, TITLE 24, GRID 22, COLLECTOR 16, WALL_FORCE 14, DIAPHRAGM_SHEAR 2), two plan views at X ≈ 0 and ≈ 330 ft |
| `seismic_calculations.xlsx` | 17,942 | sheets `WEIGHTS, BASE_SHEAR, DIAPHRAGM_FORCES, WALL_FORCES, PARAPET_ANCHORAGE, CHORD_FORCES`; 68 numeric result cells are live `=` formulas, every one evaluates in `pycel` with no exception and no `NG`/`review` result |
| `constraint_register.xlsx` | 11,197 | 82 requirement rows, no template placeholder row, no empty cells, no superseded/other-building/other-load-case sources |
| `design_basis.md` | 15,580 | 14 sections; 0 verbatim ≥16-word overlaps against the 16 project/library documents (shingle check) |

## Key quantitative results

- **System**: intermediate precast shear walls, R = 4, Cd = 4, Ω₀ = 2.0 (flexible-diaphragm footnote), permitted to 40 ft at hn = 31 ft; RC III / Ie = 1.25, Site Class D, SDC D, SDS 0.44 / SD1 0.24 (the ASCE 7-22 RC III SC D file only).
- **Weight and shear**: W = 1,446.8 kip (E-W) / 1,652.7 kip (N-S); T = 0.263 s; Cs = 0.1375; **V = 198.9 / 227.2 kip**; w_px = **829 / 1,262 plf**.
- **Deck**: demands 359–916 plf, patterns P5·P3·P2·P5·P3·P2·P2·P5·P5·P3·P3·P5 (Z1…Z12), worst utilisation **0.87** (Z5).
- **Wall lines (envelope of 12 cases, flexible/rigid/semi-rigid)**: **S 102.2, N 118.2, W 118.4, E 126.2 kip**; each reported per case (S01–S12) and reproduced exactly by the workbook's formula chain.
- **Connections/anchorage**: JC1 × 1 per joint, max joint shear 7.9 kip vs φVn 18.0; BA2 base tie-downs, max demand 54.2 kip vs φTn 66.0; WA1 at 4 ft, 1,510 plf / 6.04 kip per anchor vs 7.05; ka = 2.0, subdiaphragm L/d = 2.0.
- **Chords/collectors**: chords 33.2 (S,N) / 37.9 kip (W,E) vs 128.7; opening chords 10.8 / 7.2 / 18.2 / 4.6 kip on all four sides of both openings; amplified collectors 198.9 / 227.2 kip vs 410 kip.
- **Serviceability**: Cdδ/Ie ≤ **3.45 in** (erection) and 3.13 in (final) vs the 4.0 in limit; drift 0.04 in vs 6.72 in.
- **Cost**: **$384,917 against the $395,000 cap** (−2.6 %): deck 72,398; members 44,544; connectors 24,255; tie-downs 73,710; anchors 20,160; intermediate-system premium 149,850.

## Verification evidence

`unzip -l` shows 5 flat members; `json.load` + recursive key comparison against `templates/design_record.json` returns no missing/extra real keys; `ezdxf.readfile` reports `$INSUNITS 6`, all required layers, text on each, no `…HERE` placeholders, `audit()` clean; `pycel` re-evaluates the whole workbook with zero errors and zero failing checks; the register contains 82 non-empty rows citing SDC-02 Rev 2, ASCE 7-22, AISI S310, BDS-2026-DT Rev 6, RPC-CAT-2026 Rev 3, PROC-114 Rev 2, DAP-2 Rev 1, FEMA P-2192-V1, UFC 3-301-01, GEO-2026-071, ERC-07, 29 CFR 1926.704(a), A-101 Rev 3, S-201 Rev 2, M-601 Rev 3, OBD-CDDC-B Rev 4, ERL-2026-08, PCS-014 Rev B, RFI-041 and PR-07, with no superseded, Parcel 4B, Building A or wind-only citations; the design-basis narrative was shingle-checked for 16-word verbatim overlap against all 16 supplied documents with zero hits. No background processes were left running.