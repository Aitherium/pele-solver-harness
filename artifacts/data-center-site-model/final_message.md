### Deliverable
- **`submission/model.ifc`** (`12,295` bytes, `206` ISO-10303-21 IFC4 STEP entities, pure ASCII, SI `METRE` units, zero `BoundingBox` representations, identity `IFCLOCALPLACEMENT` hierarchy under `IFCSITE`, all `IfcRoot` entities assigned unique valid 22-character IFC Base64 GlobalIds).

---

### Campus Layout, 3D Massing & Network Summary

#### 1. Buildings (`IFCBUILDING` + `SweptSolid` `Body` + `IFCBUILDINGSTOREY` + `DCD_Layout`)

| `LayoutId` | `LayoutType` | Phase | 4-Vertex CCW Footprint `[x, y]` (m) | Area (m²) | Aspect | Solid Z-Range (m) | `HeightM` | Storeys (`Elevation`) | `GrossFloorAreaM2` | Min Setback (m) | `d(WET1)` / `d(WET2)` (m) |
|---|---|---:|---|---:|---:|---|---:|---|---:|---:|---|
| `DH_P1` | `data_hall` | 1 | `[(92,21),(172,21),(172,78),(92,78)]` | `4,560.0` | `1.40` | `[0.0, 9.0]` | `9.0` | 2 (`0.0`, `4.5`) | `9,120.0` | `21.0` | `12.00` / `28.00` |
| `DH_P2` | `data_hall` | 2 | `[(76,196),(166,196),(166,247),(76,247)]` | `4,590.0` | `1.76` | `[0.0, 9.0]` | `9.0` | 2 (`0.0`, `4.5`) | `9,180.0` | `33.0` | `19.72` / `53.08` |
| `SUB` | `substation` | 1 | `[(235,168),(285,168),(285,189),(235,189)]` | `1,050.0` | `2.38` | `[0.0, 5.0]` | `5.0` | 1 (`0.0`) | `1,050.0` | `35.0` | `75.00` / `10.57` |
| `CTP` | `cooling_plant` | 1 | `[(264,224),(298,224),(298,250),(264,250)]` | `884.0` | `1.31` | `[0.0, 3.5]` | `3.5` | 1 (`0.0`) | `884.0` | `22.0` | `117.18` / `68.87` |
| `GEN` | `generator_yard` | 1 | `[(208,238),(234,238),(234,260),(208,260)]` | `572.0` | `1.18` | `[0.0, 3.5]` | `3.5` | 1 (`0.0`) | `572.0` | `20.0` | `83.23` / `78.06` |
| `BRM` | `berm` | 1 | `[(180.5,250.5),(227.5,203.5),(232.5,208.5),(185.5,255.5)]` | `470.0` | `9.40` | `[0.0, 5.2]` | `5.2` | 1 (`0.0`) | `470.0` | `24.5` | `71.42` / `45.29` |
| `RET` | `stormwater_retention` | 1 | `[(205,19),(301,19),(301,45),(205,45)]` | `2,496.0` | `3.69` | `[-0.3, 0.0]` | `0.0` | 1 (`0.0`) | `2,496.0` | `19.0` | `71.06` / `10.78` |

#### 2. Networks & Connectivity Graph (`DCD_Networks` `json` as `IFCTEXT` on `IFCSITE`)
- **`road_p1`** (`road`, `phase: 1`, `width_m: 6.0`, length `309.00 m`): `[[180.0, 0.0], [180.0, 196.0], [249.0, 196.0], [249.0, 240.0]]` — single approved south frontage entrance at `(180.0, 0.0)`, traverses the upland corridor with `17.00 m` pavement-to-wetland clearance from both `WET1` and `WET2`, passes within `7.0–15.0 m` (`≤ 18.0 m`) of all 5 occupied/hazardous structures, and maintains `≥ 4.00 m` pavement clearance from all 7 buildings.
- **`mv_util`** (`mv_power`, `phase: 1`, `width_m: 0.0`, length `88.48 m`): `[[320.0, 195.0], [286.5, 166.5], [242.0, 166.5]]` — originates at exact `UTIL = (320, 195)`, terminates `1.50 m` south of `SUB` at the common junction `(242.0, 166.5)`.
- **`mv_dh1`** (`mv_power`, `phase: 1`, `width_m: 0.0`, length `113.80 m`): `[[242.0, 166.5], [173.0, 76.0]]` — joins `mv_util` at `(242.0, 166.5)` (`0.0 m` gap), terminates `1.00 m` east of `DH_P1`.
- **`mv_dh2`** (`mv_power`, `phase: 2`, `width_m: 0.0`, length `82.96 m`): `[[242.0, 166.5], [233.5, 166.5], [167.0, 200.0]]` — joins at `(242.0, 166.5)` (`0.0 m` gap), routes outside `SUB` (`≥ 1.50 m`), terminates `1.00 m` east of `DH_P2`.
- **Graph**: `9` nodes (`DH_P1`, `DH_P2`, `SUB`, `GEN`, `CTP`, `BRM`, `RET`, `UTIL`, `GATE`) and `8` typed edges (`utility_feed` `UTIL–SUB` via `mv_util`, `power_feed` `SUB–DH_P1` via `mv_dh1`, `power_feed` `SUB–DH_P2` via `mv_dh2`, and `vehicle_access` from `GATE` to all 5 occupied/hazardous structures via `road_p1`).

---

### Key Quantitative Compliance & Safety Margins (All 17 Binding Requirements)

