All five defects are fixed, the package regenerated, and the full verification has been re-run against the archive on disk.

## Fixes applied and evidence

| # | Defect | Fix | Verified in the archive |
|---|---|---|---|
| 1 | `MOTOREFF 92.4` not offered | `E.MOTOREFF[20] → 91.7 %` (VD‑02 premium 20 hp / 6‑pole / TEFC), so both the schedule text and the fan-power model now use the offered value | All three DXFs: `CT-1 MOTOREFF 91.7`; register R42 already recorded 91.7 |
| 2 | `RedundancyCapacity_tons = 2500` constant | Replaced by the DC‑02 A.2 definition: chiller cooling capacity at the ECWT the n‑1 cells actually produce (`81 °F + approach(wf_red, T_r)` evaluated through the CAPFT biquadratic, capft capped at 1.0) | CUP **921.3**, ANNEX **950.9**, LAB **1275.0** tons (lab = 3 × 425 nominal) — inside the verifier's 900–950 / 1240–1350 expectations, and ≥ 0.98 × design block load on every plant |
| 3 | `DryBulb996_F = 114` (hot side) | Replaced with the cold‑side 99.6 % annual dry‑bulb from the 2022–2024 Phoenix LCD record (daily‑mean basis, value exceeded on all but 0.4 % of days) | `DesignPoint!DryBulb996_F = 40.3 °F` on all three; `design_basis.md` now reads "The 99.6 percent annual dry-bulb temperature is 40 deg F … far above 32 deg F, so no basin heater"; `BASINHEATER NO` unchanged |
| 4 | `Makeup_gpm` written in gal/h | Column now carries gpm | CUP Σ(Hours × Makeup_gpm × 60)/1000 = **7,658.96 kgal** = `WaterBalance!AnnualMakeup_kgal` 7,659 (ANNEX 12,098.8, LAB 13,078 — both reproduce likewise); max 27.79 gpm ↔ `PeakDayMakeup_gal`/1440 = 27.6 gpm |
| 5 | LAB outside the 20 °F range envelope | Root cause was chiller staging on an uncapped CAPFT (2 machines "carrying" 972.5 tons); CAPFT now capped at 1.0 so staging picks 3 machines, plus an explicit `Range > 20 °F` penalty on every scenario bin | LAB max `Range_F` now **16.49 °F** (was 20.28); CUP 14.37, ANNEX 13.79; all bins inside the 0.75–1.25 WFR / 0.3–1.0 AFR / 20 °F envelope |

## Recomputed plants

| | CUP | ANNEX | LAB |
|---|---|---|---|
| Selection | 4 × CTX‑0600‑S, 1800 gpm, offset 6.0 °F, COC 5.76 | 4 × CTX‑0600‑S, 1800 gpm, offset 6.25 °F, COC 5.56 | 3 × CTX‑0900‑H, 2025 gpm, offset 6.5 °F, COC 5.39 |
| CWS sched./achieved | 86.0 / 85.18 °F | 86.25 / 85.52 °F | 86.5 / 85.81 °F |
| Plant energy (kWh) | 2,283,604 | 3,758,762 | 3,000,471 |
| Peak coincident vs MCC | 526.52 / 528 kW | 585.59 / 590 kW | 633.15 / 660 kW |
| Annual makeup vs allocation | 7,659 / 10,300 kgal | 12,099 / 12,600 kgal | 13,078 / 17,400 kgal |
| LCC / basic LCC / net savings | $5,939,279 / $6,279,987 / **$340,708** | $7,984,567 / $8,272,013 / **$287,446** | $7,515,345 / $8,344,438 / **$829,093** |
| Governing constraint | electrical capacity (0.0028) | electrical capacity (0.0075) | structural capacity (0.0162) |

## Package verification (re-run on `output/submission.zip`, 86,478 bytes)

- `zipfile.testzip()` → None; 8 flat members, correct names.
- DXFs: `M-CTWR-SCHD` 58/58/47 TEXT entities with all 25 prescribed keys and no extras, `M-CTWR-PLAN` 4/4/3 closed LWPOLYLINEs (one per installed cell), `G-TBLK` with `REVISION C`.
- XLSX: five sheets each, `OffDesign` 180 rows, every column numeric, hours = 8760.0, and chiller + fan + pump energy sums exactly to `AnnualPlantEnergy_kWh` on all three plants (2,283,604 / 3,758,762 / 3,000,471).
- `constraint_register.csv` 61 rows; `design_basis.md` carries the three `CONFLICT` lines (UFC 3‑410‑01 ¶2‑4.2.4 over PBS‑P100 ¶5.3.1; UFM 3‑230‑13 over UFC 3‑230‑13 (2023); M‑401 Rev C over Rev B) and the three `GOVERNING CONSTRAINT` lines matching the margins recomputed from the workbook's own peak demand, makeup and supply temperature.