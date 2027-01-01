The DER Program Office's formal pre-application response and complete evidentiary determination record for Northline Renewables LLC's `07/02/2025` request on Feeder `ALN-108` (`Elderpine Solar I`, `3.0 MW-AC` pure generation) have been finalized, issued, filed in the document store, and recorded/closed in OpenProject as of the `07/14/2025` record cutoff.

---

### 1. Deliverables & Live System Actions Completed

| Deliverable / System | Target Path / Record ID | Verification Summary |
|---|---|---|
| **Primary Word Deliverable (Local)** | `/filesystem/ALN-108_PreApplication_Response.docx` | `30,018 bytes` · 9 pages · `SHA-256: c89c328ec84c17758160e28256124a1c495fe4ae5ba5348a52c5eecc5d861134` · Passed `verify_deliverables` (`ok=true`, `errors=[]`, `warnings=[]`) and full 9-page visual inspection (`soffice` → `pdftoppm` → `read_image`). |
| **Document Store Filing (Nextcloud)** | `/DER_Program/Correspondence/ALN-108_PreApplication_Response.docx` | Verified live (`size=30018`, `etag=8fb3c8397e00601c975f157ca3e1fc74`); verified bit-for-bit `SHA-256` identical to local `.docx`. |
| **Primary Case Closed (OpenProject)** | Project `#3` (`DER Program Backlog Review`) — **WP `#44`** (`Respond to the Feeder ALN-108 pre-application request`) | Full determination, arithmetic reconciliation, advisory summary, Nextcloud filing path, and linked follow-up WPs recorded in journal (`activity_id=62`); status updated to **`Closed`** (`status_id=12`, `done_ratio=100`). |
| **Follow-Up Tasks Logged & Linked (OpenProject)** | **WP `#47`** (`High`, June Halloway, due `2025-08-15`) · **WP `#48`** (`Normal`, June Halloway, due `2025-08-01`) · **WP `#49`** (`Normal`, Ivo Grantham, due `2025-08-08`) | All three created in Project `#3` (`Version: League Response`) and linked to WP `#44` via `relates` (Relations `#8`, `#9`, `#10`). |
| **Written Response Issued (Mail)** | External: `der.program@alleniom.com` → `peter.ashford@northlinerenewables.com` (CC `june.halloway@alleniom.com`)<br>Internal: `der.program@alleniom.com` → `june.halloway@alleniom.com` (CC `ivo.grantham@alleniom.com`, `harriet.ngoyi@alleniom.com`, `meera.vellanki@alleniom.com`) | Confirmed via `apps__mail_list_emails` (2 emails). External email carries confidentiality-safe **Part I** formal letter only (zero third-party applicant names, zero Project IDs, zero internal deliberations); internal email transmits the formal `RA-2025-07-01 §3.7` priority refresh request and WP `#47`/`#48`/`#49` handoff. |

---

### 2. Determinations Made & Quantitative Evidentiary Basis (As of `07/14/2025`)

#### **Determination 1 — Feeder `ALN-108` Available Capacity & The Call Made**
- **The Call:** **DECLINE / WITHHOLD WRITTEN CONFIRMATION** of `3.0 MW` of available capacity on Feeder `ALN-108` (Elderpine Substation, `13.2 kV`, Pure Generation).
- **Working Interim Netted Available Capacity (`07/14/2025`):** **`0.8 MW` (`800 kW`)** — representing a **`2.2 MW` shortfall** against Northline's `3.0 MW-AC` request (`3.75×` current interim headroom).
- **Queue Reconciliation (`HCM-2024-Q2` + `2025-07-14_Active_Queue_Report.xlsx` + `PLN-ALN-108-2024-10`):**
  - Published Baseline (`HCM-2024-Q2`, `05/15/2024`, Last Study `04/2024`): **`3.00 MW`**
  - Pre-publication active entries **not re-deducted** per `HCM-2024-Q2` Applicability (Row 16) and `PLN-ALN-108-2024-10` §2–§3: `PXA-2023-0894` (`Ravenford Data Services`, `1.10 MW`, `11/20/2023`, `ISA executed`) and `PXA-2024-0091` (`Fenwyn Industries Corp`, `690 kW`, `04/03/2024`, `construction`; flagged in `WP #47` for base-case inclusion verification since queued in study month `04/2024`).
  - Less Post-Publication Entry #1: `PXA-2024-0231` (`Grantwyck Solar LLC`, `1.20 MW`, `09/18/2024`, `system impact study`) → **`1.80 MW`** (as of `10/15/2024`, `PLN-ALN-108-2024-10` §4).
  - Less Post-Publication Entry #2: `PXA-2025-0044` (`Cindermere Renewables LLC`, `1.00 MW`, `02/06/2025`, `technical screening`) → **`0.80 MW` (`800 kW`)** as of `07/14/2025`.
