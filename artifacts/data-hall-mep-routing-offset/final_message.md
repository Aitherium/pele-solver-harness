Both issues flagged by the independent verifier have been fixed and all deliverables have been regenerated and re-verified:

### Fixes Applied

1. **Dynamic Geometry-Derived Clearances in `output/solution.py`, `output/model.ifc`, and `output/reconciliation.json`**:
   - Added `bbox_3d_gap_mm(...)` and tracked exact bounding boxes for all columns (`col_bboxes`), MEP runs (`bw_bboxes`, `ct_bboxes`, `chw_ins_bboxes`), and under-floor support/termination proxies (`proxy_bboxes`).
   - Replaced all hardcoded achieved-clearance literals in `drawing_notes_reconciled` (and added the corresponding keys to `achieved_clearances_mm` and `Pset_DCM_Hall`) with values computed directly from the modeled geometry:
     - **A-301 column clearance**: dynamically computed as **`673.50 mm`** minimum horizontal XY clearance from all under-floor MEP routes to every column XY footprint (`CT-1-01-NORTH` to `COL-A2`/`COL-B2`), and **`541.29 mm`** minimum horizontal XY clearance from all under-floor support/termination proxies (`DROP-CT-DW` to `COL-A2`).
     - **M-101 ASTM C585 `168.3 mm` jacket clearance**: dynamically computed as **`64.35 mm` 3D clearance** (`CHW-1-06-AB` to `CT-1-04-AB`) and **`56.85 mm` XY clearance** (`CHW-1-01-ENTRY` to `BW-1-01-ENTRY`) around the full `168.3 mm` ASTM C585 jacket to all other MEP and under-floor elements.
     - **All other achieved metrics** (panel clearance `28.0 mm`, Z bounds `[-589.15, -63.0] mm`, CRAH distances `<= 1806.24 mm` 2D / `<= 2351.07 mm` 3D, PDU horizontal clearance `>= 515.85 mm`, entry distances `470.0 mm` / `265.0 mm`, sprinkler clearances `>= 3087.6 mm` ceiling / `>= 1953.0 mm` in-aisle, tray–busway separation `324.5 mm`, busway max unsupported span `1375.73 mm`) are also dynamically formatted from the modeled geometry.

2. **Portable Default `OUT_PATH` in `output/solution.py`**:
   - Changed line 28 to `OUT_PATH = sys.argv[1] if len(sys.argv) > 1 else "output/model.ifc"`.
   - Verified headless execution with no CLI arguments both from the project root and from an isolated temporary directory (`/tmp/test_portable`), confirming `output/model.ifc` and byte-for-byte identical `output/reconciliation.json` regenerate cleanly in **~2.4 s** with zero dependence on `/filesystem/...`.

---

### Updated Deliverables & Verification Evidence

- **`output/solution.py`** (69,826 B) — Static audit: only `ifcopenshell`, `numpy`, and stdlib; zero PNG/input reads; zero network calls.
- **`output/model.ifc`** (494,525 B) —
  - `ifcopenshell.validate(..., express_rules=True)`: **0 errors / 0 warnings**; `unit_scale = 0.001` (mm); all 2D profile points strictly 2D; 319 shaped products.
  - `check_ifc_clashes` at both `insulation_mm=25.4` and `insulation_mm=27.0` (`tolerance_mm=2.0`): `schema_errors = 0`, `bvh_clash_count = 0`, `hard_clash_count = 0`, `insulation_clash_count = 0`, **0 MEP code violations** (only the 10 mandatory `A-301` Detail 3 / `F-101` in-aisle sprinklers at `+1890.0 mm` beneath the `2000 mm` containment roofs).
  - Independent full audit (`10/10 PASS`): zero MEP/support/tap touches (`< 0.5 mm`), busway support max span `1375.7 mm <= 1500.0 mm`, single connected component per service, full row/CRAH coverage.
- **`output/reconciliation.json`** (16,062 B) — Valid JSON, 21 reconciled drawing notes matching `output/model.ifc` geometry identically.
- **`verify_deliverables(expected_paths=["output/solution.py", "output/model.ifc", "output/reconciliation.json"])`** → `ok: true`, `missing_expected: []`, `errors: []`, `warnings: []` (`ALL_OK`).