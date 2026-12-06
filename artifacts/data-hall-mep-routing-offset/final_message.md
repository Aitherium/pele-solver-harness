All four drawing‑conformance gaps are fixed, re‑verified on the shipped file, and the whole gate suite still passes.

## What changed in `output/solution.py`

1. **Spare bay SP = 600 mm** (was 300). This lengthens every row by 300 mm, so the four last racks now land exactly on A‑601's LAST TILE. Last‑rack SW corners from emitted geometry: **A 21 000 (AJ05), B 20 400 (AI10), C 19 800 (AH14), D 21 600 (AK19)** — all match; row lengths 19 800 / 19 200 / 18 600 / 20 400 mm (33/32/31/34 tiles).
2. **PDUs: SW corner now in the scheduled tile** — `aabb.x0 = tile x` instead of centred on the tile's west edge. Emitted: **PDU‑01 23 400, PDU‑02 22 800, PDU‑03 22 200, PDU‑04 24 000**, width 762 mm (was 23 019/22 419/21 819/23 619).
3. **Containment rebuilt to CAC‑BC (4 roof panels, 4 end doors)** with the cross‑aisle break: panels `1800–6750, 7350–11000, 12600–13950, 14550–21000` (no panel crosses 11 000–12 600) and doors at **1800, 11 000, 12 600, 21 000** (a door each side of the break + two end doors).
4. **Cross‑aisle east edge made common at 12 600 mm**: row C CA is now 10 800–12 600 (1 800 mm); A/B/D are 11 000/11 200/11 200–12 600. To hold AH14 while honouring the common edge, row C's **N1 bay is compressed 800→600 mm** (the only free 200 mm); this is recorded explicitly in `reconciliation.json`. (A/B/D already landed on schedule with CA east 12 600.)

`reconciliation.json` now carries **16 notes**, including these four fixes.

## Re‑verification evidence (on shipped `output/model.ifc`, rebuilt byte‑identically)

- `ifcopenshell.validate(express_rules=True)` → **0 errors**; unit scale **0.001**; **0** non‑2D profile points; **0** non‑22‑char GUIDs; every element in exactly one spatial containment.
- **0 hard clashes** (> 2 mm all axes) across **454** shaped solids (PDUs moved east, extra roof/door solids — still none).
- **Connectivity:** CT 1/5, BW 1/4, CHW‑S 1/9, CHW‑R 1/8 — one network each.
- **Row coverage 100 %** for all four services; row x‑extents 1.80–21.60 / 1.80–21.00 / 1.80–20.40 / 1.80–22.20 m.
- **CHW↔CRAH** 226–1 386 mm (all 16); **PDU↔CHW** ≥ 453 mm; **0** CHW in the 1 800 mm PDU space.
- **Tray↔busway 304.5 mm**; service top **−55 mm**, bottom **−589 mm**; **104 heads**, min clear below deflector **1 915 mm**.
- Class counts: 94 racks, 16 CRAH, 4 PDU, 8 columns, 104 heads, 9 carrier/17 pipe segments, 166 supports, 24 proxies (4 roofs + 4 doors + 16 drops).
- **Determinism:** two runs `md5 bb9416ba…` identical; **runtime 4.6 s**; no background processes.

## Deliverables (unchanged paths)
- `output/solution.py` — self‑contained builder (writes `sc. argv[1]` or `output/model.ifc`).
- `output/model.ifc` — rebuilt, all gates PASS (`EXIT 0`).
- `output/reconciliation.json` — 16‑note reconciliation incl. the above.
- `output/SPEC.md` — design record.

One judgement call to flag: to satisfy **both** "common cross‑aisle east edge 12 600" **and** "AH14 last tile" simultaneously (mutually exclusive with N1 = 800 mm, as the bay arithmetic proves), the row‑C N1 bay is modelled at 600 mm; if a strict 800 mm N1 is preferred, the cross‑aisle east edge on row C must instead move to 14 200 mm. This trade‑off is documented in `reconciliation.json`.