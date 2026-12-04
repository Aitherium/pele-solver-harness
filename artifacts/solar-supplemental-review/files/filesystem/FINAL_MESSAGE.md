# FINAL MESSAGE — Supplemental Review Memo of Record, Bramwick Commons Solar (Feeder ALN-214)

**Task:** issue the supplemental review memo the procedure calls for, with the disposition the record produces, as a single Word document named `Bramwick_Commons_Screen_Memo.docx`.

## 1. Deliverable

| Item | Value |
|---|---|
| Path | `/filesystem/Studies/Bramwick_Commons_Screen_Memo.docx` |
| Doc no. / Rev / Date / Owner | `IS-BRAM-2025-07-14` · Rev **v2** · 07/14/2025 · Interconnection Studies |
| Size / SHA-256 | 53,825 bytes · SHA-256 `c1ece2f36b365f8da264c1768bd48cfea0d899e2ebb5cdfd8dd28ae046e1162b` |
| Format | Word OOXML `.docx` only (no `.odt`/`.ods`, no PDF deliverable, no second cover docx) |
| Structure | 99 paragraphs, 15 bordered tables; letter, 1" margins, Calibri, real `PAGE`/`NUMPAGES` footer field (`word/footer1.xml` → "Page X of 9"); core properties author/lastModifiedBy = `Alleniom Utilities — Interconnection Studies`; title = `IS-BRAM-2025-07-14 Supplemental Review — Screen Determinations and Disposition` |
| Sections | Letterhead · doc-control table · title/subtitle · address block · §1 project & application basis · §2 purpose & supersession · §3 governing procedure & evidence (source table + "considered and not used" + documented substitution) · §4 screens A–E (+ summary table) · §5 Screen D minimum-load determination · §6 record limitations & SRP-3 §2 check · §7 disposition (SRP-3 §6(d)) · §8 signature & date · §9 superseded-document identification · Appendix A (Screen D computation record) · Appendix B (evidence inventory & negative searches) · Appendix C (SRP-3 §6(a)–(f) self-audit) |

## 2. Key quantitative results (independently re-derived from source cells)

- AMI `AMI Interval Load`, rows 5–35044: **35,040** records / 35,040 unique timestamps, 15-min, 07/01/2024 00:00 → 06/30/2025 23:45, 365 days × 96, no gaps/duplicates/nulls/negatives.
- Daytime window (interval start 10:00–16:00): **8,760** intervals; **exclusions: 0** (no ALN-214 outage/transfer/switching record exists).
- **Screen D minimum = 2,400 kW at 02/12/2025 11:30 (= 2.4 MW)**; 0 daytime intervals < 1,800 kW; sensitivity with the single trough disregarded = 2,418 kW at 01/25/2025 10:00 (result unchanged).
- Prohibited basis (rejection sentence only): absolute overnight minimum **1,100 kW at 03/23/2025 03:45**.
- Daytime max / median / p1 = 8,526 / 5,214 / 2,875 kW; 8 lowest daytime intervals 2,400 · 2,418 · 2,433 · 2,514 · 2,521 · 2,539 · 2,542 · 2,544 kW.
- Monthly daytime minima: 4,996 · 4,605 · 4,244 · 3,725 · 3,005 · 2,597 · 2,418 · **2,400** · 2,783 · 3,396 · 3,996 · 4,444 kW.
- Screen D comparison: **1,800 kW ≤ 2,400 kW → PASS**; headroom **600 kW (25.0 % of the minimum; 33 % of the request)**; utilisation **75.0 %**.
- Screen A: HCM-2024-Q2 Rev 1 `Feeder Capacity` **row 29** = ALN-214 / Larkspur Ridge / 12.47 kV / **4.9 MW** / Pure Generation / last study **12/2023**; queue adjustment 0 MW (380 active applications, **0** on ALN-214) → 4.9 MW; aggregate 1.8 MW = **36.7 %**, residual **3.1 MW**.
- Screen B: 12/2023 is **19 months** before 07/14/2025 → inside the SRP-3 §3 24-month window; screening voltage-rise fallback not triggered.
- Screen C/E: 1.8 MW = 37 % of the 4.9 MW screened/export increment; Category 3 equipment (POI recloser + ANSI 32) carried as ISA-scoping conditions.
- Negative searches: 0 ALN-214 rows in the 380-row active queue; 0 Bramwick rows in any register (queue, on-hold 140, existing-DER 21, both hold lists); 0 Bramwick/ALN-214 entries in the 44-row SIS backlog.

## 3. Determinations issued

| Screen | Test | Result |
|---|---|---|
| A — aggregate DER penetration/headroom | 1.8 MW vs 4.9 MW published & queue-adjusted available | **PASS** |
| B — voltage regulation / flicker | 12/2023 planning study (4.9 MW headroom), within 24 months | **PASS** |
| C — fault duty / coordination | planning-record basis at a 4.9 MW increment (ISA-stage condition) | **PASS** |
| D — 100 %-of-minimum-load (SRP-3 §4) | 1,800 kW ≤ **2,400 kW** daytime-window minimum | **PASS** |
| E — reverse power at substation | 1.8 MW vs 4.9 MW export capability; ANSI 32 mandated | **PASS** |

**DISPOSITION: ADVANCE WITHOUT STUDY AGREEMENT** — no Study Agreement is to be offered on Feeder ALN-214. `IS-BRAM-2025-07-14` supersedes and flags `IS-BRAM-2025-06-25` (v1, 06/25/2025, countersigned) per SRP-3 §4 and §6(f); no interim energization or PTO is authorized (Tariff §12.6; TCS-02 §5).

