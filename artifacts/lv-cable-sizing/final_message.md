The complete, verified low-voltage wire schedule design package for **Building 4210 — Consolidated Support Facility (`P-4210`)** has been generated and audited at:

- **`/filesystem/electrical__lv_cable_sizing__blind/output/submission.zip`** (`53,926 bytes`, 5 top-level files):
  1. `wire_schedule.csv` — 32 power circuits (`SE-1`, `F-01`–`F-13`, `B-01`–`B-18`), exact 27-column schema (excluding out-of-scope `E-401` fire alarm circuits).
  2. `E-621_wire_schedule.dxf` — Contract sheet `E-621` (project `P-4210`, IFC 12 June 2026) with title block, general notes, complete abbreviations legend, and one single-line `TEXT` entity per circuit in exact `wire_schedule.csv` column order.
  3. `calc_book.xlsx` — Three sheets (`front_sheet`, `duct_assignment`, `cost_ledger`) written as stored numeric/string values (zero formulas per brief instructions).
  4. `design_basis.md` — Opening structured JSON block plus complete original technical narrative documenting codes of record, superseded rejections, environmental provenance, voltage-drop allocation, thermal/duct-bank/tray modeling, standardization, and cost reconciliation.
  5. `constraint_register.xlsx` — `134` atomic, single-clause compliance rows (`9` required columns, stored values only, zero superseded-as-governing citations).

---

### Key Engineering & Optimization Results

- **Codes of Record & Precedence:** `UFC 1-200-01` (01 Sep 2022, Chg 4, 17 Dec 2024) adopting **2024 IBC** and **2023 NFPA 70** (via `UFC 3-501-01`), supplemented by `UFC 3-501-01` (27 Nov 2024), `UFC 3-520-01` (16 Jan 2025), and `NSA-WR EDS-26 Rev 4` (12 June 2026). **Most restrictive requirement governs** (`G-001`, `EDS-26 Rev 4 §1.1`, `UFC 1-200-01 §2-1.2`). Superseded `EDS-26 Rev 2`, `E-601 Rev A`, non-BOD `Meridian Cable MC-BW-2025`, out-of-scope `E-401`, and native soil `0.95 K·m/W` were explicitly rejected.
- **Installed Package Cost (Global Optimum):** **`$150,976.60`**
  - Material: **`$97,196.12`** | Labor: **`$53,780.48`**
  - Net Conductors (after `-6%` campus quantity break on `40,888 ft >= 38,000 ft`, saving `$5,973.78`): **`$93,589.30`**
  - Terminations (both ends): **`$9,671.70`**
  - Interior RSC Raceway (`DB-1`, `DB-2`, `CT-R1` existing = `$0`): **`$47,715.60`**
- **Standardization (`EDS-26 §3.4.2`):** **`4`** distinct phase conductor sizes larger than `#1 AWG` (`4/0`, `300 kcmil`, `500 kcmil`, `600 kcmil`, limit `<= 5`) and `5` distinct `(size, material)` pairs.
- **Duct Bank Assignments & Neher-McGrath Thermal Performance (`LF = 1.0`, `Ta_e = 27.45°C`, backfill `0.60 K·m/W`, concrete `0.55 K·m/W`):**
  - **`DB-1` (`10` of `12` ducts available; `D11`, `D12` reserved empty):**
    - `SE-1` (`T-1 -> MSB-1`, `2000 A` bus ampacity, `1600 A` VD load): `6 × 500 kcmil CU` (`4/0 CU` EGC) in **`D1, D2, D5, D6, D9, D10`** — max `dT_m = 31.09 K` (`D6`), `348.11 A/set → 2,088.7 A >= 2,000 A`.
    - `F-10` (`MSB-1 -> ATS-1`, `600 A`): `2 × 500 kcmil AL` (`#1 CU` EGC) in **`D4, D8`** (leaving Column 3 empty as a 9-inch thermal buffer) — max `dT_m = 23.53 K` (`D8`), `302.25 A/set → 604.5 A >= 600 A`.
  - **`DB-2` (`3` of `4` ducts available; `E4` reserved empty):**
    - `F-05` (`MSB-1 -> DP-3`, `400 A`, `716 ft`): `3 × 600 kcmil AL` (`250 kcmil CU` EGC per `250.122(B)`) in **`E1, E2, E3`** — max `dT_m = 1.54 K`, `336.0 A/set → 1,008 A`, `1.538%` own / `2.581%` cumulative VD at `DP-3` (preserving `B-17` `CMP-1` `#6` lug compliance at `4.928% <= 5.0%`).
