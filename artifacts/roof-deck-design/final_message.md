All five gaps are fixed and re-verified. The archive at `/filesystem/final_batch4__structural_task7_roof_deck_design__blind/output/submission.zip` (27,313 bytes, 4 members, `unzip -t` clean) is the current graded version.

## What changed

**1. Zone boundaries back on the 6 ft module.** The three rectangles that met at y = 80 ft now meet at **y = 84 ft**, so every rectangle edge is a multiple of 6 ft (0/48/60/84/120/132/180 × 0/96/108/132/144/180/210/240). All nine rectangles still tile without overlap: 9 rectangles, 0 off-module edges, 0 straddled cells.

**2. RO-3 opening handled on the check grid.** RO-3 (x 180–210, y 60–80) touches the four cell rows 60–84 ft = 20 cells, and no deck is now placed in any of them. Independent census on the 40×30 grid: **1,172 decked cells**, 0 duplicates, 0 missing cells, 0 cells over an opening (28 opening cells total: 4 + 4 + 20). Propagated everywhere:
- zone area and `BOM` deck area: **42,192 sf** (= 43,200 − 28 × 36, was 42,312)
- support fasteners: **21,096 ea** = (42,192/18) × 9; sidelap connectors: **7,032 ea** = (42,192/18) × 3
- installed cost: **USD 232,495** (deck 186,489 + fasteners 28,480 + sidelaps 8,087 + indirects 9,440), replacing 233,129
- DXF `S-DECK-ZONE` polygons regenerated from the same rectangle list (9 closed LWPOLYLINEs, edges at y = 84); label `Z1` at (120,100) still inside rectangle (0,84)–(240,120)
- `design_basis.md` §5 and §6 rewritten to state the 1,008 sf / 28-cell opening take-out and the 42,192 sf area

**3. Register omissions closed** — now 92 rows, all from the three governing documents. Added rows for **cl 5.4.2** (full-height w = 4hd; truncated w = min(4hd²/hc, 8hc)), **cl 5.4.5** (four wind directions, largest at each point), **cl 8.1** (ASD gravity, LRFD uplift and diaphragm), **cl 10.5** (no deck over framed openings), **cl 7.2.1** (drifts excluded from seismic weight) and **cl 1.3** (ASCE 7-22 via UFC 3-301-01). Each row remains one document, one clause, ≤ 8 numbers.

**4. Storey-drift figure corrected** in `design_basis.md` §4: **0.015 × 32 ft = 5.76 in** (was 6.9 in).

**5. `CalcSummary.uplift_demand_psf` = 94.9 psf** (net attachment demand per cl 6.2.3: 101.2 gross − 0.9 × (2.5 deck + 4.5 roofing) = 6.3 psf), now agreeing with the narrative and with the 119.75 psf capacity; the gross 101.2 psf is still stated explicitly in §5 of the design basis.

## Unchanged verified results
Pg 63, Ce 0.90, Ct 1.00, Is 1.10 → Pf 43.66 psf; γ 22.19 pcf; hb 1.968 ft; qh 29.93 psf; a 12.8 ft; SDS 0.44 / Ie 1.25 / R 3.25; W 26.732 psf; Fpx 195.4 kip; wind 118/152 kip; drifts MEP-PH-1 W 104.3 psf over 18.80 ft, SCR-N S 89.5 over 16.13 ft, PARAPET N 34.0 over 12.26 ft, RTU-1 E 98.2 over 17.70 ft; design 18 ga / 36/9 / SCREW-10 × 3; gravity 161.0 ≤ 177 psf with 0.272 ≤ 0.30 in deflection; shear 790 ≤ 852.6 plf; uplift 94.9 ≤ 119.75 psf; chord 27.0 ≤ 38.0 kip; collector 55.8 ≤ 58.0 kip; diaphragm deflections 0.40/0.87/0.63/1.11 in ≤ 1.60 in; classification semi-rigid; 1 gage / 1 pattern / 1 zone / 9 rectangles against the 2/3/12/14 limits; no superseded citations, no placeholders, no formulas, no ≥16-word verbatim overlap.