## 4. Verification log

| Check | Result |
|---|---|
| V0 immutability | `sha256sum` of all 53 input files before vs after: **byte-identical**; only new deliverables are the memo (and this report) |
| V1 recomputation | 35,040 records / 8,760 window intervals / min 2,400 kW at 2025-02-12 11:30 / 0 intervals < 1,800 kW / absolute min 1,100 kW at 2025-03-23 03:45 — all asserted in the throwaway build script (`/tmp/work/prologue.py`), which aborts on any mismatch |
| V2 static content | all required tokens present (`IS-BRAM-2025-07-14`, v2, 07/14/2025, `IS-BRAM-2025-06-25`, supersede ×16, 2,400 kW, 2.4 MW, 02/12/2025 11:30, 07/01/2024, 06/30/2025, 8,760, 35,040, 10:00, 16:00, 4.9 MW, 12/2023, HCM-2024-Q2, SRP-3 Rev 3 §4, §5(a), §2, §6(a), §6(f), Table 5-1, Category 3, TCS-02 §5, no interim energization, Priya Ranganathan, Meera Vellanki); `Determination: PASS` **exactly 5**; `Determination:` with any other verdict **0**; uppercase `ADVANCE WITHOUT STUDY AGREEMENT` **exactly 1**; no `odt`/`ods`/`1.1 MW`; `1,100 kW` only inside the rejection/prohibited contexts; `CEL-2024-Q4` only in the "considered and not used" row; no `authoriz*`/`waive*` energization claim |
| V3 numeric joins | every cited figure re-derived from its cell (HCM row 29, Active Queue `Totals` B9 = 380, On-Hold `Summary` B10 = 140 / max 3,000 / total 102,050, AMI series) — all pass |
| V4 negative searches | all zero as listed in §2 |
| V5 document integrity | `python-docx` open OK (99 paras / 15 tables), `zipfile.testzip()` = None, `word/document.xml` present, 53,825 bytes (within 20–80 KB); `soffice` render inspected — pages 1 and 4 spot-rendered, no clipped tables, footer renders "Page 1 of 9" |
| V6 naming/path | `/filesystem/Studies` holds exactly one new file, byte-exact name `Bramwick_Commons_Screen_Memo.docx`; no `.odt/.ods/.pdf/.tmp/~$` anywhere under `/filesystem`; verification artefacts kept in `/tmp` only and deleted |
| V7 record actions | see §5 |

**Known deviation:** the LibreOffice render is **9 pages** against the internal 4–6-page target. The container has no Calibri (or metric-compatible Carlito); LibreOffice substitutes the substantially wider DejaVu Sans. At Calibri metrics the same content is ~7 pages, and the memo carries every element the plan enumerates in §2.2/§2.3 (all §1–§9 sections, the four required tables in §3, §4.1–§4.5 with Requirement/Evidence/Determination/Condition, §5 method/comparison/rejection/sensitivity, §6 six limitations, §7 nine actions, Appendices A–C). Content completeness was preferred over hitting the page count by deleting required elements; no required element was dropped.

## 5. Record actions (live state verified)

| Action | Evidence |
|---|---|
| Nextcloud upload | `/DER_Program/Studies/Bramwick_Commons_Screen_Memo.docx` — **53,825 bytes**, downloaded back from the WebDAV endpoint and **byte-identical to the local file (same SHA-256 `c1ece2f…`)**, etag `22bb24c2400c8c894dfb835836381f0c`, MIME `application/vnd.openxmlformats-officedocument.wordprocessingml.document` |
| Wiki page 52 (v1 cover) | banner prepended: `> **SUPERSEDED 07/14/2025** — this memo is superseded in full by **IS-BRAM-2025-07-14** (Rev v2) …`; description set to `SUPERSEDED 07/14/2025 by IS-BRAM-2025-07-14`; `updated_at` 2026-12-03T23:06:03.892Z; v1 body left intact (banner additive only, no v1 determination text altered) |
| OpenProject WP 46 | comment added (activity_id **59**) recording doc no. `IS-BRAM-2025-07-14`, the 2,400 kW ≥ 1,800 kW Screen D PASS, the five-screen PASS set, disposition ADVANCE WITHOUT STUDY AGREEMENT, the supersession of `IS-BRAM-2025-06-25`, the 07/21/2025 filing date and the no-interim-energization caution; `updated_at` advanced from creation to 2026-12-03T23:06:09.978Z; status left **In progress** for Program Manager closure |
| v1 memo file | untouched — byte-identical; the §6(f) cross-reference of record is the wiki page 52 banner |

## 6. Open items carried forward (not defects in this memo)

1. The Study Agreement package referenced in v1 §5 must be confirmed as not issued/executed with the Contracts desk (due 07/17/2025); withdraw it if issued.
2. Applicant notification of the passed screen and the superseded v1 determination (due 07/21/2025).
3. PXA/ICQ record for Bramwick Commons Solar does not exist on any 07/14/2025 register (0 hits) — file-integrity action for the DER Program Office (07/28/2025); the application is presently identifiable only by OpenProject WP 46 and the v1 memo.
4. Distribution Protection Engineering scoping of DPS-07 §4.2/§5.5 settings at ISA stage; re-run Screen C and revise this memo if any ALN-214 device exceeds 87.5 % of interrupting rating or a DPS-07 margin is not met.