- **Mandatory Tariff & Evidentiary Qualifications:** Strictly **non-binding and non-reserving** (`APUC Tariff §12.3`, `§12.7`). Formal firm confirmation even of `0.8 MW` — and of published capacity on sibling Elderpine feeders `ALN-097` (`6.1 MW`) and `ALN-103` (`5.5 MW`) — is **expressly withheld** pending Distribution Planning's priority refreshed feeder-level planning study (`WP #47`) and formal application screening/study.
- **Cross-Register Negative Findings & Data-Integrity Flags:** Zero Project ID overlap or Elderpine hits across 8 companion registers (`On-Hold Queue` [140 rows], `Standards Conflict` [12], `Abnormality Hold` [16], `Withdrawal Notice Log` [12], `WO Payment Ledger` [50], `Existing DER Register` [21], `Completed Sites Awaiting Equipment` [7], `SOC PTO Hold Log` [7]). Two audit flags logged:
  1. `PXA-2024-0231` (`Grantwyck Solar LLC`, `1.2 MW`, `ALN-108`) carries status `system impact study` in `2025-07-14_Active_Queue_Report.xlsx` (Row 175) yet is absent from all 44 rows of `Studies/SIS_Backlog_Status_2025-07.xlsx` (`DPG-SIS-BL-2025-07`) → logged as **`WP #49`** (`Ivo Grantham`, due `2025-08-08`) ahead of `ERD-IR-2025-07-014 §1`, while conservatively retaining the full `1.2 MW` deduction.
  2. `2025-07-14_On_Hold_Queue_Report.xlsx` omits a `Feeder` column → direct ICQ feeder query for `ALN-108`/`ALN-097`/`ALN-103` assigned inside **`WP #47`** per `SRP-3 Rev 3 §5(c)`.

#### **Determination 2 — Viable Project Pathways & Technical/Tariff Conditions**
- **Pathway A (`3.0 MW-AC` on `ALN-108`, Category 3):** Permitted under `Tariff §12.3`/`§12.7`, but `2.2 MW` shortfall triggers full SIS (and probable Facilities Study) under `DIS-01 Rev 4 §3 Table 3-1` & `§4` with high probability of applicant-funded distribution upgrades and substantial schedule risk to `Q4 2026`.
- **Pathway B (`≤ 0.8 MW-AC` on `ALN-108`, Category 2):** Fits current interim headroom subject to queue order, formal screening, and `SRP-3 Rev 3` (`10:00–16:00` daytime AMI minimum-load Screen D & Screen E). Export-limited capacity below nameplate requires **both** a valid site-specific UL 1741-SB / UL 3141 PCS certification **and** an approved Control Narrative, enforced by ANSI 32 directional-power trip on any utility POI recloser (`DIS-01 §3.1 & §3.6`, `DPS-07 §4.2`, `CEL-2025-Q2`).
- **Pathway C (Sibling Elderpine `13.2 kV` Pure-Generation Feeders):** `ALN-097` (`6.1 MW` published, `0` active queue) and `ALN-103` (`5.5 MW` published, `0` active queue) identified as potential alternatives, with formal capacity confirmation **withheld** pending Distribution Planning re-study, parcel/line-extension review, and Elderpine Substation transformer reverse-power verification (`SRP-3 §3 Screen E`).
- **Mandatory Conditions Advised:** Utility-owned RTU (`YOT-8963`/`YOT-8856`/`YOT-7963`, `TCS-02 §3.2`) + DNP3 over utility-approved transport + no PTO without live telemetry confirmed by SOC Shift Supervisor (`TCS-02 §5`; PPC cannot substitute); POI recloser required at `3.0 MW` (`DIS-01 Table 5-1`, `DPS-07 §4.2`) and immediate Form ER-11 referral at `0.8 MW` (`ERP-9 §3`, `Bulletin EB-2025-03`; screening holds prohibited); `CEL-2025-Q2` listing required (next edition `CEL-2025-Q3` planned `07/31/2025`); ~8-month RTU/recloser supplier lead times (`SCADA-EQP-2025-06`) & `OG-17` criticality-based allocation (`Tariff §12.7` scope note); and post-execution ISA immutability (`Tariff §12.6`, `DIS-01 §7`, `POL-QM-05 §2.5`).

#### **Determination 3 — Pre-Application Dialogue Meeting**
- **The Call:** **ACCEPT & SCHEDULE** joint dialogue meeting with Distribution Planning (`June Halloway`) and DER Program Office (`HCM-2024-Q2` Row 16; `PLN-ALN-108-2024-10 §5 Rec #4`); logged as **`WP #48`** (due `2025-08-01`).

#### **Determination 4 — Hosting Capacity Map Maintenance & Priority Refresh**
- **The Call:** **INITIATE PRIORITY REFRESH** (`WP #47`, High priority, June Halloway, due `2025-08-15`) under `RA-2025-07-01 §3.7` and `HCM-2024-Q2` Rows 10–11:
  - Immediately supersede `PLN-ALN-108-2024-10` (Rev 1, `1.8 MW`, `10/15/2024`) with Rev 2 reflecting `0.8 MW` as of `07/14/2025`.
  - Execute a priority refreshed feeder-level planning study for `ALN-108` and Elderpine Substation (`ALN-097`, `ALN-103`, `ALN-108`).
  - Republish the overdue Hosting Capacity Map (`HCM-2025-Q3` — 14 months stale / 4 quarterly cycles overdue since `05/15/2024`), prioritizing all five affected HCM feeders (`ALN-042` [81.5%, Pure Gen], `ALN-014` [117.2%, `−0.79 MW` net], `ALN-205` [109.5%, `−0.35 MW` net], `ALN-108` [73.3% active / 173.3% w/ pre-app, Pure Gen], `ALN-198` [67.5%, Mixed]), and supply the refresh schedule for the `08/22/2025` APUC Information Request §2 response (`ERD-IR-2025-07-014`) and `09/10/2025` APUC briefing.