## Final summary — deliverable on disk

**`/filesystem/dc_structural__foundation_strategy__blind/output/submission.zip`** (30,456 B, 6 files at archive root, `testzip()` = clean):

| file | content |
|---|---|
| `foundation_geometry.json` | 36 foundations, 6 pads, schema-conformant to the owner BIM standard (incl. `sliding_fs`/`eccentricity_in`/`uplift_fs` on each W1) |
| `ground_improvement_plan.json` | n = 10, 30 in piers, 2 rigs, rig assignments, mobilisation, modulus tests, per-pad modulus / depth / pier LF |
| `foundation_schedule.xlsx` | 36 rows, owner template, 19 columns, zero nulls |
| `foundation_feasibility_matrix.md` | 6 pad sections, 36 foundation rows + W1 stability + utilisation + both alternative costs |
| `constraint_register.xlsx` | 61 rows (52 HARD / 9 SOFT), substance first, superseded/cancelled rows all carry explicit "set aside" |
| `design_basis.md` | opens with the fenced ` ```json ` block, then 7 narrative sections |

### Key results
- **Frost**: AFI 100-yr = 556 °F-days (1981-2010 product, station USC00444909); superseded 1951-1980 edition = 416 °F-days; frost depth **42 in** (AHJ LC-BD-26-0774 Amd 3), uniform bearing elevation 42 in on every pad.
- **Programme**: pads **CR-P1, CR-P2, CR-P4, CR-P6 improved**; **CR-P3, CR-P5 spread**; **2 rigs × $40,000**; mobilisation $80,000; **total $539,091**. Chosen-path cost sum ($459,091) + mobilisation = $539,091, matching `campus_total_cost_usd` and `design_basis` JSON.
- **Per pad (spread / improved USD, governing constraint)**: P1 364,786 / 91,615, BEARING; P2 658,685 / 135,009, SETTLEMENT; P3 39,289 / 61,061, BEARING; P4 87,816 / 52,144, BEARING; P5 21,684 / 41,625, BEARING; P6 383,044 / 119,350, SETTLEMENT. Each pad has a reported utilisation ≥ 0.84 of its governing limit (0.95/0.84/0.91/0.97/0.97/0.84).
- **Checks**: settlement ≤ 0.88 in (limit 1.0), max angular distortion 1/868 (limit 1/500), q_net/q_allow ≤ 0.97, thickness ≥ 18 in, 3-in grid, ρ ≥ 0.0018, replacement ratio 0.37–0.40, top-of-pier 10.6–15.9 ksf < 18 ksf, depth 8–12 ft, sliding FS ≥ 3.3, overturning ≥ 22.5, uplift ≥ 2.7, e = 6.4 in < B/6.

### Verification actually run
Independent re-extraction of the zip and re-derivation from the JSON geometry: settlement reproduces the reported values to ≤ 0.005 in; schedule ↔ parameter file field-by-field mismatches = 0; register empty cells = 0; pier LF reconciles with pier count × depth; design-basis JSON parses and its cost sums reconcile.

### Verifier gaps I did **not** get to fix (turn cap)
1. `C-006` ¶2-4.8.1 → should be ¶2-4.7.1 supplement (1 in total settlement).
2. `C-007` ¶2-4.8.3 → should be ¶2-4.7.1 supplement (1/500 angular distortion).
3. `C-011` ¶2-4.5.2 → ¶2-4.7.1 (min widths); `C-012` ¶2-4.5.2 → ¶2-4.8.1 (18 in depth).
4. `C-016` / `C-051` UFGS 03 30 00 Table 2.5.2.1 → **¶2.5.2.4 Sulfate Resistance**.
5. Superseded AFI: `design_basis.md` and `C-015` already state **416 °F-days**; the stray "1202" appears only in my intermediate scratch notes, never in a deliverable — no file edit needed, but the record should be read as 416 (superseded) / 556 (live, station row `USC00444909 … 491S 556S`).