- **Roof Cable Tray `CT-R1` (`46°C`, `1030 W/m²`, `dT_s = 14.05 K`, `18 in` usable width, `16.20 in` fill cap):**
  - `F-04, F-12` = `2 × 4/0 AL` (`#3 CU` EGC) and `F-08, F-13` = `1 × 4/0 AL` (`#6 CU` EGC): `N = 18` CCC, `k_t = 1.90`, `171.93 A/set` (`343.9 A >= 310 A`; `171.9 A >= 151.25 A`), `tray_sum_od_in = 12.21 in <= 16.20 in`.
- **Voltage Drop Compliance (`T-1` secondary lugs, `480 V`, `transformer_reset = false`):**
  - All feeder chains strictly `<= 3.0%`: `MSB-1 1.043%`, `MCC-1 2.575%`, `DP-2 1.407%`, `K-13 1.547%`, `LP-1 2.749%`, `DP-3 2.581%`, `ATS-1 2.777%`.
  - All 18 branch circuits and 6 dedicated equipment feeders strictly `<= 3.0%` own and `<= 5.0%` cumulative (tightest: `B-17` at `2.347%` own / `4.928%` cum; `B-06` at `2.094%` / `4.843%`; `B-09` at `2.085%` / `4.834%`).
  - Fire pump `F-03` (`1 × #1 CU`, `#4 CU` EGC): `0.295%` own / `1.339%` cum running (`<= 5.0%`); `1.670%` own / `2.713%` cum at `543 A` LRA (`3.067%` with `SE-1 @ 2143 A`, `<= 15.0%`).
- **Critical Equipment & Margin Catches Satisfied:**
  - `LP-1` `60°C` listed lugs strictly cap `F-07` (`3 × 500 kcmil AL` @ `263 A/set = 789 A >= 781.25 A`, `K-13` `500 kcmil` max lug satisfied).
  - `F-06` (`1 × 500 kcmil CU`, `#2 CU` EGC) satisfies `K-13` `500 kcmil` max lug, `403 A >= 338.75 A`, and keeps `LP-1` at `2.749%` without adding any extra large size.
  - `B-15` (`1 × #4 CU`, `#8 CU` EGC) clears both Cascadia printed table (`74.0 A`) and exact heat-balance formula (`73.64 A`) above `65.0 A` (`60°C` lug).

---

### Verification Evidence

- **Independent Full-Physics & Cross-File Audit (`/tmp/audit_submission.py`):** Passed with **0 errors, 0 warnings** reading exclusively from `output/submission.zip` and `project/`:
  - Re-derived all 32 circuit lengths from `E-611`–`E-618` polylines + rises + `16 ft` (`100%` exact match).
  - Re-verified all 32 ampacities against both Cascadia tables and exact §4.1 heat-balance, Neher-McGrath sensitivity (`L = 44.8"`, `45.0"`, individual duct depths; `Ta_e = 27.446°C`–`27.50°C`), and roof tray solar/grouping equations.
  - Verified conduit fill `<= 40%`, jam ratio outside `[2.8, 3.2]`, `CT-R1` fill `12.21 <= 16.20 in`, strict lug `size <= max_sz` on all 32 circuits, and `250.122` / `250.122(B)` EGC sizing.
  - Verified exact `$0.0001` cost reconciliation across `wire_schedule.csv`, `calc_book.xlsx`, and `design_basis.md`, and `0` verbatim `>= 16`-word overlaps against all project PDFs.
- **8-Point Adversarial Register & Parity Regression Check:** Passed all 8 assertions (exact clause provenance for `EDS-26 Rev 4 §6.1 / §4.6.3 / §5.7 / §6.2 / §5.4`, `E-619`, and `UFC 3-501-01 §3-2.7 / §3-2.3.3`; zero unprinted `3-2.7.1` references; zero cross-document rounding discrepancies; all 27 schedule abbreviations defined on `E-621`).
- **Visual & Deliverable Checks:** Rendered `E-621_wire_schedule.dxf` and inspected via `read_image` confirming clean alignment, complete abbreviation legend, and zero text overlap or border clipping. `verify_deliverables` returned `ok: true`, `errors: []`, `missing_expected: []` (the sole informational notice confirms `calc_book.xlsx` intentionally contains stored values rather than formulas per the brief).