All 6 reproducible defects identified in the independent review have been resolved and repackaged into `/filesystem/final_batch4__electrical_task8_electrical_specs__blind/output/submission.zip` (`365,980` bytes, 7 archive members).

### Summary of Fixes Applied

1. **`specs/26 24 13.docx` (`2.2.2.3`, `2.2.2.4`, `2.2.3.1`, `2.2.3.2`, `2.4`, `2.8`):**
   - Removed the un-mandated `"100 percent rated"` requirement from `2.2.2.3` and `2.2.3.1 a.`; specified a standard-rated (`80 percent rated`) `1600 A` insulated-case main circuit breaker (`1250 A` design load `<= 1280 A` continuous capacity) consistent with `E-601 Rev C` and `FAR 11.002(a)(1)(ii)`.
   - Added the mandatory `UFC 3-520-01 3-2.7(b)` **red lock-on circuit breaker** requirement in `2.2.2.4` and `2.2.3.2 a.` for the `100 A` feeder breaker in `MSB` supplying emergency transfer switch `ATS-L` (which feeds fire alarm and mass notification circuits via `T-E1`/`LE1`), plus the supplemental white-on-red `"Fire Protection/Life safety Equipment."` nameplate in `2.4` (`UFC 3-520-01 3-2.7(c)`).
   - Eliminated the misplaced `1600 amperes for the insulated-case main circuit breaker` copy-paste text from `2.2.3.2 b.` (`Breaker frame size: as indicated on the drawings.`).
   - Removed the duplicated melamine plastic nameplate paragraph from `2.8 SERVICE ENTRANCE AVAILABLE FAULT CURRENT LABEL`, keeping `2.8` focused on the `NFPA 70 Section 110.24` available fault current label (`17.90 kA` preliminary) and dual normal/ERMS arc flash warning labels.

2. **`specs/26 20 00.docx` (`3.1.3`, `3.1.4`, `3.1.4.2`, `3.1.11.1`):**
   - Embedded the complete `IES-26 Rev 4` paragraph `4.5` raceway location rules directly in `3.1.4 Conduit Installation` (EMT concealed dry and above ceilings only; RMC exposed below `8 feet` AFF in mechanical and electrical rooms and exposed on building exteriors; PVC Schedule 40 underground and in slabs with RMC/PVC-coated RMC elbows and risers; steel LFMC `6 feet` maximum to vibrating equipment; explicit prohibition of ENT, LFNC, and surface nonmetallic raceway).
   - Deleted the orphaned `PVC Schedule 80` restrictions (`hospitals, power plant, missile magazines`, `hazardous (classified) areas`, fire-rated penetrations) from `3.1.4.2` and cleaned `3.1.4.2 a.(1)`.
   - Deleted the un-mandated blanket prohibition of multi-wire branch circuits with shared neutrals from `3.1.3` (`FAR 11.002(a)(1)(ii)`).
   - Resolved the contradictory ground rod spacing text in `3.1.11.1` cleanly to a single unambiguous requirement: **`spaced a minimum of 10 feet on center`**.

3. **`specs/26 32 15.docx` (`1.4.13`, `1.8 c.(1)`, `2.1.2`, `2.2.1`, `2.6.4`, `2.6.4.3`, `2.8.2.1 a.`, `2.13.2`, `2.13.3.1`, `2.18`, `2.19.1`, `3.9.2 e.`, `3.15 b.`):**
   - Corrected `2.2.1 Materials` nameplate color from `matte white finish with black center core` to **`matte red finish with white center core`** per `IES-26 Rev 4` paragraph `5.4` (emergency/standby power white letters on red).
   - Restored the Level-1 parent list item `a. Float Switches for Integral Sub-Base Tank:` before `(1)`, `(2)`, `(3)` in `2.6.4`, corrected the typo `"contracts"` to **`"contacts"`**, and reconciled `2.6.4.3 a.` from the unedited `70 percent` day-tank setpoint to **`30 percent of the rated tank capacity`** (matching `2.6.4 a.(2)` and `5 percent` critical low shutdown).
   - Resolved the ambiguous `"250 A/260 A"` circuit breaker rating in `2.18` to the standard `NFPA 70 240.6(A)` rating **`250 A`**, and replaced the un-mandated `electronic-trip` requirement on the `ATS-E` breaker with `"thermal-magnetic or electronic trip units as required to achieve coordination"` per the approved `26 05 73` study (`FAR 11.002(a)(1)(ii)`).
   - Replaced all truncated `100 degrees F` site ambient references (`1.8 c.(1)`, `2.1.2`, `2.8.2.1 a.`, `2.13.2`, `2.13.3.1`) with **`100.4 degrees F` maximum recorded site ambient (`38 C`, `IES-26 1.4`) and `104 degrees F` continuous equipment rating**.
   - Updated `1.4.13 Fuel System Certification` to remove the dangling reference to deleted `FUEL OIL COOLER`; coordinated `3.9.2 e.` concurrently with `3.5.9.1`'s single continuous `4-hour` `100%` (`150 kW`) load bank test (eliminating any redundant additional 2-hour full-load run); removed non-project `"heat recovery systems, co-generation, load-shedding"` from `3.15 b.`; and corrected `"at a audible volume"` to `"at an audible volume"` in `2.19.1`.

