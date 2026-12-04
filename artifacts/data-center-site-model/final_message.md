最终交付物已完成并通过验证。

## 交付物

- **`/app/files/frontier__DCBim__p6_002/submission/model.ifc`** — 11,110 字节 / 175 行，IFC4 STEP（`ISO-10303-21;` … `END-ISO-10303-21;`），166 个实体。唯一提交文件。所有临时脚本都保留在 `/tmp/dcbim` 中（`geom.py`、`check.py`、`layout2.py`、`build.py`、`verify.py`）。

## 模型内容

- 1× `IFCPROJECT`（含 `IFCUNITASSIGNMENT` → SI 米/平方米/立方米）、1× `IFCSITE`，聚合到项目下，并在 site 上放置 7× `IFCBUILDING`，每个 building 含 `IFCBUILDINGSTOREY`（DH_P1/DH_P2：2 个 storey，0.0 / 4.5 m，落在实体的 z 范围内；其他：1 个 storey）。
- 每个 footprint = `IFCCARTESIANPOINTLIST2D` → `IFCINDEXEDPOLYCURVE(IFCLINEINDEX)` → `IFCARBITRARYCLOSEDPROFILEDEF(.AREA.)` → `IFCEXTRUDEDAREASOLID`（+Z）→ `IFCSHAPEREPRESENTATION(ctx,'Body','SweptSolid')`。RET 从 −0.3 m 拉伸到 0.0 m。
- 每个 building 的 `DCD_Layout` 属性集：LayoutId、LayoutType、Phase、HeightM、GrossFloorAreaM2（= footprint × storeys）。
- `IfcSite` 上的 `DCD_Networks` 属性集，单个 `json` 属性 = 5 条带 phase 的 network（2 条 road 宽 6 m，3 条 mv_power）+ 带类型的图（9 个节点，8 条边，每条电力边带 `via` 索引）。
- 确定性的 22 字符 GUID，全部唯一；无悬空 `#ref`；引号转义正确。

## 关键定量结果

| 项目 | 值 | 限制 |
|---|---|---|
| 加权成本 `mv + 0.3·road` | **425.79**（mv 315.91，road 366.27） | ≤ 473 |
| Phase-1 加权成本 | **292.96**（mv 191.13，road 339.43） | ≤ 314 |
| 噪声 @R1 / @R2（全建成） | 37.85 / 38.68 dB | ≤ 42.35 |
| 噪声 @R1 / @R2（仅 Phase 1） | 37.27 / 38.66 dB | ≤ 42.35 |
| 噪声，**仅用 berm 屏蔽装置** | 37.85 / 38.83 dB | 稳健 |
| 保留面积 | 1680.0 m² | ≥ 1648.2 |
| 建筑 footprint（不含 berm/基池） | 11 398.8 m² = 12.7 % | ≤ 15.1 %（13 523 m²） |
| DH_P1 / DH_P2 footprint / GFA | 4512.5 / 4545.0 m² → 9025 / 9090 m² | ≥ 4500 / ≥ 7200 |
| DH 长宽比 / 建筑高度 / f2f | ≤2.5，9 m，4.5 m | ≤45 m，≤13.8 m，3.2–5.5 m |

所有硬性冲突为零：道路↔建筑距离 ≥ 4.7 m（DH_P1 6.0，SUB 7.0，GEN 4.7，CTP 14.8，DH_P2 14.0），建筑之间无重叠，所有建筑和道路距 WET1/WET2 ≥ 8 m（MV 跨越湿地，这是允许的），所有建筑后退距离 ≥ 18 m，且 0 条 MV 线段位于不同 phase 的 footprint 下方。GEN→SUB 32.8 m，GEN→CTP 29.5 m，GEN→DH_P2 83.7 m（满足 Schedule B 的 28 m）。GEN/CTP 到 R1/R2 的视线由 6 m 的 `BRM` 遮挡（area 371 m²），在 4.5 dB 和 3.5 dB 的裕量下提供 10 dB 插入损失；即使完全不计 DH_P2 的屏蔽，也仍然通过。

## 验证证据

`python3 /tmp/dcbim/verify.py` 重新解析原始 STEP 文本（独立分词器），重建每个 footprint 和拉伸高度，并重新运行 17 条约束的测试框架 **在提取出的模型上**：`RESULT: OK (0 fails)`，`VERDICT: PASS`，0 个文件/语义问题（1 个项目，IFC4 schema，米单位分配给项目，storey 标高在实体 z 范围内，GFA = area × storeys 至 1%，HeightM = 实体顶面，场景范围合理）。此外还通过原始文本检查实体验证了每个实体的参数数量（arity）和类型，确认没有 ifcopenshell/numpy 依赖。容器中没有后台进程残留。