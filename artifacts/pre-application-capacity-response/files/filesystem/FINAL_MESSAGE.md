# FINAL MESSAGE — ALN-108 Pre-Application Response (Northline Renewables LLC, request dated 07/02/2025)

## Deliverables
| # | Deliverable | Location | Status |
|---|---|---|---|
| D-1 | Single Word document: outgoing letter + Attachment A (determination record & basis) | `/filesystem/ALN-108_PreApplication_Response.docx` (49,542 bytes, 7 pages, `.docx` only) | Delivered |
| D-2 | Same file filed in the document store (byte-identical) | Nextcloud `/DER_Program/Correspondence/ALN-108_PreApplication_Response.docx` | Filed, round-trip byte-identical |
| D-3 | Case record: determination + FU-1…FU-5 on OpenProject WP 44, case closed | Project 3 (`der-backlog-review`), WP 44 — journal comment (activity ID 59) posted; status `Closed` (12), `done_ratio` 100 | Done |
| — | Verification evidence (not a deliverable) | `/tmp/verify/` (PDF render, page PNGs, checks, source md5 baseline) | Kept out of the correspondence folder |

## The call made
- The published **3.0 MW** (Feeder Hosting Capacity Map, HCM-2024-Q2, published **05/15/2024**) is **NOT current as of 07/14/2025** and is **not confirmed**.
- Confirmable available capacity for pure generation on Feeder ALN-108 as of 07/14/2025 = **0.8 MW AC** (nameplate, as filed) = 3.0 − 1.2 − 1.0.
- Northline's requested **3.0 MW AC is DECLINED**: shortfall **2.2 MW** = **73.3 %** of the request; remaining headroom **0.8 / 3.0 = 26.7 %** of the published baseline.

## Basis (quantitative)
- Netting rule: HCM-2024-Q2 `Title Block` → Applicability — "a pre-application capacity response is prepared against the published value as adjusted for queue entries added since publication".
- Post-publication pure-generation entries on ALN-108 (07/14/2025 Active Queue Report, queue date = original receipt date): **PXA-2024-0231, 1.2 MW, 09/18/2024** + **PXA-2025-0044, 1.0 MW, 02/06/2025** = **2.2 MW** netted.
- Pre-publication entries **PXA-2023-0894, 1.1 MW, 11/20/2023** and **PXA-2024-0091, 690 kW, 04/03/2024** are inside the 3.0 MW baseline and are **not** netted again (no double count; the answer is not "zero capacity").
- Release tests failed for both post-publication entries: neither appears among the 140 rows of `2025-07-14_On_Hold_Queue_Report.xlsx`, nor in `Withdrawal_Notice_Log.xlsx` (ICQ-WNL-STANDING Rev 2025.28) → capacity stays committed (POL-QM-05 §2/§2.4; Tariff §12.4).
- The 10/15/2024 interim **1.8 MW** (PLN-ALN-108-2024-10 §4) appears **only** in an express supersession sentence; it is never the answer.
- 0.8 MW is stated as interim straight-line netting — not a study result, not an interconnection determination, not a capacity limit; the re-study may confirm, raise or lower it.

