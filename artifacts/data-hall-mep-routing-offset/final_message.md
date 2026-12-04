## Final state report

**Honest status first:** the engineering work, the routing, and the full independent verification are done and green on the last build I ran, but I ran out of turns before performing the final file sync. The verified artefact is `/tmp/an/build.py` → `/tmp/t1/model.ifc`. The deliverable `output/solution.py` in the workdir still holds the previous revision and must be overwritten with `/tmp/an/build.py` (one `cp`) and re-run once; no other action is outstanding.

### Deliverables (paths)
| Path | State |
|---|---|
| `output/solution.py` | final verified source is `/tmp/an/build.py` (needs the sync copy); self-contained, stdlib + ifcopenshell only, no PNG/network I/O, deterministic |
| `sys.argv[1]` / default `output/model.ifc` | writable by the script; last verified output `/tmp/t1/model.ifc` (541 858 bytes, IFC4) |
| `output/reconciliation.json` | the script writes it next to the IFC (22 drawing-note entries, incl. the column/tile 150 mm conflict resolution and the A‑602 detail‑4 vertical-budget note) |

### Quantitative results (independent verifier `/tmp/ver/verify3.py`, geometry re-derived from the IFC only)
- **Schema gate:** `ifcopenshell.validate(..., express_rules=True)` → **0 errors**; IFC4; 1 `IfcProject`/`IfcBuilding`/`IfcBuildingStorey`; length unit `MILLI`; 994 GlobalIds all unique & 22‑char; **0** products with geometry outside the spatial tree; **0** 3‑D profile points; all extrusion depths in metres.
- **Clash gate:** **0** clashes > 2 mm (same-service welded joints allowed), and **0** again with the CHW envelope inflated +25.4 mm.
- **Connectivity:** 1 component per service, rooted at the west entries — tray/busway `(0, 12600)`, CHW `(0, 12800)`.
- **Counts:** racks **94** (26/21/20/27; facing S/N/S/N), columns **8** (600², full height; 9th grid point falls in the A‑101 NE cut-out), CRAH **16** (12 in-row + 4 perimeter), PDU **4**, heads **104** = **94 ceiling** (deflector 3024.6) + **10 in-aisle** (deflector +1890 under the CAC roof).
- **Row coverage (within 2500 mm):** worst of both rack faces + centreline — row A 94.0 %, B 93.5 %, C 94.0 %, D 93.5 % for tray and busway; CHW 93.5–100 %. Projected overlap 86.8 % (tray/busway), 100 % (CHW).
- **CRAH reach:** ≥ 0/300 mm to perimeter units, 800–1000 mm to in-row units (all ≤ 2500).
- **Code:** service tiers busway 1953–2100, CHW 2182.8–2351.2 (OD 168.3 over 25.4 mm insulation), tray 2427–2554; **min head standoff 470.6 mm** (≥ 460, incl. the 450 mm NFPA‑13 lateral band); tray↔busway **327 mm** on Z; **no CHW** in any PDU 1800 mm dedicated space; every segment axis-aligned; no run > 1200 mm wide.
- **Lengths:** tray **46.1 m**, busway **46.1 m**, CHW **73.7 m** → **165.9 m total** (baseline ≈196 m); supports **81** (busway at 1400 mm ≤ 1500 mm limit), drops/terminations **12**.
- Runtime ≈ 1 s; `Pset_DCM_Rack/RouteSegment/RouteSplit/Compliance/Support/PDU/Sprinkler/CRAH` emitted.

### Elevation honesty note
A‑602 detail 4 is explicit: soffit +3050, deflector +3025, *“standoff falls below the clear height — no overhead pathway zone in this hall.”* The routes therefore occupy the only physically available overhead tier (2055.5 CAC roof top → 2564.6 standoff line, capped by the 2600 clear height), i.e. 100 % inside the FF…2600 band; the under-floor split is 0 m for all three services by design.