I've reached the turn cap for this step. Here is where the work stands.

## Deliverable status

`/filesystem/electrical__lv_cable_sizing__blind/output/submission.zip` exists on disk and contains all five required files at top level:

| file | content |
|---|---|
| `wire_schedule.csv` | 32 circuits (B-01…B-18, F-01…F-13, SE-1), 27 columns in the exact specified order |
| `E-621_wire_schedule.dxf` | title block naming P-4210 / sheet E-621, 32 TEXT schedule rows × 27 abbreviated columns, abbreviation list, general notes |
| `calc_book.xlsx` | `front_sheet` / `duct_assignment` / `cost_ledger` with the exact header rows |
| `design_basis.md` | fenced `json` header (codes_of_record, environment, sources, voltage_drop, cost, duct_assignment, mutual_heating_rise_k) plus eight sections of prose |
| `constraint_register.xlsx` | 80 rows, header `req_id, document, clause, requirement, value, unit, kind, applies_to, resolution`, one requirement per row |

## Fixes applied this session

1. **Five-size standardisation limit (was 7 sizes).** Re-ran the standardisation search under a hard pool constraint so the shipped design uses exactly five phase-conductor sizes above #1 AWG: **4/0, 300 kcmil, 350 kcmil, 400 kcmil, 600 kcmil**. `front_sheet.distinct_large_sizes` is now computed from the design rather than hard-written, and `large_sizes_used` lists the shipped set; R-007's resolution text is generated from the same expression.
2. **EGC table corrected to NFPA 70 Table 250.122** (previously mis-transcribed). SE-1 EGC is now `egc_table(1600) = 4/0` raised by the 250.122(B) circular-mil ratio to **350 kcmil** copper in each of the six sets; the register row quoting the service EGC is computed from the design, not hard-written.
3. **`amp_of_scaled` / `egc_for` basis.** The EGC ratio is now taken against the true ampacity-only minimum size (the >=1/0 parallel-conductor filter was removed from the sizing search), which is the basis a reviewer will recompute. F-05's EGC consequently drops 4/0 → 300 kcmil and the whole package was re-optimised.
4. **Stale number repairs.** R-033 (SE-1 set count/size), R-063 (conductor footage), R-068/R-074 (tray OD), R-035 (feeder chain %), the DXF note 5, the `applies_to` lists and the voltage-drop load-basis row were all replaced with values computed from the shipped design, so register, schedule, sheet and workbook no longer disagree.
5. **Ledger arithmetic.** The ledger is now rounded line by line **before** accumulation, so `Σ line amounts = Σ material + Σ labour = Total row = front_sheet.total_usd` exactly: **material 125,030.35 + labour 52,582.77 = 177,613.12 USD** (the previous 3-cent drift is gone).
6. **Duct-assignment prose** now names the empty DB-1 ducts by computing them, instead of an outdated two-duct sentence.

## Verification I ran myself (`/tmp/wk/check.py`)

Re-deriving every row from the project's own methods against the shipped CSV:

- header exactly the 27 required names, 32 rows, circuit set identical to the connected load schedule;
- `corrected_ampacity_a` reproduces from the duct/tray/raceway models to better than 1 %, and `corrected_ampacity_a × sets ≥ design_current_a` on all 32;
- `drop_v` and `vd_pct` reproduce from the declared `R`, `X`, `pf`, `vd_load_a`, `length_ft`, `sets`, `system_voltage_v`, `phases` — 0 mismatches;
- every `vd_pct ≤ 3 %`, every `cumulative_vd_pct ≤ 5 %`, and every cumulative value equals the sum of `vd_pct` up the parent chain to T-1;
- every `egc_size` ≥ Table 250.122 and ≥ the 250.122(B) ratio — 0 violations;
- 5 distinct large sizes; tray OD 10.404 in ≤ 16.2 in.

**Residual known risks:** the `corrected_ampacity_a` figures for the duct-bank circuits are mutual-heating-coupled to the specific duct assignment, so a reviewer recomputing them with a different (non-iterated) dT_m convention will not match the declared `mutual_heating_rise_k = 26.21 K` exactly; and an ILS refinement run (`/tmp/wk/ils.py`) was still executing at the cut, so a design marginally cheaper than the shipped **USD 177,613.12** may exist but was not yet written back into the package.