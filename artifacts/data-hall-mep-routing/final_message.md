The coordinated IFC4 BIM model and clash-free MEP routing for **Data Hall 1 (`hall_seed000_d000`)** have been authored and verified across all seven drawing sheets (`A-101`, `A-301`, `A-601`, `A-602`, `M-101`, `E-101`, `F-101`).

### Deliverables
- **`output/solution.py`** — Self-contained, deterministic Python generator using only `ifcopenshell==0.8.4`, `numpy`, and the Python standard library (zero runtime image reading, zero network access). Accepts `sys.argv[1]` as the output IFC4 path (defaulting to `output/model.ifc`), executes in **~1.6 s** (limit `300 s`), and produces identical `GlobalId`s across runs.
- **`output/model.ifc`** — Valid IFC4 model (`487,811 B`) in millimetre project length units (`IfcSIUnit` `MILLIMETRES`, placement translations passed to `ifcopenshell.api` in metres, 2D parametric profiles only, full `IfcProject → IfcSite → IfcBuilding → IfcBuildingStorey` hierarchy, `IfcDistributionSystem`s, `IfcRelConnectsElements`, and `Pset_DCM_*` property sets).
- **`output/reconciliation.json`** — Machine-readable drawing-note reconciliation log documenting every extracted clearance, datum, schedule parameter, and achieved routing metric across all seven sheets.

---

### Rebuilt Hall Background (Exact Match to `A-101` / `A-301` / `A-601` / `A-602` / `F-101`)
- **Envelope & Vertical Datums (`27,000 × 21,000 mm`, `600 mm` tile grid)**:
  - `STRUCTURAL-SLAB` (`IfcSlab`/`BASESLAB`, `Z ∈ [-1100, -900]`), `ACCESS-FLOOR` (`IfcSlab`/`FLOOR`, `35 mm` panel `Z ∈ [-35, 0]`), `CEILING-SLAB` (`IfcSlab`/`ROOF`, `Z ∈ [3600, 3800]`).
- **Structural Columns (`6`)**: `COL-A1..C2` (`IfcColumn`/`COLUMN`, `600 × 600 × 3600 mm`, `Z ∈ [0, 3600]`) at grids `X ∈ {8400, 16800, 25200}` × `Y ∈ {8400, 16800}`.
- **Cabinets (`128`: `119` C1 + `9` N1) & In-Row CRAHs (`18`)**: Exact bay sequences on Rows `A–F` (`22, 23, 18, 23, 22, 20` racks; cross-aisle east edge common at `X = 11400 mm`; 1:1 verified tile addresses `D05..AF05` through `D28..AG28`; `IfcFurniture`/`USERDEFINED`/`"Rack"` with SOUTH `R_z(0)` and NORTH `R_z(π)` facing rotations about footprint center).
- **Perimeter CRAHs (`4`)**: `CRAH-01..04` (`1200 × 900 × 2000 mm`, NORTH facing, tiles `B01, P01, AC01, AQ01`, `100 kW`, DN100).
- **Power Distribution Units (`6`)**: `PDU-01..06` (`IfcElectricDistributionBoard`/`USERDEFINED`/`"PDU"`, `762 × 813 × 1959 mm`, `225 kVA`, front flush with served row front face, tiles `AJ05..AK28`, `4238 mm` E-wall gap at `PDU-06`).
- **Cold-Aisle Containment (`4` Roof Panels + `8` End Doors)**: `CAC-BC` (`Y = 7200`) and `CAC-DE` (`Y = 12600`), roofs `8400 × 1400 × 55.5 mm` at `Z ∈ [2000.0, 2055.5]`, end doors `60 × 1400 × 2055.5 mm` placed `2.0 mm` outside roof/cabinet ends.
- **Sprinkler Grid (`79` Heads)**: `63` ceiling pendent heads at deflector `Z = +3574.6 mm` (`9 × 7` grid, with `(16500, 16500) → (16440, 16500)` and `(25500, 16500) → (25500, 16440)` relocated `+35 mm` clear of `COL-B2`/`COL-C2`) + `16` in-aisle pendent heads at deflector `Z = +1890.0 mm` (`8` per contained aisle).

---

### Optimized Coordinated MEP Routes & Achieved Clearances
All three services use a provably minimum-branch shared hot-aisle topology (trunks in West Service Strip `X ∈ [0, 1800]`, constant elevation per service, `1.5 mm` face butt-joints, `IfcRelConnectsElements`, and `IfcDistributionSystem` assignments):

