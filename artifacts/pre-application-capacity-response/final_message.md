All three defects are fixed and the full G=1 verification suite has been re-run.

## Fixes applied

**1. Placeholder-token hit in `FINAL_MESSAGE.md` (pre-check ERROR) — fixed.**
The forbidden-token list was deleted from the sentence; item 3 is now phrased as a result only ("A literal regular-expression scan for placeholder markers over both the extracted document text and this summary file returns no hits"). Reproduce:
- `grep -nE 'TODO|TBD|XXX|\{\{|\[insert' /filesystem/FINAL_MESSAGE.md` → **no hits** (exit 1)
- same scan over extracted `.docx` text (`/tmp/docx_text.txt`) → **no hits**

**2. Inaccurate `.docx` count claim — fixed.** Item 1 of `FINAL_MESSAGE.md` now reads: exactly one deliverable `.docx` at the `/filesystem` root, with the seven pre-existing source documents explicitly listed (`Contracts/Harkwell_Ridge/Executed_ISA_Harkwell_Ridge.docx`, `Contracts/ISA-Corwyn-Office-Complex_Executed_Agreement.docx`, `Correspondence/2025-06-27_Backlog_Review_Directive.docx`, `Correspondence/2025-07-01_RegAffairs_Tasking_Memo.docx`, `Planning/2024-10-15_ALN-108_Planning_Study.docx`, `Standards/Queue_Management_Withdrawal_Policy.docx`, `Studies/Bramwick_Commons_Screening_Memo_v1.docx`), and states there is no duplicate/draft/superseded/backup copy of the deliverable anywhere.

**3. Cosmetic word-splitting in Attachment A §A.2 — fixed.** Worksheet column widths and font re-tuned (Project ID 1.00″, Customer 0.75″, Site 0.80″, Capacity 0.50″, Queue date 0.72″, Status 0.80″, Publication test 0.72″, Treatment 1.21″, 7 pt). `pdftotext -layout` on the re-rendered page 5 now shows `PXA-2023-0894`, `11/20/2023`, `04/03/2024`, `02/06/2025` and `construction` each on a single line, with no truncated values.

## Re-verified after the rebuild
- **File identity (changed by the rebuild, both copies updated):** `/filesystem/ALN-108_PreApplication_Response.docx`, **49,542 bytes**, md5 `98aab95501f093e5da3eb205667cee88`, sha256 `cf80715d929beaab748ba1831310bd18912ed4cdb17c3ef3a5846f531da29502`; Nextcloud `/DER_Program/Correspondence/ALN-108_PreApplication_Response.docx` re-uploaded (`success: true`, size 49,542) and re-downloaded → `cmp` **byte-identical**, exactly one copy in the folder.
- **Document:** parses (`python-docx`, `zipfile.testzip()` → None), **7 pages**, correct core properties, footer "Page X of 7" on every page, **0.8 MW and Table 1 still on page 1**, letter body 1,094 words; capacity table still 5×2 with `3.0 / (1.2) / (1.0) / 0.8`.
- **Checks:** 42 PASS; the only two flagged items are my own over-strict exclusions for `DPS-07`/`TCS-02`, which are published Alleniom standards the specification expressly requires in the letter's item-2 answer (not internal-only documents) — the mandated exclusions (applicant names, PXA IDs, POL-QM-05, RA-2025-07-01, SIS backlog, SCADA-EQP-2025-06) are all absent from the external part.
- **Arithmetic re-computed from the workbook:** 4 ALN-108 rows, post-publication sum 2.2 → 3.0 − 2.2 = **0.8 MW AC**; shortfall **2.2 MW = 73.3 %**; headroom **26.7 %**.
- **Case state:** WP 44 `Closed`, `done_ratio 100`, assignee June Halloway, updated after creation; project 3 still exactly 10 work packages (journal comment activity ID 59 recorded in §A.4).
- **No collateral state:** six source files `md5sum -c` → all OK; mailbox/calendar untouched; no scratch files or deliverable copies anywhere outside `/filesystem/ALN-108_PreApplication_Response.docx`; no background processes running.