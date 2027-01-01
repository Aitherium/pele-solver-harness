All three gaps identified in the adversarial verification have been fixed, independently re-verified across all 540 operating bins and 172 register entries, and repackaged into **`/filesystem/final_batch4__mechanical_task3_ct_heat_lcc__blind/output/submission.zip`** (`133,252 bytes`, 8 root files).

---

### Summary of Corrections Applied

1. **Exact Monotone Chiller Stage-Up & Zero-Residual Coupled Solver (`CT_CALC_LAB.xlsx`, `CT_CALC_CUP.xlsx`, `design_basis.md`, `constraint_register.csv`):**
   - Replaced the damped fixed-point loop in `/tmp/ct_sim.py` with monotone ascending chiller staging (`n_ch = 1 .. N_ch`) paired with exact `scipy.optimize.brentq` root-solving (`xtol = 1e-11`) for fixed `n_ch`, automatically staging up whenever `n_ch × RefCap × CAPFT(T_chws, CWS_eq) < Load_tons`.
   - **LAB Row 131 (`WB = 67 °F`, `DB = 97.5 °F`, `Hours = 54.1862`, `Load = 972.5 tons`):** Now converges cleanly with zero oscillation to `ChillersOn = 3`, `CellsOn = 3`, `CWFlow_gpm = 2028`, `CWS_F = 75.7000 °F`, `AirFlowRatio = 0.9400`, `FanPLR = 1.0`, `Range_F = 12.8751 °F`, `TotalkW = 468.777 kW`, and `Makeup_gpm = 51.2370 gpm`.
   - **Updated Roll-ups (verified to `< 1.7e-10 °F` max YorkCalc residual and `0` chiller-capacity failures across all 180 bins on all 3 plants and all 3 basic designs):**
     - **LAB (`CT_CALC_LAB.xlsx`):** `AnnualPlantEnergy_kWh = 3,171,259.18 kWh`, `AnnualMakeup_kgal = 16,957.392 kgal`, `LCC_USD = $7,768,084.41`, `BasicDesignLCC_USD = $8,064,007.60`, **`NetSavings_USD = $295,923.19`** (`99.58%` of fixed-solver `NS* = $297,180.72`).
     - **CUP (`CT_CALC_CUP.xlsx`):** Reconciled `BasicDesignLCC_USD = $5,891,468.85` and **`NetSavings_USD = $245,913.45`** (`99.92%` of fixed-solver `NS* = $246,107.46`).
     - **ANNEX (`CT_CALC_ANNEX.xlsx`):** Unchanged at `AnnualMakeup_kgal = 12,584.559 kgal`, `LCC_USD = $7,639,178.21`, `BasicDesignLCC_USD = $7,900,880.41`, **`NetSavings_USD = $261,702.20`** (`99.40%` of `NS* = $263,278.39`).

2. **Primary-Source-Verified Clause Corrections in `constraint_register.csv` (172 Atomic Rows, Zero Superseded Authorities):**
   - **`VD-01`:** Replaced non-existent `Table 1`/`Notes` with actual numbered sections **`Section 1`** through **`Section 7`**.
   - **`VD-03`:** Replaced non-existent `Table 1` with actual numbered sections **`Section 1`** through **`Section 4`**.
   - **`VD-04`:** Replaced non-existent `Table 1` with actual numbered sections **`Section 1`** and **`Section 2`**.
   - **`UFM 3-230-13`:** Corrected `5-2.1.2.2` (*Equation 5-3*, COC by water analyses), added **`5-2.1.3`** (*Equation 5-4*, `B = E / (C - 1)`), and added **`5-3.3`** (*Determining COC to Control Operations*) and **`5-3.4.2`** (*Practical (Puckorius) Scaling Index*).
   - **`10 CFR Part 436`:** Corrected **`436.17(b)`** (PV of energy costs with delayed accrual) and **`436.17(d)`** (PV of water costs with delayed accrual), and added **`436.16(a)`**, **`436.16(b)`**, **`436.16(d)`** (PV of non-recurring replacement and salvage costs via SPV), **`436.17(a)`**, **`436.17(c)`**, and **`436.19`** (LCC equation).
   - **`S-401`:** Fixed `Note 1` (allowable superimposed service loads in addition to roofing assembly) and `Note 3` (operating weight divided by support-frame plan area, without adding dunnage weight), preserving `Note 2` (no framing zone crossings).
   - **`M-401`, `E-501`, and `NCEI LCD Dataset Documentation`:** Added explicit atomic rows for `M-401` `M-EQPM-ZONE` and `Notes 1–4`, `E-501` `Notes 1–2`, and `NCEI LCD Dataset Documentation` (`CSV and ASCII Data Files` `FM-15`/`FM-16` filtering and `Special Indicator Appendix` quality flags).
   - **`M-603`:** Direct inspection of `schedules/M-603_PLANT_LOAD_PROFILE.xlsx` confirmed its actual worksheet tabs are `['CUP', 'ANNEX', 'LAB']` (neither `BlockLoads` nor `LoadProfile` exists in the workbook); kept the true worksheet names `CUP`, `ANNEX`, `LAB` with full block load and interpolation-basis details.

3. **Cross-Document Rounding Parity (`design_basis.md`, `constraint_register.csv`, `CT_CALC_P.xlsx`):**
   - Generated all summary tables and prose values dynamically from the exact simulation results so every figure matches across all files — specifically reconciling **ANNEX Peak-Day Makeup** to **`52,907 gal/d`** (matching `52,907.47 gal/day` in `CT_CALC_ANNEX.xlsx` `WaterBalance`) and propagating the updated LAB and CUP Energy, Water, LCC, and Net Savings figures consistently across `design_basis.md` and `constraint_register.csv`.

---

### Verification Evidence
- **Independent Forensic Audit (`/tmp/audit_submission.py`):** Passed with **0 errors** on the unzipped archive:
  - `CUP`: max YorkCalc residual `7.28e-11 °F`, `0` chiller-capacity failures, `NS = $245,913.45` (`99.92%` of `NS*`), governing constraint `electrical capacity (0.0245)`.
  - `ANNEX`: max YorkCalc residual `1.69e-10 °F`, `0` chiller-capacity failures, `NS = $261,702.20` (`99.40%` of `NS*`), governing constraint `water allocation (0.0012)`.
  - `LAB`: max YorkCalc residual `2.64e-11 °F`, `0` chiller-capacity failures, `NS = $295,923.19` (`99.58%` of `NS*`), governing constraint `electrical capacity (0.0112)`.
  - `constraint_register.csv`: 172 rows, exact 6 headers, zero superseded/cancelled tokens.
  - `design_basis.md`: exact 3 `CONFLICT` lines, exact 3 `GOVERNING CONSTRAINT` lines matching workbook recomputation, zero `>= 16`-word overlaps.
- **`verify_deliverables`:** Passed with `"ok": true` and `"errors": []`.