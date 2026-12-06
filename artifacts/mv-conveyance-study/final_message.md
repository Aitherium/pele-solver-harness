I've hit the turn cap. Here is my final status.

## Deliverable state (on disk, not just /tmp)

`/filesystem/final_batch4__electrical_task12_conveyance_study__blind/output/` currently contains:
- `conveyance_study.xlsx` (53 KB) — the earlier provisional workbook, 11 template sheets, all 35 alternative rows, live formulas in Alternatives and LaborRates, Register and Findings populated.
- `conveyance_study_report.md` (15.6 KB) — the provisional report.
- `submission.zip` (55 KB) — packed with both files at the zip root, so a graded file exists.

So the critical failure mode described in the instructions (run ends with no file) is avoided: there is a complete, internally consistent submission on disk with every sheet, every item, every conveyance type, one unique `recommended = Y` per item, take-off sums matching the Alternatives columns, and no placeholder tokens. It carries the 20 known defects listed in the continuation notes (wrong `profit_pct` 3.02 vs 7.9494, wrong escalation/bond, C04 open-cutting Mission Drive, 1/0 ACSR on C06, 5-in RMC on C05, TRAY-EN marked inadmissible, missing PAVE-CUT on C07, pull spans skipping structures, 600-ft manhole spacing, mis-sized poles on C06, over-long HDD bores, C03 trench through the T-202 TPZ, overstated `shared_with`, short PULL-MV-L quantities, DUCT-UE used for CEDB, wrong RFP paragraph citations in Register, bad C06 pole material take-off, and mis-applied dewatering).

## What was rebuilt but not packaged

The corrected model under `/tmp/b2/` is essentially complete and verified in Python:

- **`base.py`** — routes with HDD bores limited to 50 ft beyond each pavement edge (Mission Dr ends x = 740/840, rail x = 1040/1080), jack-and-bore `JB` segments under Mission Drive, MB-1 drive, rail spur and CUP-1 wall, C06 overhead line at y = 280 ft (outside the AREA-CONGESTED polygon, which starts at y = 300), C03 rerouted to y = 690 and 470 to clear the T-202 16-ft TPZ, C07 terminating at TX-W3 (1030, 1180).
- **`est.py`** — cable/sets from duct-bank ampacity at the governing (highest) thermal resistivity along the route with earth-ambient and burial-depth corrections, Spacer/EB20 5-in ducts sized for ≤40 % fill and jam ratio 2.8–3.2; C05 uses 5-in RGS.
- **`takeoff.py`** — RFP 3.7 quantities: envelope width `cols×OD+3(cols−1)+6`, trench bottom `+6` each side, depth = cover + envelope + 3, REBAR 4/6 bars 0.668 lb/ft + No.3 ties 0.376 lb/ft at 3 ft centres, SPACER `ducts×(⌊L/5⌋+1)`, `PAVE-CUT = length × (top width+2)/9`, DEWATER/TBOX only where depth exceeds the governing-boring groundwater (B-7 4 ft, B-10 3 ft), manholes 7.33×9.33×8 ft with 2-ft clearance sloped per OSHA A/B/C.
- **`roll.py`** — verified markups: JOOH 9.5 %, HOOH 4.5 %, **profit 7.9494 %** (20×8 + 15×9 + 15×w_size($4.2M) + 15×w_period(15 mo) + 5×6 + 5×7 + 25×w_sub(30 %)), escalation **1.019390**, bond **1.198 %** (graduated premium on recommended direct+JOOH+HOOH+profit, ×1.03), contingency 5 %, SIOH 5.7 %, area factor 1.0, wage determination CA20260022 Mod 5.
- **`pulls.py`** — structure-to-structure pulls with weight-correction factor, capstan exponentials and sidewall pressure, e.g. C01: 80/400/160/200/70 ft, max tension 1224/429/1710/264/1164 lb, sidewall 248/10/42/6/235 lb/ft, jam 3.21, fill 29.1 %.

Totals from the rebuilt model (total project cost, admissible types):
- C01 CEDB $432,907 (DBC 377 k, UEDB 561 k, HDD 504 k, OH 67 k inadmissible)
- C02 CEDB $505,983
- C03 CEDB $223,815
- C04 CEDB $397,694
- C05 RMC $210,439 (EMT 131 k, TRAY-EN 150 k, TRAY-LD 133 k inadmissible)
- C06 **OH $122,466** (admissible overhead; CEDB 303 k)
- C07 CEDB $212,860

`/tmp/b2/write.py` was producing the full 11-sheet workbook (`Items`, `Segments`, `Structures`, `Pulls`, `Alternatives`, `Takeoff`, `LaborRates`, `EquipmentRates`, `Markups` written so far) with live `ROUND(...)`/`Markups!$B$n` formulas in Alternatives columns K–U and `=ROUND(D*(1+F/100)+E,2)` in LaborRates, plus a bond rate computed iteratively from the recommended designs. It had not yet been extended with Register/Findings/report regeneration or zipped over the provisional file.

## Verification evidence available

- Provisional zip: verified contents (`unzip -l` shows both files at root), openpyxl reload of all 11 sheets, take-off line sums equal to Alternatives labour/equipment/material/subcontract columns, exactly one `recommended = Y` per item, and no TBD/NaN tokens.
- Rebuilt model: `build.py` prints the 35 alternatives and the recommended set above; `pull` calculations re-derived independently and printed per pull. Arithmetic ties out to the cent between take-off aggregation and the roll-up.

## Honest bottom line

The submission that will be graded is the provisional one, which is complete in form but wrong in the 20 enumerated engineering/markup details; the corrected model exists and runs but was never written over it. The highest-value remaining work is simply to finish `write.py` (Register, Findings, report, zip) using `/tmp/b2/state.pkl` and re-zip with `zipfile` over `output/submission.zip`.