| Requirement | Phase 1 Standalone | Full Build-Out (P1+P2) | Binding Limit | Safety Margin |
|---|---:|---:|---:|---:|
| **Weighted Objective (`1.0×MV + 0.3×Road`)** (6.4, 7.1) | `294.99` (`MV 202.29`, `Rd 309.00`) | **`377.95`** (`MV 285.25`, `Rd 309.00`) | `≤ 314.0` / `≤ 473.0` (ref `454.7`) | `+19.01` / `+95.05` (`76.75` below ref) |
| **Lot Coverage** excl. `BRM`/`RET` (2.5) | `7,066.0 m² (7.89%)` | `11,656.0 m² (13.01%)` | `≤ 13,529.6 m² (15.1%)` | `+1,873.6 m²` |
| **Min Setback** (all 7 incl. exempt `BRM`/`RET`) (2.3) | `19.00 m` (`20.00 m` non-exempt) | `19.00 m` (`20.00 m` non-exempt) | `≥ 18.0 m` | `+2.00 m` (`+1.00 m` exempt) |
| **Wetland Buffers** buildings (`WET1`/`WET2`) (4.1, 4.4) | `12.00 m` / `10.57 m` | `12.00 m` / `10.57 m` | `≥ 8.0 m` | `+4.00 m` / `+2.57 m` |
| **Wetland Buffers** road pavement (`±3 m`) (4.1, 4.4) | `17.00 m` / `17.00 m` | `17.00 m` / `17.00 m` | `≥ 8.0 m` | `+9.00 m` |
| **Hazard Separation** `GEN` to occupied (3.2, Sched. B) | `≥ 30.00 m` (`CTP`) | `≥ 30.00 m` (`CTP`) | `≥ 28.0 m` | `+2.00 m` |
| **Apparatus Access** max centerline dist (3.1, Sched. C) | `15.00 m` (`GEN`/`CTP`) | `15.00 m` (`GEN`/`CTP`) | `≤ 18.0 m` | `+3.00 m` |
| **Single South Frontage Entrance** (3.3, 8.4) | `1` touch at `(180.0, 0.0)` | `1` touch at `(180.0, 0.0)` | `1` touch `≤ 2.0 m` south | Exact `0.0 m`, `≥ 40 m` other edges |
| **Stormwater Retention `RET`** (4.2) | `2,496.0 m²` vs `1,052.6 m²` std | `2,496.0 m²` vs `1,594.2 m²` std | `≥ 11.8%` imperv. (`1,944.2 m²` all) | `+901.8 m²` std (`+551.8 m²` all) |
| **Acoustic Noise** at `R1` / `R2` (3D & 2D) (5.1, A.6) | `37.54` / `38.64 dB(A)` | `38.00` / `38.65 dB(A)` | `≤ 42.35 dB(A)` | `+4.35 dB` / `+3.70 dB` |
| **3D Visual Screening of `GEN`** (`z_eye=1.7 m`) (5.2, A.2) | `84/84` (`R1`), `84/84` (`R2`) by `BRM` | `84/84` (`R1`), `84/84` (`R2`) by `BRM` | 100% blocked | `≥ +1.78 m` vert, `≥ +1.47°` ang |
| **MV Plausibility & Connectivity** (6.2, 6.3, 6.5, 8.1, 8.3) | `202.29 m ≥ 181.73 m` max centroid | `285.25 m ≥ 181.73 m` max centroid | Connected, `≤5m` ends, `≥0.5m` seg | `+20.56 m` P1, `0.0 m` join, `8.5 m` min seg |
| **Cross-Phase / Building Utility Clearance** (7.5) | `≥ 1.00 m` MV, `≥ 4.00 m` road pave | `≥ 1.00 m` MV, `≥ 4.00 m` road pave | Zero under-building routing | Strictly exterior to all 7 solids |
| **3D Massing, GFA & Floor-to-Floor** (A.1, A.3–A.5) | `H ≤ 9.0 m`, `f2f = 4.5 m`, `GFA = 9,120` | `H ≤ 9.0 m`, `f2f = 4.5 m`, `GFA = 9,180` | `H ≤ 13.8 m`, `f2f ∈ [3.2, 5.5]`, `GFA ≥ 7,200` | Every above-grade `H/s ∈ [3.5, 5.2] m` |

---

### Verification Evidence
1. **Independent Round-Trip STEP/IFC4 Parser & Full 17-Constraint Verifier**: Parsed `submission/model.ifc` directly from disk, validated ISO-10303-21 syntax, `FILE_SCHEMA(('IFC4'))`, exact attribute counts for all `206` entities, `0` dangling references, unique valid IFC Base64 GlobalIds, `IfcProduct.WR1` placements, SI `METRE` units, extracted world-space 3D solids (`0.000%` GFA mismatch vs `DCD_Layout.GrossFloorAreaM2`, exact `HeightM == z_max`, `RET` `z ∈ [-0.3, 0.0]`), parsed `DCD_Networks.json`, and asserted all 17 binding constraints at both Phase 1 standalone and Full Build-Out (including adversarial noise stress test with `IL = 0` on `CTP`/`DH_P2`, still `≤ 42.01 dB(A) ≤ 42.35 dB(A)`). Also verified parser parity against `docs/example.ifc` (`60` entities).
2. **3D Spatial Clash Verification (`dm_check_voxel_clearance`)**: Checked all 7 extruded 3D building solids (including triangulated mesh for rotated `BRM` at `0.5 m` voxel resolution) — `clashCount == 0`, `overlapVoxelCount == 0`, `overlapVolumeM3 == 0` across all 21 pairs (minimum analytical solid-to-solid gap `3.536 m` between `GEN` and `BRM`).
3. **Deliverable Integrity Check (`verify_deliverables`)**: Passed `ALL_OK` on `submission/model.ifc` (`errors: []`, `warnings: []`, `missing_expected: []`), with all temporary scripts cleaned from `/tmp` and all reference workspace files untouched.