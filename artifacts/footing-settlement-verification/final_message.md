Both gaps identified by the independent adversarial verification have been fixed directly in `Thelbridge_Verification_Memo_Item051_BlockC.docx` (440,868 bytes, 11 pages) and re-verified against the source PDF, rendered page images, programmatic assertions, and `verify_deliverables`.

### Summary of Corrections Applied
1. **Exact Drawing-Sheet vs. PDF-Page Citations for `Submittal 03-SD-L3` (Table 1 Row 16, p. 2; Finding 4.7, para. 3, p. 9):**
   - Verified page-by-page against `Birchwood/PackageA/06_Submittals_RFI/Submittal_03-SD-L3_Rebar_Shop_Drawings.pdf` that Drawing Sheets `2/11–3/11` (Bar List, PDF p. 4) and `6/11–9/11` (Bottom and Top Mat Placing Plans for Zone 1 Grids B–G and Zone 2 Grids H–L across Grids 1–8, PDF pp. 8–9) define the Level-3 slab extents, whereas Drawing Sheet `4/11` (PDF p. 6) is the Bending Schedule.
   - Updated **Table 1 Row 16** to `03-SD-L3 Sheets 2/11–3/11 & 6/11–9/11 (PDF pp. 4, 8–9; Grids B–L / 1–8); Register row 174 (31-BM-B)` and **Finding 4.7, Paragraph 3** to `Submittal 03-SD-L3 (Sheets 2/11–3/11 and 6/11–9/11; PDF pp. 4, 8–9)`.

2. **Qualified Total vs. Differential Exceedance Multipliers (Section 5 Conclusion Table, Row 1, p. 10):**
   - Updated the Verification Determination text to explicitly distinguish the two tolerance exceedance ratios: *"exceeding Spec 31 20 00 Article 3.6.A tolerances by **5.1×–6.3× on total settlement (limit 1.0 in)** and by **1.7×–3.9× on differential settlement (1.7×–3.4× across adjacent bays; limit 0.5 in over 30 ft)**."*

---

### Verification Evidence
- **Deliverable Integrity (`verify_deliverables`):** `ok: true`, `checked: ["Thelbridge_Verification_Memo_Item051_BlockC.docx"]`, `errors: []`, `warnings: []`, `summary: "profile=design_package_zip; checked=1 deliverables; ALL_OK"`.
- **Programmatic Assertions:** Confirmed both updated strings present, old conflated sheet/multiplier wording eliminated, zero `\b\w*approv\w*\b` occurrences, zero unparsed markup or placeholders, strict `MM/DD/YYYY` date format, and clean workspace root.
- **Visual Layout Check:** Re-rendered to PDF via LibreOffice (`soffice`) and inspected updated Pages 2, 9, and 10 via `read_image` — intact 11-page pagination with zero overflow, crisp table wrapping, and clean bottom margins across all sections.