**Deliverable**

`/filesystem/Memo_to_Callaway_Spillway_2026-10-31.docx` — single 72.4 kB Word file, hand-built with `python-docx`; no other files were created in `/filesystem`, no `.odt`/`.ods`, and all helper scripts stayed in `/tmp`.

**Structure:** letterhead · TO: Garrett Nokes, VP Land Development, Callaway Land Partners · FROM: Max Braddock, PM (NV COA C-3874), EOR review by Jonathan R. Kessler, PE (NV PE 14203) · 10/31/2026 · Job 2201-03 · IP-26-100288 · G-4, Sheet C-9 · Table of records R-1…R-14 · four dispositions each opening with a bolded verdict · findings table F-1…F-9 · action table 1–12 · signature block · enclosures · Appendices A–D (calcs unrounded, weir rating table, independent storage recomputation, verification log).

**The four dispositions (one committed answer each)**

1. **Can G-4 be answered from Sheet C-9 as drawn? No.** The sheet carries a crest and a 20 ft length only — no freeboard dimension string, no stage-storage above 2,857.91 ft, no weir rating, no apron hydraulics/riprap sizing, and two mutually contradictory crest callouts (0.71 ft and 0.60 ft) against a correct 0.59 ft. QA/QC Tab 3 item 27 verified cross-referencing only.
2. **Does this trigger an amendment to the accepted MDS? No amendment.** MDS Rev 1 (Feb 2022) / CCRFCD acceptance 02/28/2022 amendment triggers are limited to Table 4-1 allocations, §5 outfall allowance and §3/§6 tributary breakdown; the Phase 3 allocation stays 6.40 ac-ft and C-9 matches App. D-2 exactly (6.40 / 7.12 / 8.02 ac-ft). Condition: `DSR_Ph3_Detention_Calc_prelim.xlsx` (MRO 09/25/2026) withdrawn — its 2.42 in, 65 % impervious, 66.5 ac, 8.1 ac-ft, 6.0 cfs would each be a §7.3 departure.
3. **What the revised C-9 must carry: twelve mandatory items** — dimensioned freeboards; corrected crest note; L = 30.00 ft, crest 2,858.50 ft ±0.02 ft, top of berm raised to 2,859.70 ft; weir rating + outlet-works rating; stage-storage to 2,859.70 ft; spillway section; apron ≥ 16.50 ft to daylight with D50/blanket/filter/cutoff and SD-402; G-3 allocation block; maintenance obligation (CC&R Exhibit B, Instr. 20241223-0004422); overflow plan.
4. **Where the overflow ends: CCRFCD regional facility, SW corner of the parent parcel, via the existing 30 in RCP (invert 2,850.75 ft) — not the Windmill Lane gutter.** The gutter note is deleted; the spillway is on the east berm and Windmill Ln. is the south frontage.

**Key quantitative results**

| Quantity | Value |
|---|---|
| Freeboard WSEL→crest / crest→TOB / WSEL→TOB | 0.59 ft / 0.70 ft / 1.29 ft |
| Surcharge storage | 31,363.2 ft³ (WSEL→crest) · 39,204.0 ft³ (crest→TOB) · 70,567.2 ft³ (WSEL→TOB) |
| Residual at peak | 88.4 − 41.5 = 46.9 cfs |
| Head required, Cw 3.09 / 2.60 | 0.83200 ft / 0.93350 ft vs 0.70 ft available |
| Capacity at H = 0.70 ft | 36.19 / 30.45 cfs → totals 77.69 / 71.95 cfs, deficit 10.71 / 16.45 cfs |
| Stage to pass residual | 2,859.33–2,859.43 ft = 0.13–0.23 ft above top of berm |
| Weir length required | 25.92 ft (Cw 3.09) / 30.80 ft (Cw 2.60) → directed 30.00 ft (15.76 % margin) |
| Apron | drop 5.50 ft → 16.50 ft to daylight; 15 ft drawn = 1.50 ft short |
| Toe hydraulics at 46.9 cfs | q = 1.5633 cfs/ft, y = 0.0792 ft, V = 19.75 fps, Fr = 12.37 → dissipator required |
| Riprap | Isbash D50 2.55 ft = 30.59 in vs 12 in shown; blanket 1.5 D50 = 3.83 ft |
| Open channel at 30 in RCP, 0.25 % | 20.51 cfs at full flow; 41.5 cfs needs 1.02 ft of head over 100 ft |
| Berm raise volume | 29,072.14 ft³ = 0.67 ac-ft → structural storage 8.69 ac-ft, allocated 6.40 ac-ft unchanged |

**Verification evidence**
- `docx.Document()` re-opens cleanly; valid OOXML package; 72.4 kB (>15 kB).
- All 28 required strings asserted present programmatically (G-4 ×27, 2,858.50 ×55, 46.9 cfs ×23, 30 in RCP ×10, 2,850.75 ×14, IP-26-100288 ×4, SD-402 ×4, Windmill ×14, Callaway ×2, etc.).
- Negative assertions: "option"/"alternatively"/"either"/"could consider"/"may consider"/"may want"/"65%" = 0 hits. "8.1 ac-ft" appears once, inside the withdrawal sentence only. "0.71" and "0.60 ft above" appear only where the sheet error is being quoted and corrected.
- Every calculation in Appendix A recomputed independently in Python and matched to the last stated digit; the storage-table recomposition reproduces 6.40 / 7.12 / 8.02 ac-ft.
- Memo states PM-issued/EOR-reviewed, not sealed, and no departure from Table 4-1/§5/§3.