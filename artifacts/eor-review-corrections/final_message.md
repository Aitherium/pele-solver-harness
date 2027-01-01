All four adversarial verification findings have been resolved and `/filesystem/dc_structural__eor_revision__blind/output/submission.zip` (`39,943 B` compressed / `73,709 B` uncompressed, exact 7 top-level files) has been rebuilt and re-verified.

### Summary of Fixes Applied

1. **Registered `ER 1165-2-217` Chapter 4 Clauses (`4.4`, `4.4.1`, `4.7.1.5`, `4.7.4`) & Updated `design_basis.md` / `disposition_register.csv`:**
   - Added atomic rows in `constraint_register.xlsx` (`RQ-065` through `RQ-068`, within `117` clean sequential rows `RQ-001`–`RQ-117`, strictly `<= 400`) covering:
     - `ER 1165-2-217` **`4.4`** (`Review Team`): prohibits checkers/reviewers from checking work they produced themselves (reinforcing `CHK != DES` / `CHK != DRW` on BP-2 `S-301` and BP-3 `A-501`).
     - `ER 1165-2-217` **`4.4.1`** (`Reviewer Expertise`): requires discipline-qualified expertise for graphic/plan Quality Checks under Paragraph `4.7.1.5`.
     - `ER 1165-2-217` **`4.7.1.5`** (`Quality Checks on Graphics and Plans`): mandates that reviewers checking graphics/plans initial and **date** every graphic/plan reviewed/checked (governing void basis for undated markups `EOR-2-019` and `EOR-3-020`).
     - `ER 1165-2-217` **`4.7.4`** (`Review Documentation and Records`): mandates traceable check documentation for graphics/plans, comments, responses, and resolutions.
   - Updated `design_basis.md` to explicitly cite `ER 1165-2-217` Paragraphs `4.7.1.5` and `4.7.4` for voiding undated markups (`EOR-2-019`, `EOR-3-020`) and Paragraph `4.4` for independent checking (`CHK != DES`, `CHK != DRW`), and updated `disposition_register.csv` `RESOLUTION` for `EOR-2-019` and `EOR-3-020` to cite `ER 1165-2-217 Paragraph 4.7.1.5`.

2. **Corrected Reviewer Count in `constraint_register.xlsx` (`reviewer_roster.csv`):**
   - Corrected `RQ-112` (`document = project/review/reviewer_roster.csv`, Excel row `113`) from `8 authorized reviewers` to **`10 authorized reviewers (9 PE/RA + 1 Construction Representative)`**, matching all 10 entries in `project/review/reviewer_roster.csv`.

3. **Corrected `FC 1-300-09N` `7-7.1` Scope & Registered `A/E/C Graphics R2.2` Section `2.2` and `A/E/C CAD R6.2` Section `4.2.1`:**
   - Corrected `RQ-013` (`FC 1-300-09N` `7-7.1`, Excel row `14`) to accurately reflect its true scope under `7-7 CIVIL DRAWINGS` (Civil coordination of Vicinity Map / Location Plan / datum on the Cover Sheet with the lead discipline, confirming `G-001` stays `UNCHANGED` while `GI-001` carries the re-issued Drawing Index).
   - Registered **`A/E/C CAD Standard Release 6.2` Section `4.2.1`** (`RQ-046`, `General Levels/Layers`: mandatory `G-` discipline designator for general annotation layers usable across all disciplines) and cited Section `4.2.1` alongside `Appendix A` in `design_basis.md` Section `(a)`.
   - Registered **`A/E/C Graphics Standard Release 2.2` Section `2.2`** (`RQ-052`, `Cover Sheet`: mandatory Sheet Identifier `G-001`) and cited Section `2.2` in `design_basis.md`.

4. **Eliminated Non-Verbatim Fused Clause Token `Paragraph 3a` in `design_basis.md`:**
   - Rewrote `(CO Memorandum Paragraph 3a)` in `design_basis.md` Section `(b)` as `(CO Memorandum Paragraph 3, option (a))` and replaced `Course 3a` / `Course 3b` with `Option (a) (CO Memorandum Paragraph 3)` and `Option (b) (CO Memorandum Paragraph 3)`.

---

### Post-Fix Verification Results

- **`verify_deliverables`:** `ok = true`, `errors = []`, `missing_expected = []`, clean archive and `openpyxl(..., data_only=True)` readable `CONSTRAINT REGISTER` worksheet (117 pure-value rows `RQ-001`–`RQ-117`, zero formula errors or placeholders).
- **Backtick-Aware Citation Audit:** `0` non-verbatim authority tokens across all 7 files (`3a`/`3b` occurrences in `design_basis.md` = `0`); `117/117` constraint-register rows verified directly against their own cited governing shipped files (`0` unmatched clauses, `0` rejected-document citations).
- **Licensing (16-Word Anti-Copying) Audit:** `0` verbatim runs >= 16 words across all 7 deliverables (maximum overlap remains **8 words**).
- **Cost Ledger & Packaging Unchanged (Global Optima Preserved):** BP-2 = **`$57,344.56`** (`AMENDMENT 0003`, 3 bundles `35.2 / 38.3 / 46.0 MB`, `14` production days, `D = 1`, Option `2` set-wide); BP-3 = **`$46,003.04`** (`PRE_ADVERTISEMENT_REISSUE`, 2 bundles `45.5 / 45.7 MB`, `12` production days, `D = 0`); combined total = **`$103,347.60`** (`$0.00` discrepancy against inner markup area; `< 0.24%` vs. raw `annot.rect`).