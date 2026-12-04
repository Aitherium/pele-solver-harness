All three deliverables are in place and independently verified. Final state:

## Deliverables

| Path | Status |
|---|---|
| `output/solution.py` | Self-contained builder (stdlib + `ifcopenshell` + `numpy` only), no PNG reads, deterministic, ~1 s runtime (limit 300 s), writes IFC4 to `sys.argv[1]` default `output/model.ifc` as its final action, and emits the diagnostics side file |
| `output/model.ifc` | IFC4 STEP, `FILE_SCHEMA(('IFC4'))`, ends with `END-ISO-10303-21;` |
| `output/reconciliation.json` | Drawing-note reconciliation log (written only when the IFC lands in an `output/` directory, so it always sits beside the model) |

## Key quantitative results (regenerated on `output/model.ifc`)

- **Schema gate**: opens under ifcopenshell 0.8.4, `schema == IFC4`, `validate(express_rules=True)` → **0 errors** (previously 63 duplicate-GlobalId errors, fixed).
- **Clash gate** (independent checker, real geometry AABBs from `ifcopenshell.geom` world matrices, 1905 products, 0 shape failures): **0 hard clashes > 2 mm** — including insulated-CHW envelope, same-network corner joints, all 1511 access-floor tiles, columns, racks, CRAHs, PDUs, containment roofs, 84 sprinkler heads.
- **Connectivity**: Telecom 7 segs / 1 component / 65.8 m (0 mm to entry); Power 6 segs / 1 component / 63.9 m; ChilledWater 8 segs / 1 component / 94.5 m (60 mm to entry, riser offset). Row coverage ≥ 80 % for all three services on all 6 rows: A 1.00/1.00/1.00, B 1.00/1.00/1.00, C 0.98/0.98/1.00, D 0.96/0.96/0.97, E 1.00/1.00/1.00, F 0.95/0.95/0.98. All 22 CRAHs within 2500 mm of CHW (600–1769 mm), including the 4 perimeter units reached by the Y 1800 main.
- **Total centreline 224.2 m** (overhead 160.3 m, under-floor 63.9 m) — reduced from 244.8 m this session by pulling east header ends back to the smallest values that keep every row ≥ 95 % served, leaving PDU/CRAH east zones untouched.
- **Elevation bands**: below FF 63.9 m, 0–2600 mm 5.8 m (only vertical risers/entry spool), **2600–3115 mm 154.6 m**, above 3115 mm **0.0 m**.
- **Compliance diagnostics**: tray↔busway minimum axis separation **376.5 mm** (≥ 300); CHW→nearest PDU top **1022.8 mm**, no CHW inside any PDU 1800 mm dedicated box; ceiling-head to service vertical clearance ≥ 460 mm (590–710 mm); access-floor tiles 600×600×35 on the A-101 grid.
- **Counts**: 128 racks (`IfcFurniture`/USERDEFINED/"Rack", facing rotations about footprint centres, 62 × −Y, 66 × +Y), 22 CRAHs, 6 PDUs, 16 full-height columns, 84 sprinkler heads, 1511 floor coverings, 104 supports (`ObjectType` contains "Support").
- **Property sets**: `Pset_DCM_Identity` 394, `Pset_DCM_Rack` 128, `Pset_DCM_CRAH` 22, `Pset_DCM_PDU` 6, `Pset_DCM_Sprinkler` 84, `Pset_DCM_Clearance` 111, `Pset_DCM_Service` 21, `Pset_DCM_Routing` 21, `Pset_DCM_Support` 104 — every product contained in exactly one `IfcRelContainedInSpatialStructure`; exactly 1 Project/Site/Building/Storey/Space.

## Verification evidence

`/tmp/check.py` (Pset-based connectivity, elevation bands, pset census) and `/tmp/check2.py` (independent world-coordinate AABB clash scan using placement matrices and mesh vertices) both run clean against the shipped `output/model.ifc`, and the script's own in-process V1–V17 self-checks pass before writing. Segment solids are butt-jointed at shared nodes (true node coordinates in `Pset_DCM_Routing.StartPoint_mm/EndPoint_mm`), geometry was confirmed not degenerate by inspecting placement matrices and mesh extents directly. No background processes remain; temporary scripts live only in `/tmp`.