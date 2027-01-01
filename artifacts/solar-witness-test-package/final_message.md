The unsourced Lockmere contact email (`p.ashworth@lockmerecsd.org`) has been removed across all deliverables and OpenProject records, replaced with the verified primary-source contact record from `Checklist_Lockmere_Middle.pdf`, visually re-verified, re-uploaded verbatim to Nextcloud, reconciled on Closed Case `#45`, and confirmed clean via `verify_deliverables`.

---

### 1. Remediation & Programmatic Primary-Source Verification
- **Lockmere Middle School District Contact Corrected Everywhere:**
  - Replaced all three occurrences of `p.ashworth@lockmerecsd.org` in `Municipal_Witness_Test_Package.docx` (Section 2.3 Item 4 on Page 5; Section 3.3 Table 10 Row 1 on Page 7; Section 3.4 Sub-Package A Table 12 Row 1 on Page 8) and the occurrence in **OpenProject WP `#49`** Section 1 with the verified primary-source record from `COMM-LKM-MS-2025-06` (`Checklist_Lockmere_Middle.pdf` Cover Sheet & Section 8 / Wiki Page `#12`):
    `P. Ashworth, Facilities Director · (612) 555-0708 · lockmerecsd.org` — explicitly noting that no direct email is printed on the checklist and must be retrieved from the `PXA-2024-0793` interconnection file for formal `ENG-PRC-014 §4.2–§4.3` written scheduling correspondence (consistent with `cravenwoodcsd.org`).
- **Full Programmatic Corpus Audit:** Audited every remaining email address, website domain, phone number, PXA ID, feeder ID, badge number, RTU/ticket/permit/meter identifier, and checklist document number in the round-trip Nextcloud `.docx` directly against all primary source files in `/filesystem`:
  - **5 verified emails only:** `der.program@alleniom.com`, `evan.solberg@alleniom.com`, `lena.kovalchuk@alleniom.com`, `marcus.deele@alleniom.com`, `publicworks@mardenfalls.gov` (zero occurrences of `p.ashworth@lockmerecsd.org` or `555-0108`).
  - **4 verified domains:** `alleniom.com`, `cravenwoodcsd.org`, `lockmerecsd.org`, `mardenfalls.gov`.
  - **11 verified phone numbers:** `(612) 555-0100`, `0101`, `0102`, `0103`, `0104`, `0112`, `0113`, `0621`, `0708`, `0812`, `1038`.
- **Visual Pagination Check:** Re-rendered to PDF/PNG via LibreOffice and visually inspected Pages 5, 7, and 8 — document remains **15 pages** with clean formatting and zero spillover.

---

### 2. Synchronized Deliverables & Verification Evidence
- **Nextcloud Document Store (Authoritative Target):**
  `/DER_Program/Commissioning/Municipal/Municipal_Witness_Test_Package.docx`
  - Verified live via `apps__nextcloud_mcp_get_file_info`: **74,298 bytes**, MIME `application/vnd.openxmlformats-officedocument.wordprocessingml.document`, `etag: ef153f8b0aca67ee2c3bfcae5f9d01b5`.
  - Round-trip binary download confirmed byte-for-byte identical SHA-256 (`ea325b1da9576d46e365c4307f9c48c929758a6402760f9eec753e6dcb914b5e`) with `/filesystem/Commissioning/Municipal/Municipal_Witness_Test_Package.docx`.
- **Local Workspace Mirror (Single Newly Created `.docx`):**
  `/filesystem/Commissioning/Municipal/Municipal_Witness_Test_Package.docx`
  - **74,298 bytes**, SHA-256 `ea325b1da9576d46e365c4307f9c48c929758a6402760f9eec753e6dcb914b5e`.
  - `verify_deliverables(expected_paths=["Commissioning/Municipal/Municipal_Witness_Test_Package.docx"])`: **`ok=true`**, `missing_expected=[]`, `errors=[]`, `warnings=[]`, `summary="profile=mcp_world_env; checked=2 deliverables; ALL_OK"`.
- **OpenProject Case Tracking (`project_id=3`, `DER Program Backlog Review`):**
  - Updated **WP `#49`** (*Schedule on-site witness test — Lockmere Middle School Array*) with the verified primary-source contact record (`(612) 555-0708 · lockmerecsd.org`, email to be pulled from `PXA-2024-0793` file).
  - Posted superseding checksum update comment on **Case `#45`** (`activity_id=65`) recording **74,298 bytes** and SHA-256 `ea325b1da9576d46e365c4307f9c48c929758a6402760f9eec753e6dcb914b5e`.
  - Verified **Case `#45`** remains **`Closed`** (`done_ratio=100`), linked 1-for-1 to scheduling items **WP `#47`** (Darnwick Elementary), **WP `#48`** (Holcott Public Library), and **WP `#49`** (Lockmere Middle School — Relations `#8`, `#9`, `#10`).

---

### 3. Unchanged Substantive Determinations (Record Date: `07/14/2025`)
- **Batch Scope:** **5 arrays in scope** (`Cravenwood High`, `Darnwick Elementary`, `Holcott Public Library`, `Lockmere Middle`, `Marden Falls WRF`); **1 array out of scope** (`Tresbay Community Center`, `PXA-2025-0061`, withdrawn `07/09/2025` per Case `#45`; negative-record check flagged per `POL-QM-05 §2.2–§2.3`).
- **`CEL-2025-Q2` Carriage Calls (Actually Installed Equipment):**
  - **CARRIED (2 — Waiver Eligible; Referred to Standards Engineering for Written Disposition, NOT granted herein):** `Cravenwood High` (`Solmery Power SM-215K-3P`, Row 6) and `Marden Falls WRF` (`Solmery Power SM-245K-3P`, Row 7).
  - **NOT CARRIED (3 — Mandatory Pre-PTO On-Site Witness Test Required & Logged in OpenProject):** `Darnwick Elementary` (`Arvexa PV-750`, never listed — **WP `#47`**), `Holcott Public Library` (`Selvix SV-720`, delisted from `CEL-2024-Q4` Row 29 — **WP `#48`**), and `Lockmere Middle` (`PXA-2024-0793`, actually installed `Selvix SV-720` per Wiki Comment `#15`, delisted from `CEL-2024-Q4` Row 29 — **WP `#49`**, Priority 1).
- **SOC Release Assessment (`07/14/2025`):** **0 arrays** literally releasable on `07/14/2025` (no executed Standards Engineering waiver or witness-test disposition on file per `ENG-PRC-014 §4.3`); **Marden Falls WRF (980 kW)** is the **sole immediate post-waiver SOC release candidate** once Standards Engineering signs its written waiver disposition (recommended prior to the `07/31/2025` `CEL-2025-Q3` cutoff).