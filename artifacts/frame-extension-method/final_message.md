The complete 4D construction sequence and temporary-works method package has been generated, optimized, independently verified, and packaged into the final submission archive.

### Deliverable Paths
- **Primary Graded Archive:** `/filesystem/field_eng__constructability_4d__blind/output/submission.zip` (19,742 bytes, 6 archive members at root)
- **Loose Deliverable Files (mirrored inside `submission.zip`):**
  - `/filesystem/field_eng__constructability_4d__blind/output/construction_sequence.csv` (294 activities across all 42 zone-lifts)
  - `/filesystem/field_eng__constructability_4d__blind/output/stability_check.csv` (42 zone-lift lateral stability checks)
  - `/filesystem/field_eng__constructability_4d__blind/output/occupancy_report.csv` (42 zone-lift occupancy, shoring, crane, and laydown records)
  - `/filesystem/field_eng__constructability_4d__blind/output/temporary_works.json` (complete temporary-works specification for all 42 zone-lifts)
  - `/filesystem/field_eng__constructability_4d__blind/output/constraint_register.csv` (130 atomic, verified governing requirements across `TWP-09 rev C` and all 6 adopted `29 CFR` standards)
  - `/filesystem/field_eng__constructability_4d__blind/output/method_note.md` (1,823 words covering authority resolution, striking/reshoring method, zone-by-zone governing constraints, applied margins, and LivingBIM CC BY 4.0 attribution)

---

### Key Quantitative & Engineering Results

1. **Governing Authority & Exclusions**
   - Enforced **TWP-09 rev C** and `programme/activity_list.csv` (294 activities, 308 precedence dependencies matching `precedence_index.csv` identically), alongside adopted OSHA standards `29 CFR 1926.450`, `1926.451` (up to `(g)(4)(ii)`), `1926.703`, `1926.250`, `1926.34`, and `1926.1408`.
   - Rejected and excluded superseded `TWP-09 rev B`, superseded `baseline_programme_revA.csv`, and out-of-scope `MS-14` facade replacement from all calculations and from `constraint_register.csv`.

2. **4D Schedule & Optimization Performance (Multi-Start Parallel SA + LNS + HiGHS Fix-and-Optimize MILP)**
   - **Contract Completion:** Final activity completes on **day 207** (43-day margin below the 250-day limit); final `RS-16` reshore removal completes on **day 226** (24-day margin below day 250).
   - **Mean Zone-Lift Finish:** **94.29 days** (`Sum(log(price)) = 287.10594`, within **2.89%** of the unattainable continuous fractional LP relaxation lower bound `285.91064` with 42/42 free diaphragms).
   - **Pricing Breakdown (All 42 Zone-Lifts):** Temporary works = **25,424.0 units**, programme duration cost = **15,840.0 units**, total = **41,264.0 units**.
   - **Peak Daily Site Resource Utilization (All Hard Caps Satisfied):**
     - Tower crane: **9.66 / 10.00 hr/day**
     - Gangs: **7 / 8 active activities/day**
     - Laydown: **16 / 16 units/day**
     - Stair-core zones in primary shoring: **1 / 1 max** (`Z-A-N`, `Z-B-S`, `Z-E-S`)
     - Scaffold yard stock: **114.00 / 120.00 ft** exterior face (**119.0 / 120.0 ft** even under full erected bay length `bays × 7.0 ft`)
     - Shoring yard stock: **3,594.1 / 3,600.0 sf** standard (**3,594.1 / 3,600.0 sf** even when conservatively double-counting `125%` area on strike/reshore transition days)
   - **Vertical Support & Zone Exclusivity:** Enforces `TWP-09 7.2` (no two lifts active simultaneously in the same zone) plus full 28-day curing and reshore removal of the supporting slab below (`model/storey_schedule.csv` `supported_by`) before any upper-lift activity begins.

