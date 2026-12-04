Both gaps are closed. Final state:

## Deliverables

**D1 — `/filesystem/Corwyn_PTO_Memo.docx`** (only Word file created; no .odt/.ods, no variants, no backups)
- `DER-PTO-2023-0629-01`, Rev 0, 07/14/2025 · 7 pages (portrait → landscape §4 table → portrait), 58 paragraphs, 5 tables, 22,422 chars, 3 sections; `zipfile.testzip()` = None, `word/document.xml` present, `file` = "Microsoft Word 2007+"
- Structure: letterhead → TO/FROM/DATE/RECORD AS OF/SUBJECT block → **1 Determination** ("Permission to operate for Corwyn Office Complex PV (PXA-2023-0629) can issue on 08/04/2025.") → **2 Basis** (ISA §6.2 four-condition table) → **3 What the Office checked and did not find** (10 negative findings) → **4 Matters to be settled** (5-column table: item · what it rests on · what must be done · by whom · achievable before 08/04/2025) → **5 Scope / four excluded matters + "Nothing else is under separate review."** → **6 If the record changes** → **7 Signature** → **8 Record relied on**; footer with doc no., Rev 0, date and PAGE/NUMPAGES fields.

**D2 — OpenProject WP id 47** in project 3 (`DER Program Backlog Review`): type Task (1), status **Open** (15), priority **High** (9), assignee **Lena Kovalchuk** (user 13), start **2025-07-14**, due **2025-08-04**, `ignore_non_working_days=false`, author OpenProject Admin. Description records the verbatim determination, the ISA §6.2 basis with doc numbers/dates, pre-PTO items 1–3 with owners and due dates, the "nothing else outstanding" register confirmations, the four excluded matters, and the memo path; a journal comment (activity 59) records the determination and open items. `list_work_packages(project_id=3)` → **11 WPs (37–47)**, existing 37–46 unchanged.

## Key quantitative results
- **UPS ride-through (TCS-02 §3.4):** data-sheet form `t = 376/(P/0.88+40)` ⇒ 4 h derated needs **P ≤ 31 W**; conservative `t = (376×0.88)/(P+40)` ⇒ **P ≤ 26 W**; the "5.5 h at the RTU load" on E-101 Rev C implies **20–25 W ⇒ 4.4 h derated** (0.4 h margin). Load is unstated on the record ⇒ Item 2 is a Corwyn-settled records action, not a hardware bar.
- **Register/queue population (corrected):** Existing-DER Register Extract = 21 rows, keyed by service address/customer/site name only (no feeder or application-number column, excludes queued applications) — **0 Corwyn rows**; the 07/14/2025 Active Queue Report carries **10 ALN-072 applications**, i.e. this one plus **9** others at different premises.
- **Absence re-check (all zero hits for Corwyn/0629):** SCR-HL-004 Rev 12, Abnormality Hold List, ICQ-WNL Rev 2025.28, On-Hold Queue Report (140 rows), SOC PTO-Hold Log (7 other sites), WO Payment Ledger, DER-EQP-COMPL; email store 0 messages, calendar 0 events, Nextcloud `/DER_Program` mirrors `/filesystem` (no insurance certificate), wiki mirrors the record.

## Verification evidence
- All 18 required content tokens plus the four excluded matters and "Nothing else is under separate review" present in extracted paragraph+table text (0 missing); no bracketed `[Name]`/`[____]` placeholders remain — signature block now reads Signature/Name/Alleron P.E. License No./Title/Date/Time lines, explicitly marked "for signature" because the file designates no DER Program Office P.E. of record.
- Rendered all 7 pages via `soffice` → PDF and inspected them (fixed table layout, repeating header rows, non-split rows, one-line footer).
- No helper scripts left in `/filesystem` (builder and scratch in `/tmp`); no background processes started by me.