## Deliverable

**`/filesystem/CFDME-2025-041_resolution_note_revA.docx`** — the only file created; all 50 pre-existing files byte-identical (SHA-256 snapshot diff: NEW = the note, CHANGED = none, DELETED = none). 41,495 bytes, real OOXML, 4 pages, Letter, 1″ margins, 11 pt body, 5 bordered tables with bold header rows, Heading 1/2 styles, no images/comments/tracked changes/protection.

## What the note says (answers to your questions)

**Where the index lands, and the band call.** On the basis fixed in the 10/08/2025 scoping memo and repeated in the report — **D\* = 3.76 m, dx = 0.5 m** — the index is **D\*/dx = 7.5 (dimensionless)**, mid-band in the [5, 10] band, 2.5 of margin either side: band met *on that basis*. But 0.5 m is only the study's **background** size. The cells that carry the reported result (T_peak = 1461 K, U_z,peak = 12.4 m/s) are **0.125 m → index 30**; the production mesh is 4.0 m background, 0.25 m plume box (**15.0**) and 0.125 m within 3.00 m of source (**30.0**). **No 0.5 m region exists in the plume of either mesh** — the index is above the ceiling, i.e. over-resolved, not under-resolved. Recomputed D\* = **3.74 m** (Q̇ = 30.1 MW = 3.01 × 10⁷ W, ρ∞ 1.204 kg/m³, cp 1005 J/(kg·K), T∞ 293.15 K, g 9.81 m/s² → 27.09^0.4); the memo's 3.76 m is a 0.5 % carry (7.52 → 7.48), no effect on the band call.

**What acceptance rests on, and what Marguerite must decide.** On **QA VS rev 3 §5.2 — Pope resolved-TKE 84 % ≥ 80 %**, which §5 permits as sufficient alone. Two rulings are requested: (1) **which dx is the representative cell edge** under §5.1 (0.5 m study background vs. 0.25/0.125 m actually carrying the plume); (2) **whether §5.2 alone governs or both criteria must be stated as met**. A third, minor: memo §5.1 value 3.76 m vs. recomputed 3.74 m.

**Was the resolved-energy figure inside the region described?** Yes — plume axis, z = 0.75 D\* ≈ 2.8 m above source top (plume core), averaged over ≥ 20 puffing cycles ≈ 23 s at the measured 1.15 s period (0.87 Hz, matching f = 1.5·D^(−1/2) at D = 3.0 m). Caveat recorded: the 84 % sits on 0.125 m cells, four times finer than the 0.5 m behind the 7.5, and the study file holds a single sample time (t = 40.0 s), no k_res/k_sgs series.

**Do the ambient values represent the site?** No — 1.204 kg/m³ / 293.15 K is a **standard 20 °C reference atmosphere**; the parcel envelope is 35–42 °C (max 41.8 °C in the ALERT record). Because D\* ∝ (p∞/R)^0.4, a self-consistent 42 °C pair leaves D\* at 3.74 m; the index moves < 5 % under every variant, including ~700 m elevation (3.87 m → 7.7). No band call changes; the body should say so explicitly.

**Can Item 4 close?** **No, not on rev B:** the values live in Appendix C, the body of §6 is a three-grid table that rev 3 §4/§6 bars as LES verification evidence, and the dx basis needs her ruling. It closes on a rev C §6 body statement (named SGS closure, D\*, dx with refinement structure, cell counts 11 214 862 / 11 196 000, index with units, Pope fraction with probe height and window, one sentence on which criterion is met and by margin) plus her ruling recorded — **no re-run, no finer mesh**. One gap flagged: nothing on the server records the WALE / dynamic-Smagorinsky choice.

## Verification evidence

- All 26 required strings present (`MISSING: []`), forbidden strings absent (`FORBIDDEN: []`), **GCI mentioned exactly once** (the negative statement), 5 tables, both heading levels, core properties title/author/subject set as specified, line 3 and closing line verbatim.
- Page count 4 (LibreOffice render), two independent opens (python-docx + `apps__word_v2_read_document_content`: 50 paragraphs, 5 tables, correct element order).
- Numbers re-derived independently from the source files (pandas on the met CSV: max 41.8 °C, 75 hot hours; checkMesh volumes → 0.5/0.25/0.125 m; 3.7416 m from 27.08^0.4).
- No `.odt`/`.ods`/`.rtf`, no duplicate or draft `.docx`, no `.md` files, no helper scripts outside `/tmp`, no background processes.
- OpenProject / Nextcloud / `FINAL_MESSAGE.md` clauses are inert here: only the `apps` server exists (verified by tool discovery), so no journal, work-package or upload record exists to reconcile — creating one would have violated the one-file rule.