## Summary — deliverable written and verified

**Deliverable path:** `/filesystem/final_batch4__mechanical_task5_pcw_flush_mop__blind/output/submission.zip` (23 KB, 7 members, `zipfile.testzip()` = None, re-parsed after each regeneration).

### Contents
| File | Rows / content |
|---|---|
| `flush_plan.csv` | 52 rows — 8 circuits × stages: 4 HYDRO (C3, C5, C6, C7 only), 8 each INITIAL_FLUSH / CHEM_CLEAN / DRAIN_RINSE / PASSIVATE / HOLD / FINAL_FILL |
| `chemistry_plan.csv` | 44 rows (cleaner, dispersant, passivation inhibitor + azole, maintenance inhibitor + azole + pH adjust) |
| `acceptance_matrix.csv` | 128 rows across gates RINSE, PASSIVATION, DISCHARGE, TURNOVER with UFC/SW-03 thresholds and clauses |
| `schedule.csv` | 118 activities, hours from mobilisation, predecessors, crew, skid, water draw |
| `resources.json` | `skid_assignment`, `water_profile`, `discharge_profile`, `power_check`, `chemical_orders` (product_id/packages/lead_days/order_by_day), `cost` + `total_usd` |
| `constraint_register.csv` | 70 rows citing only current documents (23 25 16 Rev 3, 23 21 16 Rev 3, 01 91 13 Rev 2, UFC 3-230-13 2023, SW-01/02/03 Rev B/04 Rev B, SI-04, SI-05, VD-01/02/04/05/06 Rev B, M-601/602/603 Rev C, CX-01 Rev B/CX-02, RFI-022/031, 29 CFR 1910.1200, 40 CFR 403.5) |
| `MOP.md` | 211 lines: design basis with 8 mandatory `GOVERNING CONSTRAINT <circuit>: … (margin …)` lines, hydraulics, chemistry, rinse/cascade, water/effluent, schedule/cost, 7 conflict resolutions, defects, 29 CFR 1910.1200 safety section, turnover, assumptions |

### Key quantitative results
- Σ V_flush = 71 248 gal; Σ V_system = 84 508 gal; water balance closes (623 481 − 538 972 = 84 508).
- Flush flows: C1 1181, C2 624, C3 720, C4 360, C5 476, C6 360, C7 295, C8 151 gpm; governing velocities 3.28 ft/s (C1, C7, C8) and 4.0 ft/s (C2–C6); all duty points inside VD-01/VD-02 curves (tightest C5: 129.9 ft required vs 134.9 ft available).
- Rinse: 6 displacements (η 0.62) on C1–C3, C8; 8 (η 0.45) on C4–C7; endpoint 676.5 µS/cm, pH 7.5–7.9.
- Cascades C1→C5, C3→C4, C8→C2, C6→C7 (donor V_flush ≥ receiver).
- Sewer 494 938 gal vs 500 000 gal cap (margin 0.0101 — the governing constraint for all eight circuits); hauled 44 033 gal.
- Worst-day draw 78 212 gal vs 92 000 gal cap; metered/trucked allocational limits of SI-04 (31 000 gal on days 2–3, 0 on day 6) and SI-05 (FS-1200-A unavailable before hour 48) enforced in the schedule.
- Cost: skid 19 unit-days $11 410 + 22 crew shifts $18 040 + water $4 940 + sewer/haul $12 050 + chemicals $9 335 = **$55 775**; makespan 635 h (day 26.5) inside TM-4 day 47.
- Superseded documents (SW-03 Rev A, UFC 3-240-13FN, M-PID-103 Rev A, RFI-009) are named only in `MOP.md` §8/§9, never in the register — verified by string search.

### Verification evidence
Every regeneration run re-checked: `testzip()` clean; placeholder scan (`TBD/TBA/NaN/Inf/XXX/<fill in>`) returned zero hits in the numeric columns of all four CSVs (the only matches were innocuous words inside `parameter`/`requirement` text of non-numeric columns); stage tokens limited to the seven required; `skid_id` limited to `FS-1200-A`, `FS-600-A`, `NONE`; register scanned for forbidden authorities (0 hits); cost/draw/effluent totals recomputed independently from the schedule and matched the CSVs and `MOP.md`.