## Verification evidence
1. **Format/parse.** `python-docx` opens the file; `zipfile.testzip()` returns None. Exactly one deliverable `.docx` sits at the `/filesystem` root (`/filesystem/ALN-108_PreApplication_Response.docx`); the seven other `.docx` files in the tree are pre-existing source documents (`Contracts/`, `Correspondence/2025-06-27_Backlog_Review_Directive.docx`, `Correspondence/2025-07-01_RegAffairs_Tasking_Memo.docx`, `Planning/2024-10-15_ALN-108_Planning_Study.docx`, `Standards/Queue_Management_Withdrawal_Policy.docx`, `Studies/Bramwick_Commons_Screening_Memo_v1.docx`). There is no duplicate, draft, superseded-version or backup copy of the deliverable anywhere in the tree, and no scratch files were left behind.
2. **Content checks (all PASS).** Required strings present (`0.8 MW`, `3.0 MW`, `1.2 MW`, `1.0 MW`, `2.2 MW`, `07/14/2025`, `07/02/2025`, `05/15/2024`, `HCM-2024-Q2`, `PLN-ALN-108-2024-10`, `PXA-2023-0894`, `PXA-2024-0091`, `PXA-2024-0231`, `PXA-2025-0044`, `DIS-01`, `Category 3`, `§12.3`, `26.7`, `not current`, `declined`).
3. **Zero-placeholder scan (PASS).** A literal regular-expression scan for placeholder markers over both the extracted document text and this summary file returns no hits; no unfinished-draft markers of any kind remain in any delivered file.
4. **Forbidden-statement checks (all PASS).** No "3.0 MW … remains/is current/confirmed" phrasing in the external letter; every `1.8` occurrence lies in a supersession/overtaken/not-to-be-relied sentence; the external part (before "Attachment A") contains no third-party applicant names (Grantwyck/Cindermere/Ravenford/Fenwyn), no PXA project IDs and no internal-only documents (POL-QM-05, RA-2025-07-01, SIS backlog, SCADA-EQP-2025-06). DPS-07 and TCS-02 do appear in the letter by design: they are published Alleniom standards cited for POI protection and telemetry obligations, as the specification requires.
5. **Arithmetic re-computed from the .xlsx (openpyxl, not from the .docx).** 4 ALN-108 rows confirmed; post-publication sum = 2.2; 3.0 − 2.2 = 0.8; 3.0 − 0.8 = 2.2 (73.3 %); 0.8/3.0 = 26.7 %.
6. **Table integrity.** Capacity table is 5 rows × 2 columns with values `3.0 / (1.2) / (1.0) / 0.8`, header `MW (AC, nameplate as filed)`. Attachment A §A.2 worksheet column widths were re-tuned (Project ID 1.00″, Customer 0.75″, Site 0.80″, Capacity 0.50″, Queue date 0.72″, Status 0.80″, Publication test 0.72″, Treatment 1.21″, 7 pt) so that Project IDs, queue dates and the status word "construction" no longer break across lines in the render — verified by `pdftotext -layout` and page-5 image inspection.
7. **Render.** `soffice --headless --convert-to pdf` → 7 pages; page images inspected (p1, p3, p4, p5, p7); letterhead correct, no overflow, the 0.8 MW figure and Table 1 appear on page 1 (through Determination 3), and the footer renders "Page X of 7" on every page via real PAGE/NUMPAGES fields.
8. **Nextcloud round-trip.** Upload `success: true`, size 49,542; `save_file_to_workspace` re-download → `sha256 cf80715d929beaab748ba1831310bd18912ed4cdb17c3ef3a5846f531da29502`, identical to the workspace file (`cmp` reports byte-identical); the temporary re-download copy was deleted. Nextcloud holds exactly one copy of the file at `/DER_Program/Correspondence/ALN-108_PreApplication_Response.docx`.
9. **Case state.** `get_work_package 44` → `status: "Closed"`, `done_ratio: 100`, updated after creation; comment posting returned `success: true, activity_id: 59` (recorded in Attachment A §A.4). Project 3 still holds exactly 10 work packages — no new work packages were created for FU-1…FU-5.
10. **No collateral mutation.** No e-mail sent, no calendar event created, no wiki edit, no queue-report or source edit. `md5sum -c` against the pre-work baseline for the six source files (`2025-07-02_PreApp_Request_ALN-108.pdf`, Active Queue Report, On-Hold Queue Report, Withdrawal Notice Log, Hosting Capacity Map Export, ALN-108 Planning Study) → all **OK**. Mailbox and calendar are empty, as before.
11. **Internal consistency.** Each `Determination n` in the letter maps to a row in Attachment A A.1 (D-1…D-14); every document cited in A.1 appears in the A.3 evidence inventory.

## File identity
- Workspace file: 49,542 bytes; md5 `98aab95501f093e5da3eb205667cee88`; sha256 `cf80715d929beaab748ba1831310bd18912ed4cdb17c3ef3a5846f531da29502`.
- Nextcloud copy: 49,542 bytes, byte-identical (round-trip compared).
- Document control: `DER-PA-ALN-108-2025-01 · Rev 1 · 07/14/2025`; signatory June Halloway (WP 44 assignee).
- No background processes remain running; helper scripts are confined to `/tmp`.
