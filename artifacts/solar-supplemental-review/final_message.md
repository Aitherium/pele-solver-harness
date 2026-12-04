All gaps are now closed.

## Deliverables

| Path | Detail |
|---|---|
| `/filesystem/Studies/Bramwick_Commons_Screen_Memo.docx` | 53,825 bytes, SHA-256 `c1ece2f36b365f8da264c1768bd48cfea0d899e2ebb5cdfd8dd28ae046e1162b` — doc no. `IS-BRAM-2025-07-14`, Rev v2, 07/14/2025, Interconnection Studies; 99 paragraphs / 15 bordered tables; letter 612×792, 1" margins, Calibri, real `PAGE`/`NUMPAGES` field in `word/footer1.xml`; full §1–§9 + Appendices A–C |
| `/filesystem/FINAL_MESSAGE.md` | 9,298 bytes — report of record (deliverable control, quantitative results, verification log, record actions, carried-forward items) |
| Nextcloud `/DER_Program/Studies/Bramwick_Commons_Screen_Memo.docx` | 53,825 bytes, etag `22bb24c2400c8c894dfb835836381f0c`; **downloaded back from WebDAV and byte-identical to the local file (same SHA-256)** |
| Wiki page 52 | banner prepended `> **SUPERSEDED 07/14/2025** — … superseded in full by **IS-BRAM-2025-07-14** (Rev v2) …`; description `SUPERSEDED 07/14/2025 by IS-BRAM-2025-07-14`; `updated_at` 2026-12-03T23:06:03.892Z; v1 body untouched |
| OpenProject WP 46 | comment added, activity_id **59** (doc no., 2,400 kW ≥ 1,800 kW PASS, five-screen PASS set, disposition, supersession of `IS-BRAM-2025-06-25`, 07/21/2025 filing date, no-interim-energization caution); `updated_at` 2026-12-03T23:06:09.978Z; status left **In progress** |

## Key quantitative results (re-derived from source cells, asserted in the build)

- AMI `AMI Interval Load` rows 5–35044: **35,040** records / 35,040 unique timestamps, 15-min, 07/01/2024 00:00 – 06/30/2025 23:45, 365 days × 96, no gaps/dupes/nulls/negatives.
- Daytime window 10:00–16:00 (start hour): **8,760** intervals, **0 excluded** → **minimum 2,400 kW at 02/12/2025 11:30 (2.4 MW)**; 0 intervals < 1,800 kW; sensitivity 2,418 kW at 01/25/2025 10:00 (unchanged).
- **Screen D: 1,800 ≤ 2,400 kW → PASS**; headroom 600 kW = **25.0 % of the minimum (33 % of the request)** — the mislabel is corrected in both §4.4 and the §5 comparison table; utilisation 75.0 %.
- Prohibited basis appears only in rejection context: absolute overnight minimum **1,100 kW at 03/23/2025 03:45**.
- Screen A: HCM-2024-Q2 Rev 1 row 29 = ALN-214 / Larkspur Ridge / 12.47 kV / 4.9 MW / Pure Generation / 12/2023; queue adjustment 0 MW (380 active, 0 on ALN-214) → 1.8 MW = **36.7 %**, residual 3.1 MW. B: 12/2023 is 19 months old → inside the 24-month window. C/E: 1.8 MW = 37 % of the 4.9 MW screened/export increment; Cat 3 POI recloser + ANSI 32 carried as ISA conditions.
- Negative searches all zero (0 ALN-214 in active queue; 0 Bramwick in any register, both hold lists, 44-row SIS backlog).
- **DISPOSITION: ADVANCE WITHOUT STUDY AGREEMENT**; `IS-BRAM-2025-06-25` superseded and flagged per SRP-3 §4/§6(f).

## Verification evidence

- **V0**: `sha256sum` of all 53 input files before/after → **byte-identical**; only new files are the memo and `FINAL_MESSAGE.md`.
- **V1**: throwaway recompute in `/tmp/work/prologue.py` asserts 35,040 / 8,760 / 2,400 kW @ 2025-02-12 11:30 / 0 intervals < 1,800 / absolute 1,100 kW @ 2025-03-23 03:45 — build aborts on mismatch.
- **V2**: all required tokens present; `Determination: PASS` **exactly 5**, `Determination:` with any other verdict **0**, uppercase `ADVANCE WITHOUT STUDY AGREEMENT` **exactly 1** (§5.4 and Appendix C re-worded), literal `§6(a)` and `no interim energization` now present; no `odt`/`ods`/`1.1 MW`; `1,100 kW` only within ±250 chars of *prohibited/absolute overnight/not used*; `CEL-2024-Q4` only in the "considered and not used" row; no `authoriz*`/`waive*` energization claim.
- **V3/V4**: every cited figure re-derived from its cell (HCM row 29, `Totals` B9 = 380, `Summary` B10 = 140 / max 3,000 / total 102,050, AMI series, all 12 monthly minima); negative searches zero.
- **V5**: `python-docx` opens, `testzip()` None, `word/document.xml` present, 53,825 bytes (20–80 KB band); LibreOffice render pages 1 and 4 spot-rendered — no clipped tables, footer renders "Page 1 of 9"; all verification PDFs/PNGs deleted; no background processes.
- **V6**: exactly one new file in `/filesystem/Studies` with the byte-exact name; no `.odt/.ods/.pdf/.tmp/~$` anywhere.
- **Known deviation (documented in `FINAL_MESSAGE.md`)**: render is **9 pages** against the 4–6-page target — the container has no Calibri/Carlito and LibreOffice substitutes the much wider DejaVu Sans; typographic tightening (cell margins, spacing, table font) was exhausted without effect, and I declined to delete required §2.2/§2.3 elements to reach the page count.