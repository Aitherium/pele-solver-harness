Both gaps identified by the adversarial verifier have been fixed in `/filesystem/final_batch4__electrical_task17_ec_0205_d100__blind/output/submission.zip` and independently verified across all 5 archive members.

### Gaps Fixed
1. **Cross-Document `bom.csv` Row-Count Reconciliation (`register.csv` row `E-21`)**:
   - Computed `n_attr_rows = 83`, `n_purch_rows = 17`, and `n_bom_rows = 100` programmatically directly from the generated `bom.csv` rows (101 lines including header) and updated `register.csv` row `E-21` (`how_satisfied`) to state `"all 100 BOM data rows (83 attribution + 17 purchase)"`.
   - Added an explicit programmatic assertion in `/tmp/verify_submission.py` enforcing exact row-count parity between `bom.csv` and `register.csv` row `E-21`.
2. **Complete Excluded Screened Match-Line Reference Symbol Census (`register.csv` row `E-05`, `basis.md` §1.4 & §2 `C1`)**:
   - Independently inspected all match-line overlap strips across `E-201`, `E-202`, `E-203`, and `E-204` (both Match Line A at `X = 14400 mm` and Match Line B at `Y = 14400 mm`) via FFT matching and visual strip inspection (`read_image`), confirming **13 excluded screened gray reference symbols (`9` complete + `4` viewport-border-clipped)** and **0 double-counts**:
     - `E-201` east of Match Line A: `5` complete (`4 × R1` at `X = 14532 mm`, `Y = 1775, 4778, 10176, 12576 mm`, plus `1 × J1` at `(15383, 9496) mm` — active on `E-202`).
     - `E-201` north of Match Line B: `2` complete `J1`s at `(3781, 14897) mm` and `(11700, 14897) mm` plus `1` top-border-clipped `J1` at `(8303, 15494) mm` — active on `E-203`.
     - `E-202` north of Match Line B: `2` complete `J1`s at `(15664, 14899) mm` and `(19623, 14899) mm` plus `2` top-border-clipped `J1`s at `(15502, 15499) mm` and `(22703, 15499) mm` — active on `E-204`.
     - `E-203` east of Match Line A: `1` right-border-clipped `J1` at `(15502, 22697) mm` — active on `E-204`.
     - `E-202` west of Match Line A, `E-203` south of Match Line B, and `E-204` beyond Match Lines A & B: `0`.
   - Updated `register.csv` row `E-05` (`value` and `how_satisfied`) and `basis.md` (§1.4 and §2 `C1`) to document all 13 excluded screened match-line reference symbols cleanly.

---

### Updated Deliverable Summary
- **Deliverable**: `/filesystem/final_batch4__electrical_task17_ec_0205_d100__blind/output/submission.zip` (`17,008 bytes`, flat root archive with 5 files):
  - `takeoff.csv`: 17 scheduled type marks (`15` active totaling **242 devices**; `R8 = 0`, `F6 = 0`; zero unresolved symbols).
  - `locations.csv`: 140 aggregated `(sheet, type_mark, grid_bay, condition, count)` rows reconciling 100% with `takeoff.csv` (`242` devices).
  - `bom.csv`: **100 data rows** (**83 attribution rows** across 32 active `(type_mark, condition)` pairs + **17 `(PURCHASE)`/`(STOCK)` rows**, 101 lines including header).
  - `register.csv`: 23 rows (`E-01`–`E-22` including `E-04b`), zero superseded citations, zero stale counts.
  - `basis.md`: complete Basis of Estimate reconciled across all counts, match-line exclusions (13 screened reference symbols across `E-201`, `E-202`, `E-203`), unresolved items (`E-232` bay `A4`, `E-233` bay `C4`), assemblies, and totals.
- **Reconciled Totals**:
  - **Basket Total (Work Required — 83 Attribution Rows Only)**: **`$17,933.05`** (`$0.00` rounding delta)
  - **Purchase Order Total (17 Purchase Rows, +5% Spare Stock & Whole Cartons)**: **`$21,116.30`**

---

### Verification Evidence
- **Adversarial Verification Script (`/tmp/verify_submission.py`)**: All checks PASSED with 0 errors, including exact `bom.csv` row-count parity (`100 = 83 + 17`) with `register.csv` (`E-21`), exact match-line screened-symbol parity (`13 = 9 complete + 4 border-clipped` across `E-201`, `E-202`, `E-203`) across `register.csv` (`E-05`) and `basis.md` (§1.4 & §2 `C1`), zero stale strings across all 5 files, zero placeholder tokens, zero `>= 16`-word verbatim overlaps, and full `E-01`–`E-22` compliance.
- **Deliverable Gate (`verify_deliverables`)**: Returned `ok: true`, `errors: []`, `warnings: []`, `summary: "profile=design_package_zip; checked=1 deliverables; ALL_OK"`.