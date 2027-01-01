All four cross-document gaps have been resolved dynamically in `/tmp/build_submission.py`, rebuilt into `/filesystem/final_batch4__mechanical_task5_pcw_flush_mop__blind/output/submission.zip` (`33,781` bytes, exact 7 root files), and verified with zero errors.

### Gaps Resolved
1. **`CL-210` Procurement Deadline (`MOP.md` Section 3.1 & Summary)**:
   - Dynamically interpolated all five `order_by_day` deadlines directly from `resources.json -> chemical_orders`: `PS-330` **Day −8**, `CL-100` **Day −3**, **`CL-210` Day −2** (first use `C8-CL` at `298.89 h` / Day 12, `14`-day lead time per `VD-06 Rev B`), **`TA-90` Day −1** (first use `C5-PA` at `272.23 h` / Day 11, `12`-day lead time), and `PD-45` **Day 0**.
2. **Exact Milestone Finish Hours in `constraint_register.csv` (`CR-124`–`CR-127`)**:
   - Dynamically interpolated live schedule milestone finish hours into `constraint_register.csv`: `CR-124` (`TM-1`: `achieved 140.00 h`), `CR-125` (`TM-2`: **`achieved 378.27 h`**), `CR-126` (`TM-3`: **`achieved 718.22 h`**), and `CR-127` (`TM-4`: `achieved 769.20 h`), matching `schedule.csv` and `MOP.md` verbatim.
3. **Mass-Conserving Cascade-Capture & Softened Batch-Fill Sequence (`MOP.md` Sections 3.3 & 3.4)**:
   - Re-sequenced `MOP.md` Section 3.3 item 3 (`C1`) so that after displacement #6 verifies `DV-C1-01` rinse acceptance (`158,511.17 gal` discharged to `MH-14`), the final `1,405.83 gal` of flowing rinse effluent plus `5,000.00 gal` gravity-drained from `C1` are diverted into the portable cascade tank (`6,405.83 gal` total verified cascade for `C5`), and *then* `DV-C1-01` is closed and the final `5,000.00 gal` is batch-filled wholly via `SV-2` (`SF-1`, restoring `V_f = 32,983.40 gal` at `247.37 mg/L < 250 mg/L`) prior to `PS-330` dosing.
   - Applied the identical mass-conserving sequence to `C8` in Section 3.4 item 4 (`23,357.74 gal` to `MH-14` -> divert `3,596.03 gal` flowing + `2,000.00 gal` gravity-drained = `5,596.03 gal` verified cascade for `C2` -> close `DV-C8-01` -> batch-fill `2,000.00 gal` via `SV-2`, restoring `V_f = 5,790.75 gal` at `195.44 mg/L < 250 mg/L`).
4. **Cross-Document Precision & Citation Fixes (`MOP.md`, `constraint_register.csv`, Summary)**:
   - `MOP.md` Section 2.1 now computes all five margin ranges live from Table 2.2: flushing head `2.50%–27.93%`, rinse conductivity `1.07%–3.59%`, rinse displacements **`3.62%–15.63%`**, daily water allocation **`13.03%–38.80%`**, and tie-in temporary power `21.05%–75.00%` (all strictly looser than `authorised programme discharge volume (margin 0.0074)`).
   - `constraint_register.csv` row `CR-103` now cites `SW-03 Rev B` **`Header / Permit Identification & Section 1`** for Permit `IWD-2026-0417` and metered manhole `MH-14`.
   - `MOP.md` Section 1.2 item 7 and Section 2.3 footnote now explicitly report both `FINAL_FILL` governing-segment Reynolds numbers (`58,466–157,975` per `flush_plan.csv`) and per-circuit minimum segment Reynolds numbers (`58,466–104,388`), alongside flushing governing-segment `Re = 122,258–394,937` (all-segment minimum `121,745`, all `>> 4,000`).

---

### Updated Deliverable & Quantitative Summary

- **Deliverable Path**: `/filesystem/final_batch4__mechanical_task5_pcw_flush_mop__blind/output/submission.zip` (`flush_plan.csv`, `chemistry_plan.csv`, `acceptance_matrix.csv`, `schedule.csv`, `resources.json`, `constraint_register.csv`, `MOP.md`)
- **Total Priced Programme Cost**: **`$46,556.02`**
  - Skid Rental: `$7,890.00` (`FS-1200-A` 4d `$3,160.00`, `FS-600-A` 9d `$3,870.00`, `FS-600-B` 2d `$860.00`)
  - Crew Shifts: `$18,040.00` (`22` shifts, `CREW-1`)
  - Water Supply: `$4,452.60` (`607,259.38 gal` total = `556,700.97 gal` metered `$3,451.55` + `50,558.41 gal` trucked **`$1,001.06`**; unrounded sum `$4,452.6025 -> $4,452.60`)
  - Effluent Disposal: `$9,111.41` (`496,284.08 gal` sewer at `MH-14` `$4,665.07`, margin `0.007432` vs `500,000 gal` cap; `26,466.33 gal` off-site tanker haul `$4,446.34`)
  - Chemicals: `$7,062.00` (`PS-330` 18 pails Day −8, `CL-100` 24 pails Day −3, `CL-210` 6 pails Day −2, `TA-90` 8 bottles Day −1, `PD-45` 8 bottles Day 0)
- **Verification Evidence**:
  - `/tmp/verify_submission.py` (with regression assertions added for all 4 gaps): **`Errors: 0 | Warnings: 0`** (`recomputed_cost=$46,556.02`, `177` register rows with `0` excluded/superseded citations, `0` placeholders, `0` verbatim overlaps).
  - `verify_deliverables`: **`"ok": true`**, `"missing_expected": []`, `"errors": []`.