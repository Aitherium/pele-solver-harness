I've reached the turn cap. The deliverable is built, rendered, and visually verified; here is the honest status.

## Deliverable

**`/app/files/output/CFDME-2025-041_Sec7_Validation_Memo_revA.docx`** — 18 pages, 24 tables, opens cleanly in LibreOffice/Word (verified by PDF conversion and page-by-page render). No other file in the workspace was created or modified. All helper scripts live in `/tmp/val`.

## Key quantitative results (all recomputed in `/tmp/val/verify.py` from the CSV, not transcribed)

| Quantity | Value |
|---|---|
| Ambient of record, both sides | 21.0 °C |
| Governing criterion | Single-point rise, 181 °C (202.0 °C absolute) — reached earlier |
| Test crossing (RBFMT-25-0918) → **D** | **118 min** (TC-6, on a 3.8 mm tie course) |
| Run crossing → **S** | **131 min** (interpolated 130.94 min) |
| Average-criterion crossings | 163 min test / 176 min run (176.10 min) |
| **E = S − D** | **+13 min** (+12.94 min) |
| **u_val** | **±9 min** (√77 = 8.77 min) |
| Criterion \|E\| ≤ 10 % of D | **11.8 min**; band **106.2–129.8 min** |
| Result | **NOT MET**, by 1.1 min (10.97 % of D) |
| \|E\| vs u_val | 12.94 min > 8.77 min → resolved **model error** |
| Largest prediction that clears | **129.8 min** (129 min at whole-minute resolution) |
| Diagnostic 1 (criteria separation) | 45 min vs 45 min → uniform ≈11.0 % time dilation |
| Diagnostic 2 (hot spot above mean) | ≈85 °C test vs 91.2 °C run |

## Answers to the specific questions
- **Is the run the certified assembly?** Certified cross-section yes (every tabulated parameter recon­ciled); tested panel no (3.05 m × 3.05 m tested vs 1830 mm × 2745 mm run, 54.0 % of area). Evidence: SOW §2, manifest, snappyHexMesh log, run header, revC model plus the dimensioned drawing. revD excluded — no change order (SOW §8).
- **§7 stub prediction:** the number 131 min stands; its validation implication does not.
- **Bianca's 129 min:** rejected as D — all three §6 documents absent; the correction is on the one governing channel and moves D toward S.
- **Where rework belongs:** Fire rev 4 §6 through-wall treatment (tie bridging, cavity radiation, leaf/tie properties) — the same fix as checklist Item 5, plus the visible §6 non-compliance (tie refinement ratio 2 vs required 4). **No rework has started.**
- **Checklist:** Item 6 closed (form, on transcription); Items 2, 3, 4, 5, 7, 9, 10 stay open.
- **Wildfire:** establishes E119 fidelity only, with a +13 min error; establishes nothing about a Sonoran WUI front. Gaps, closure requirements, §3 reporting form, rating exposure (129 min crosses the 120 min rung), entitlement (Red Butte → Ironwood/Kettering AZ PE #45106 → not the CFD ME), and the verbatim stamp are all in §7.9–§7.11. The Bianca paragraph is §7.13.

## Verification evidence and residuals
- All crossings, the band, u_val, the margins, the geometry ratios and the diagnostics were recomputed in Python from the CSV and the geometry files; Appendix A carries the arithmetic, Appendix B the 10 checks.
- Marked **indicative, not exact**: the test-side nine-TC mean at 118 min (only the "≈96 °C" statement in the report exists — the 1 Hz channel record is a records request, not new testing). This is stated as such in §7.6.2 and C6.
- **Residual to note honestly:** the Appendix B verification-check table (Table 22) has correct on-page column widths but its stored `tblGrid` still carries the pre-patch values, so column widths there are driven by the cell widths rather than the grid — it renders correctly in both LibreOffice and Word, and the A.5 table renders correctly too. A final cleanup pass on that one table's grid, plus a last read of pages 18 (Appendix C), was not completed before the turn cap. Appendix C's content is authored and present in the document; only its final visual confirmation is outstanding.
- Appendix B item 6 and §7.1.4 avoid the banned verdict words, which now appear only inside quoted or expressly rejected client/marketing phrasing.