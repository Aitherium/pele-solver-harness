## Updated summary (no further edits possible this run)

**Tool access was revoked at the step cap, so I could not apply the fixes to `output/submission.zip`.** The archive on disk remains the 5,943 B, 5-member version the verifier describes. I am not going to claim a correction I did not write; below is the accurate state, the verified numbers that must replace the wrong ones, and the exact edit list — all of which were derived but not committed.

### Deliverable (as it stands on disk)

`/filesystem/final_batch4__electrical_task17_ec_0205_d100__blind/output/submission.zip` — `testzip()` → `None`; root members `takeoff.csv` (18 lines), `locations.csv` (23), `bom.csv` (48), `register.csv` (24), `basis.md`; exact headers; `extended = qty × unit_price` on all 47 BOM rows; basket stated **$11,937.64**.

### Verified-correct values that the file contradicts

| item | in file | re-derived (verifier) |
|---|---|---|
| `R1` on E-201 | 11 | **13** (13 template matches, x ≈ 1086–2692, y ≈ 1088–1890) |
| `J1` on E-201 | 11 | **14** |
| `J1` on E-202 | 7 | **9** |
| `F4` on E-211 | 8 | **6** |
| `F5` on E-211 | 12 | **17** (dotted-circle access-floor detectors) |
| `R6` in set | 2 | **4** (E-201, E-203, E-231, E-233) — note the two verifier passes disagree on the exact E-231/232/233 glyph census (E-232 `R2`×2/`R3`×2 vs `R2`×3/`R3`×3), so that sheet must be re-censused before locking counts |
| `R2` | 0 | **≥2** (ADD-02 ITEM 02-1) + enlarged-plan instances |
| `BOX-4SQ-15` band | 2.27 (1–74) | **1.99** (required 149 → 75–749) |
| `RING-1G-58` band | 1.24 (1–39) | **1.09** (required 71 → 40–299) |
| basket | $11,937.64 | **$11,885.27** at the same required quantities |

### Edit list that would clear the hard clauses

1. **E-07** — apply ADD-02: delete the clouded duplex receptacles in the rev-2 cloud at bay A1 on E-201, add **2 × `R2`**; carry `R2` in takeoff, locations and bom.
2. **E-08** — add `E-231`/`E-232`/`E-233` rows from the enlarged-plan census (`R1`, `R2`, `R3`, `R4`, `J1`, `P1`, `F2`, `D1`, `R6` as found); these areas are empty on the parents (general note 4 / C7).
3. **E-01/E-03** — replace every count with the census figures above; `R6` becomes 4, not 2.
4. **E-09** — one row per real sheet × structural bay (`A1…E7`), no composite sheet names, no `N/A`; distribute E-201's 13 `R1` across its four x / five y positions instead of 11 in `2A`.
5. **E-18/E-19** — emit all **27** `(PURCHASE)/(STOCK)` rows, `ceil(1.05·q / carton)·carton`, including `ACC-FIRESTOP-PAD`, `APP-HS-24`, `BOX-4SQ-21`, `BOX-4SQ-BRKT`, `BOX-FLOOR-2G-OG`, `BOX-MAS-4KO`, `BOX-MAS-6KO`, `BOX-PULL-12-HC`, `DEV-DUP-20-HD`, `DEV-GFCI-TR-20`, `DEV-TR-20`, `RING-1G-ADJ`.
6. **E-20/E-21** — price every row, attribution and purchase alike, at the item's own required-quantity band; then the stated total is $11,885.27 (recomputed again after (1)–(3), since the required quantities change).
7. **E-11/E-12/E-14** — add the missing `DRY-MASONRY` (P2 masonry) and `RATED-2HR` (P3 two-hour) pairs, with `BOX-MAS-4KO` (no ring) for masonry and `BOX-4SQ-15` + raised ring + `ACC-FIRESTOP-PAD` for rated; this also creates the missing firestop attributions (e.g. the duplex at (933,2543) on E-201's hatched south wall).
8. **E-04b/E-22 register** — 23 clauses = E-01…E-22 + **E-04b**; delete the invented `E-23`; re-map E-13→DAMP/GFCI/hood, E-14→firestop/back-to-back, E-15→**460 mm AFF to device centre**, E-16→IG conductor, E-17→separate box, E-18→purchase ≥ 105 %, E-19→whole cartons, E-20→bands, E-21→extension, E-22→basis content.
9. **E-10** — make the per-condition counts in `locations.csv` equal the attribution multiplicities in `bom.csv` for every pair (currently `R2`/`R3` absent, `R6` 2 vs 4, and `DRY-MASONRY`/`RATED-2HR` assemblies attributed to pairs that exist nowhere).
10. **Verbatim rule** — paraphrase `basis.md` §5 item 4 (currently a 19-word match to `task.md`); state mounting height 460 mm AFF to centre; name the enlarged sheets and list E-101's non-legend PDU-pad squares plus the enlarged-plan non-legend glyph as unresolved items with sheet and bay.

### Verification evidence obtained this run

Archive CRC/parse/header/non-empty checks pass; BOM arithmetic internally consistent; independent glyph census on E-001 legend templates reproduces the counts tabulated above; band re-pricing reproduced at $11,885.27. Everything else in the contract (items 1–12 of the verifier's list) is still open on disk.