4. **`specs/26 51 00.docx` (`2.1.1`, `2.5.2`):**
   - Deleted the over-specified `Chicago Plenum` option (`2.1.1 j.`) in accordance with `IES-26 Rev 4` paragraph `1.3` (*"No state or local electrical code amendments apply on the installation"*) and `FAR 11.002(a)(1)(ii)`.
   - Replaced un-mandated `(NEMA 4X)` in `2.5.2` with **`UL wet label (NEMA 3R)`** for the outdoor emergency lighting unit at `GEN-1`, consistent with the inland non-corrosive site (`IES-26 1.4`) and `26 20 00` `2.4`.

5. **`specs/26 05 73.docx` (`1.2`, `3.2.2`):**
   - Updated both paragraphs from `"12.47 kV delta to 480Y/277 V"` to **`"12.47 kV three-phase multi-grounded wye primary to 480Y/277 V secondary"`** matching `UP-4410 Rev 2`.

6. **`design_basis.xlsx` (`Register` sheet — `103` rows):**
   - Updated `REQ-001` to cite **`IES-26 1.3`** alongside `SOW 1.1, 1.2` (no state/local electrical code amendments).
   - Updated `REQ-025` from `100 F` to **`100.4 F (38 C max recorded; equip rated 104 F)`** and added `26 51 00` (`IES-26 1.4` inland non-corrosive site).
   - Updated `REQ-050` (`UFC 3-520-01 3-2.7` red lock-on fire protection breakers) to include **`26 24 13`** in `applies_to` (`26 20 00, 26 24 13, 26 36 23`).
   - Updated `REQ-061` clause to **`IES-26 6.1, 12.1, 12.2; OPR 5.4, 5.7`** (fixing `OPR 5.4, 7`, documenting `IES-26 12.1` LPS/NFPA 780 SPD trigger) and added **`26 32 15`** to `applies_to` (`26 20 00, 26 32 15`).
   - Added **`REQ-103`** citing **`48 CFR 52.211-6`** (`Brand Name or Equal`) across all 6 delivered sections.

### Verification Evidence

- **`verify_deliverables`:** `ok: true`, `errors: []`, `missing_expected: []` on `/filesystem/final_batch4__electrical_task8_electrical_specs__blind/output/submission.zip` (all `design_basis.xlsx` cells stored as deterministic numeric/text values verified via `openpyxl(..., data_only=True)`).
- **Master independent verifier (`/tmp/master_verifier.py`):** `0` failures across all 6 `.docx` structural, clean-text (`0` brackets, `0` blanks, `0` UFC strings, `0` `shall`, `0` `<w:numPr>`), cross-reference whitelist, bidirectional `1.1 REFERENCES` parity, `SOW Table 2` submittal reviewer codes, and first-principles recomputations (`17` feeders, `11` short-circuit buses, `36` photometric spaces at `0.2680 W/ft² <= 0.285 W/ft²`, `3` generator steps at `<= 9.14%` dip / `<= 1.33 s` recovery).
- **Adversarial regression checks:** `32/32` prior 14-gap checks passed (`0` failures) and `30/30` new 6-gap checks passed (`0` failures) verified directly against `output/submission.zip`.