3. **Temporary-Works Design Summary**
   - **Shoring & Reshoring:** Early striking (`7 days` for `M40-PUMP` Bands A–D, `4 days` for `M50-HE` Bands E–G) with concurrent `RS-16` reshoring at `8.0 ft × 8.0 ft` orthogonal centres (`ceil(dx/8) × ceil(dy/8)` posts, `install_day = STRK.start_day`, `remove_day = POUR.finish_day + 28`). Primary shoring uses `SP-16` (`16.0 ft >= 13.836 ft`, `6,000 lb`) on orthogonal `ceil(dx/s) × ceil(dy/s)` grids: `3.5 ft` on L2 Bands A–C (`387.6 psf`, `4,748.1 lb/post`) and Bands E–G (`397.6 psf`, `4,870.6 lb/post`), and `4.0 ft` on pump-unoccupied zones (`372.6 psf`, `5,961.6 lb/post`).
   - **Access Scaffolds:** `SF-3` (`3` `PL-95` planks/bay = `28.5 in` full width, `4,500 lb` capacity, gap `7.5 in <= 9.5 in`) for light (`750 lb` MIL) and medium (`1,000 lb` MIL) duty; `SF-5` (`6` `PL-95` planks/bay = `57.0 in` full width, `9,000 lb` capacity, gap `3.0 in <= 9.5 in`) for heavy (`1,750 lb` MIL) duty in Bands E–G. `hook_on_ladder` access with rest platforms (`platform_levels = 2`) on all L3 (`35.42 ft`) and L4 (`52.08 ft`) zone-lifts; `42.0 in` guardrails (`(bays + 2) × platform_levels`), `12.0 in` front-edge gap (`<= 14.0 in`), mudsill bearing `546.0–1,553.0 psf` (`<= 2,000 psf`), `3` tie columns on 5-bay (`35 ft > 30 ft`) Band B scaffolds, and tie elevations at `[13.0]` / `[13.0, 32.5]` / `[13.0, 32.5, 52.0]` (`SF-3`) and `[]` / `[19.5]` / `[19.5, 45.5]` (`SF-5`).
   - **Lateral Stability:** **32/42** zone-lifts utilize cured, stripped same-level `adjacent_diaphragm` restraint (`braced_bays = 0`, `capacity_lb = 100,000.0`); **10/42** use `XB-1` `temporary_bracing` (`2` or `3` braced bays = `8,000` or `12,000 lb >= demand_lb`). All 42 rows pass.
   - **Tower Crane & Overhead Power Line:** Single central standing position **`CP-C`** (`98.0, 118.0`) serves all 42 zone-lifts within `105.14 ft <= 140.0 ft` with positive hook margin across all 14 zones (including `13,674 lb` `30"×30"` Band D columns and tightest margin `9,403.3 >= 8,752.0 lb` at `Z-A-N`). `29 CFR 1926.1408` **Option 3** applied for the `34.5 kV` uninsulated north line at `155.0 ft` (`min_approach_ft = 10.0`, `demarcated_radius_ft = 138.0`).

---

### Verification Evidence
- **Independent Black-Box Replay (`/tmp/verify_package.py` reading solely from `output/submission.zip` and the pristine input corpus):** Passed with **0 errors and 0 warnings** across archive integrity, all 294 activities and 308 precedence edges, exact day-by-day resource and stock replay (both standard and strict `1.25×` transition-day shoring stock, plus `bays × 7.0 ft` scaffold stock), all tolerance checks, cross-file identity checks (`occupancy_report.csv`, `stability_check.csv`, `temporary_works.json`), all 31 `TWP-09_parameters.csv` entries, CFR clause existence verification, zero superseded/out-of-scope citations, and zero ≥ 16-word verbatim overlaps.
- **Built-in Deliverable Verification (`verify_deliverables`):** `ok: true`, `errors: []`, `warnings: []`, `summary: "profile=design_package_zip; checked=3 deliverables; ALL_OK"`.