**Deliverable**

`/filesystem/Thelbridge_Materials_Acceptance_Fill_Compaction_2026-0708.docx` — one file only, built from the house template (`Thelbridge_Materials_Acceptance_Record_TEMPLATE.docx`, unmodified), 4 pages Letter portrait, signature rule and org line intact, signature block filled *Karen Tarbray / Materials / QA Reviewer / Thelbridge Project Management Services - Owner's Representative / 07/15/2026*.

**Acceptance basis and the limits it produces**

Specification Section 31 20 00 *Earth Moving*, Rev.3 (03/06/2026), **Art. 3.4.B**, read with 1.2.A.1–A.3, 1.3.E, 1.4.C, 2.1.B/D, 3.4.C/D:

- ≥ 95 % of the **ASTM D1557 Method C** maximum dry density of the placed material → **≥ 122.0 pcf** (0.95 × 128.4 = 121.98; the Proctor report itself states 122.0 pcf)
- moisture **8.2 % – 11.2 %** (w_opt 9.2 %, −1 % / +2 %)
- both criteria at each location; no averaging (3.4.C.3), no acceptance on density alone or moisture alone (3.4.D)

Denominators: **VMT-25-0918-P04**, γd,max **128.4 pcf**, w_opt **9.2 %**. Basis fixed in the record by Art. 1.2.A.1 (D698 is "historical borrow characterization only; not the acceptance basis"), the Contractor's Record **RB-FPR-BA-2026** Cover and Notes 4–5, the Proctor's superseding language (p.3 §7), KGI-2024-0417 Rev.2 §9.5, and KGI-FO-2026-0528 §2.2.

**Results (recomputed, exact)**

| Test | Location | γd (pcf) | w (%) | % comp. (÷128.4) | Moisture dev. (pts) | Density 3.4.B | Moisture 3.4.B | Disposition |
|---|---|---|---|---|---|---|---|---|
| FD-14 | Grid B-3 | 124.8 | 6.1 | 97.2 | −3.1 | PASS | FAIL | REJECT |
| FD-15 | Grid D-5 | 123.5 | 9.8 | 96.2 | +0.6 | PASS | PASS | ACCEPT |
| FD-16 | Grid F-4 | 122.9 | 10.4 | 95.7 | +1.2 | PASS | PASS | ACCEPT |
| FD-17 | Grid G-2 | 126.1 | 5.8 | 98.2 | −3.4 | PASS | FAIL | REJECT |

**Determination: REJECTED** — Lift 6 fails Art. 3.4.B at 2 of 4 locations (moisture); rework and retest required (3.4.C.1/.2), no averaging (3.4.C.3), no density-only acceptance (3.4.D). Denominator-robust: on the report's own excluded D698 base (118.6 pcf / 12.1 %, window 11.1–14.1 %) **all four** locations fail moisture.

**Sufficiency of testing/record: NOT SUFFICIENT.** Accepted elements: laboratory independence (Art. 1.4.A); Troxler 3440 s/n 34-047162 calibrated 02/06/2026 with on-site standard counts; D6938 direct transmission; 4 tests vs 3 required (⌈11,400/5,000⌉, min 3/lift); 24-hour issue; 8 in loose ≤ 12 in; 6 smooth-drum passes. Deficiencies cited to document and page/sheet: wrong standard (D698 Method A, VMT-2024-0403-P1B, Wexford Ridge CL-ML, PI 11, 68 % −#200); moisture never evaluated, no per-location disposition (3.7.B/3.4.D); D1557 correspondence for the "Stockpile north of Block C" never established (RFI 079 reuse authorised subject to gradation retest, letter TPM-25-079); 6-in probe in a 7.2-in compacted lift (3.3.C); no Block A fill submittals; RFI 125 open. Flagged as cited-but-absent: **FDR-BA-01 … FDR-BA-05**, **TPM-26-063**, the **06/19/2026 test-strip record**, **TPM-25-079** — so no acceptance of Lifts 1–5 is recorded or claimed.

**Release conditions (Section 5)** — reissued report on 128.4/9.2 with every 3.7.B field and per-location disposition; rework/retest of Grid B-3 and Grid G-2 for both criteria; D1557 Method C and index testing on the actual stockpile source, closing RFI 125; TPM-26-063 and test-strip record filed; FDR-BA-01…05 re-evaluated; Block A placement/compaction plan submittal; then written acceptance, protection (3.8) and capillary break (2.3) before slab-on-grade.

**Verification evidence**

- `/tmp/verify.py` → `ALL CHECKS PASSED`: five headings verbatim and in order; no italic grey 9 pt placeholder text survives; all required strings (128.4, 9.2, 122.0, 8.2, 11.2, test IDs and values, article cites) present; `REJECTED` present and the word "approved"/"approval" absent; arithmetic re-derived (124.8/128.4 = 97.2, 123.5 → 96.2, 122.9 → 95.7, 126.1 → 98.2; deviations −3.1, +0.6, +1.2, −3.4; 0.95 × 128.4 = 121.98 ≈ 122.0); signature block strings present; zip integrity OK.
- LibreOffice→PDF render (`/tmp/qa`), pages inspected as PNG: **4 pages**, results table intact on page 2 with header repeated and no split rows, no orphaned heading, signature block on the final page, no clipped text.
- `/filesystem` hygiene: only the original inputs plus the single new `.docx`; template, `.xlsx` and project records untouched; all scratch files in `/tmp`; no background processes; no mail, calendar, spreadsheet or register writes made.

**Residual notes (honest)** — the 3–4 page target is met at 4 pages with this page-count achieved after tightening table margins/spacing; page breaks are sensitive to Calibri substitution (no Calibri in container, DejaVu is ~15 % wider), so a Word render may run slightly shorter. No OpenProject or Nextcloud services exist in this environment, so no work-package/journal update or upload/checksum verification is applicable; Register Item 054 closure remains the Owner-side action on this REJECTED determination.