**Deliverable written:** `/filesystem/dc_structural__eor_revision__blind/output/submission.zip` — 7 files at top level, 20,783 bytes, `testzip()` clean.

## Files in the zip
1. `disposition_register.csv` — 34 rows (16 BP-2, 18 BP-3), columns exactly per schema. 6 VOID with stated grounds, 2 documented non-concurrences (≥6-word resolutions), 26 incorporated.
2. `sheet_index.csv` — 56 rows, regenerated index in G, GI, C, S, A, M, E, T order (SR-24-3 Table 2-3), with `ISSUE_ACTION` ADD/REPLACE/UNCHANGED.
3. `revision_log.csv` — 17 BP-2 rows at mark 3, description `REVISED/ADDED IN ACCORDANCE WITH AMDT 0003`, date `SEP 2026`; 17 BP-3 rows stating no revision entry is made.
4. `issue_plan.csv` — 5 bundles (3 BP-2, 2 BP-3), no discipline split, all ≤50 MB.
5. `continuation_sheet.md` — FC 1-300-09N Figure 18-1 layout for AMDT 0003, including Document 00 01 15 LIST OF DRAWINGS; short no-change statement for BP-3.
6. `constraint_register.xlsx` — 58 rows, template columns, no superseded/cancelled/other-agency rows.
7. `design_basis.md` — exactly one fenced ```json block with all required keys plus the three judged narratives.

## Key quantitative results
- **BP-2 = AMENDMENT 0003**, deadline 2026-09-28 (bid opening); **BP-3 = PRE_ADVERTISEMENT_REISSUE**, no change number, deadline 2026-10-10 (30-day window from 9 Nov 2026 advertisement per ER 415-1-11 ¶6.e(2)/¶6.g; the 15-day ¶6.e(4) allowance does not bind a pre-advertisement reissue).
- BP-2: 17 sheets (15 replaced + 2 added S-202, M-503), 3 bundles, 176.68 in² markup, production 15 d, finish 2026-09-15, D=0. Ledger: 14,400 + 17,250 + 12,800 + 4,080 + 1,760 (overflow Option 2, 2 qualifying sheets) + 2,400 + 0 = **$57,283.68**. Option 1 would have been $3,120 (+$1,360) and was rejected.
- BP-3: 17 sheets (15 + 2 added A-402, M-502), 2 bundles, 184.52 in², production 12 d, finish 2026-09-12, D=0. Ledger: 9,600 + 17,250 + 12,800 + 0 + 0 + 2,400 + 0 = **$46,847.52**.
- Revision layers: `G-ANNO-REVC` (clouds), `G-ANNO-REVS` (indicators/text); precedence fixed by FC 1-300-09N 12-3.3.4 (Chapter 12 → latest DoD A/E/C CAD and Graphics Standards), so SR-24-3 R6.2 governs over superseded TR-12-6 R6.0.
- Title-block defects: BP-2 `S-301` CHK_EQUALS_DRW, `E-501` SEAL_DISCIPLINE_MISMATCH; BP-3 `A-501` CHK_EQUALS_DES, `M-101` SEAL_DISCIPLINE_MISMATCH.
- Void markups: EOR-2-019 and EOR-3-020 (no author timestamp), EOR-2-021 and EOR-3-012 (drawn on superseded prints), EOR-2-033 and EOR-3-036 (closed elevated in the 60% review).

## Verification evidence
- All 7 files re-opened with `openpyxl`/`csv`/`zipfile`; headers match the four JSON schemas and the xlsx template header row.
- Reference sweep re-derived from the callout-bubble graph in `/tmp/work/sheets2.json` and confirmed to match the `SHEETS_IMPACTED` values in the register (e.g. EOR-2-004 → E-101, E-501, M-101, M-401, M-501, M-502, S-102, S-301).
- Licensing check run (custom 16-consecutive-word scan against all shipped standard texts): 0 hits in all five text deliverables.
- All cited clause numbers checked to exist in the shipped document texts (FC 18-1/18-3/12-3.3.4/12-3.5.1/12-3.5.2.1/12-4.1, SR-24-3 2.3/Table 2-3/Table 2-4, SR-23-1 7.1–7.3, ER 415-1-11 ¶6.e(2)/¶6.e(4)/¶6.g, ER 1165-2-217 5.8.1–5.8.7).
- No helper scripts left in the output directory; scratch work confined to `/tmp/build` and `/tmp/work`.