| Service | IFC Class / System | Zone & Elevation `Z` (mm) | Segments | Route Length (m) | Supports (`IfcBuildingElementProxy`) |
|---|---|---|---:|---:|---|
| **Telecom Cable Tray (`CT-1`)** `683 × 127` | `IfcCableCarrierSegment` / `DATA` | Overhead `[+2610.0, +2737.0]` | 5 | **59.806** (OH) | — |
| **Power Busway (`BW-1`)** `128 × 147` | `IfcCableSegment` / `ELECTRICAL` | Under-floor `[-220.0, -73.0]` | 5 | **59.621** (UF) | `49` `BuswaySupport` (max spacing `1395.9 mm ≤ 1500 mm`) |
| **Chilled Water (`CHW-1`)** DN100 (`114.3` bare / `168.3` jacket) | `IfcPipeSegment` / `CHILLEDWATER` | Under-floor `Z_c = -620.0` (jacket `[-704.15, -535.85]`) | 6 | **86.556** (UF) | `40` `PipeSupport` (clear of `168.3 mm` jacket) |
| **Total** | 3 connected networks + 2 entry terminations | `0.0 m` in clear-height band `[0, 2600]` | **16** | **205.983 m** | **89 supports + 2 terminations** |

#### Key Quantitative Compliance & Connectivity Metrics
- **Connectivity**: `1` connected component per service reaching entry `(0, 9900)` within `5.0 mm`.
- **Row Coverage (`≥ 80%` required within `2500 mm`)**: Across all 6 rows × all 3 services — full-span X-projection **`≥ 86.6%`**, occupied-cabinet X-projection **`≥ 83.1%`**, discrete rack count **`≥ 95.0%`** (2D) and **`≥ 90.0%`** (3D centroid).
- **CRAH Proximity (`≤ 2500 mm` required for all `22` CRAHs)**: Worst-case across all 4 perimeter + 18 in-row CRAHs is **`1664.3 mm`** (2D) and **`2322.6 mm`** (3D centroid).
- **Code Clearances**:
  - Overhead clear height: **`2610.0 mm`** (`≥ 2600 mm`; `0.0 m` in clear-height band).
  - Ceiling sprinkler deflector clearance: **`837.6 mm`** (`≥ 460 mm` standoff & `≥ 450 mm` NFPA 13; `9` ceiling heads directly above `CT-1`).
  - Tray–Busway separation: **`2683.0 mm`** vertical (`≥ 300 mm` ANSI/TIA-942 7.3.1).
  - Busway–CHW jacket vertical separation: **`315.85 mm`** (`≥ 300 mm`), plus **`≥ 51.85 mm`** horizontal offset along all parallel runs and trunks.
  - Under-floor top clearance below access floor underside (`-35.0 mm`): **`38.0 mm`** (`≥ 20 mm` ANSI/TIA-942-B 8.6.2).
  - Structural column XY clearance (all elevations): **`≥ 858.5 mm`**.
  - PDU `1800 mm` dedicated space (`Z ∈ [1959, 3759]`): **0 penetrations**; nearest CHW pipe is **`992.9 mm`** away horizontally and **`2495.3 mm`** vertically below PDU top (`+1959 mm`).

---

### Verification Evidence
1. **IFC4 Schema Gate**: `ifcopenshell.validate.validate(model, logger, express_rules=True)` → **0 errors** across all `363` shaped products and `363` `Pset_DCM_*` property sets.
2. **3D Mesh Clash, Insulation & Code Audit (`check_ifc_clashes`)**:
   - At both `insulation_mm=25.4` (1-inch CHW insulation) and `insulation_mm=27.0` (ASTM C585 `168.3 mm` jacket OD) with `tolerance_mm=2.0`:
     - `schema_errors = 0`
     - `bvh_clash_count = 0`
     - `hard_clash_count = 0` (`bg_vs_bg=0`, `mep_vs_bg=0`, `mep_cross_service=0`, `same_service_junction=0`)
     - `insulation_clash_count = 0`
     - **0 MEP code violations** (the 16 `clear_height_2600mm_overhead_fixture` diagnostics correspond solely to the 16 architect-specified in-aisle sprinklers hanging under containment roofs at `+1890.0 mm` per `A-301` Detail 3 & `F-101` Note 8; all `478` `bg_vs_bg` `0.0 mm` face touches are standard flush architectural interfaces between columns, slabs, cabinets, and containment roofs with `0` MEP touches).
3. **Deliverables Gate (`verify_deliverables`)**: `ok: true`, `ALL_OK` (`output/solution.py`, `output/model.ifc`, `output/reconciliation.json` verified non-empty, valid, and free of placeholders/NaN/Inf).