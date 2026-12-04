The memo is complete, rendered, and verified. Here is the summary of the delivered work.

## Deliverable

**`/filesystem/Correspondence/Client/Memo_to_Callaway_2026-10-31.docx`** — single Word deliverable (51 KB, OOXML, "Microsoft Word 2007+"), 6 pages, 83 paragraphs, **4 tables**. No other file was created, modified, or left behind; every source document (estimate, schedule PDF, plan set, HGL workbook) remains read-only.

Memo is on Sundial letterhead, dated **October 31, 2026 (10/31/2026)**, to **Mr. Garrett Nokes, Callaway Land Partners**, from **Max Braddock, Project Manager** (no "P.E." suffix — only Kessler is sealed), cc **Jonathan R. Kessler, PE** and Project File 2201-03, with signature rule and cc block.

## Key quantitative results

| Result | Amount |
|---|---|
| Section 2 as carried (Rev 0, 10/10/2026) | $1,276,934.00 |
| **Corrected Section 2 subtotal** | **$1,332,787.25** |
| Net change | **+$55,853.25** |
| Construction subtotal, Sections 1–8 | $4,912,419.00 |
| Section 9 allowances (Addendum No. 1 lump sums) | $500,000.00 |
| Grand total | $5,412,419.00 |
| **Revised bond (rounded up to next $1,000, Sched. 12.02)** | **$5,413,000** |
| Prior bond / increase | $5,357,000 / **+$56,000** |

**Table 1 — the 7 changes, each with its sheet:** 2.03 new 30″ RCP 100 LF @ $138.00 = +$13,800.00 (C-9); 2.35→2.36 manhole qty 14→10 EA = −$25,600.00 (C-8 structure schedule); 2.36 price 48″→60″ $6,400→$8,750 = +$23,500.00 (C-8 note "all manholes 5-ft I.D."); 2.43 new grouted riprap apron 34 SY @ $128.00 = +$4,352.00 (C-9 weir); 2.44 excavation 10,000→12,939 CY @ $9.75 = +$28,655.25 (C-9 storage summary, 8.02 ac‑ft); 2.47 new access ramp 228 SY @ $32.00 = +$7,296.00 (C-9/C‑6); 2.48 new 12′ gate 1 EA @ $3,850.00 = +$3,850.00 (C-9, sched. 10.06).

**Table 2** confirms 11 unchanged items (2.04 870 LF, 2.06 687 LF, 2.08 1,334 LF, 2.34, 2.39, 2.40, 2.42, 2.45 $28,000 "Actual", 2.46, 2.99). **Table 3** flags 5 items with nothing in the schedule: F‑1 Type G curb inlets — **$58,200 retained inside the subtotal**, F‑2 120 sf ACB weir surface, F‑3 topsoil/hydroseed, F‑4 12′ maintenance path, F‑5 S‑15 inflow structure — all $0 added.

**Table 4** restates Section 2 as 17 lines that add down by hand to $1,332,787.25, then rolls to $4,912,419.00 → $5,412,419.00 → **$5,413,000**.

## Verification evidence
- Every extension recomputed from raw workbook cells: `Estimate!F20:F32` = 1,276,934.00; Sections 1–8 = 4,856,565.75; baseline bond reproduces $5,357,000 before any correction.
- Cross-checks printed in the memo: 869.58→870, 686.51→687, 1,333.56→1,334; 8.02×43,560÷27 = 12,938.93→12,939 CY (prismoidal 12,926.6 CY, Δ0.1%); 0.25/0.0025 = 100 LF; 8.20/0.06 = 136.67 ft × 15 = 2,050 sf→228 SY; 300 sf→34 SY; 10 manholes enumerated by structure ID.
- OOXML child-order audit: 0 bad `pPr`, `tblPr`, `tcPr` sequences; table widths fixed to the 7.2″ text block.
- LibO render: `soffice --convert-to pdf` exit 0, **6 pages**, no table row split across pages, no overflow.
- Mandatory-string grep all present (`10/31/2026`, `October 31, 2026`, `Garrett Nokes`, `1,332,787.25`, `5,412,419.00`, `$5,413,000`, `+55,853.25`, `12,939`, `100 LF`, `228 SY`, `34 SY`, `2.36`, `8,750.00`, `Type G`, `Actual`); zero hits for `TODO/TBD/XXX/[ ]/odt`.
- Disclosed but **not carried**: depth adders $35,124.65 (bond would go to $5,448,000), 2.40/2.45 overlap $5,400, 2.42/2.43 overlap up to $4,352, derived 30″ reach, three adjacency-priced items, and three plan-internal inconsistencies — flagged, no number changed.
- Temporary render artifacts remain only in `/tmp/render`; no background processes running.