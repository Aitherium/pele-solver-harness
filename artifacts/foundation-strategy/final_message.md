All three citation and superseded-document gaps have been resolved and `/filesystem/dc_structural__foundation_strategy__blind/output/submission.zip` (`47,131 bytes`, exact 6 root files) has been rebuilt and re-verified.

### Summary of Fixes Applied

1. **Corrected `UFC 3-220-20` Shallow-Foundation Settlement Citation (`REQ-029` and `design_basis.md`)**:
   - Updated `constraint_register.xlsx` (`CONSTRAINT REGISTER` row 30, `REQ-029`) from `Ch. 5, Sec. 5-4` to **`Sec. 5-2.4.1`** (*Settlement Considerations*, doc p. 279 / PDF p. 317), explicitly documenting in `requirement` and `resolution` that `Sec. 5-4` (`5-4.5` combined/mat modulus-of-subgrade-reaction method) is excluded/set aside per `RFI-019`.
   - Updated `design_basis.md` Sections 1.1 and 2.2 to cite `UFC 3-220-20` **`Sec. 5-2.4.1`** for shallow-foundation settlement considerations and explicitly note `Sec. 5-4` (`5-4.5`) is set aside per `RFI-019`.

2. **Corrected `UFC 3-220-20` Chapter 5 Bearing-Pressure & Eccentricity Section Citations (`REQ-017`, `REQ-016`, `REQ-046`, and `design_basis.md`)**:
   - Updated `constraint_register.xlsx` row 18 (`REQ-017`) from `Sec. 5-1.2, Eq. 5-3` to **`Sec. 5-2.2, Eq. 5-2, Eq. 5-3`** (*Gross and Net Bearing Pressure*, doc pp. 275–276).
   - Updated row 17 (`REQ-016`) to **`Sec. 5-2.4, Eq. 5-14; Sec. 5-3.1.2, Eq. 5-15; Sec. 5-3, Tables 5-2, 5-5, 5-6, 5-8`** (matching *Allowable Bearing Pressure* doc p. 279 and *Bearing Capacity Theory* doc p. 288).
   - Aligned row 47 (`REQ-046`) to **`Sec. 4-5.1.2; Sec. 5-2.3, Eq. 5-5`** and harmonized all corresponding citations in `design_basis.md` Sections 1.1 and 2.1.

3. **Replaced Live `DSI-9712D` Citation with Live 1981–2010 Station Inventory and Marked `DSI-9712D` as `SET_ASIDE` (`REQ-009`, `REQ-089`, and `design_basis.md`)**:
   - Replaced `constraint_register.xlsx` row 10 (`REQ-009`, `SOFT`) with the live 1981–2010 companion file **`NOAA_NCEI_AFI_station_inventory.txt`** (`Line 4252 (Station USC00444909)`, verifying `LINCOLN, VA`, `39.0878, -77.6928`, elev. `152.4 m`, matching `556 °F-days` in `NOAA_NCEI_AFI_1981-2010_rtp_tavg_afzndx.txt`).
   - Added row 90 (`REQ-089`, `kind = SET_ASIDE`) explicitly recording **`NOAA NCEI AFI Dataset Documentation (DSI-9712D)`** with `resolution = "Set aside — superseded 1951-1980 product documentation (DSI-9712D); live 1981-2010 station inventory and normals govern"` alongside `REQ-088` (covering both `NOAA_NCEI_AFI_return_periods_1951-1980.xls` and `NOAA_NCEI_Air_Freezing_Index_return_periods.pdf`), bringing the register to **`92` substantive rows** (`81` live + `11` set-aside, $\le 96$).
   - Updated `design_basis.md` (`rejected_criteria` JSON array, Section 1.1, and Section 1.2 item 6) so `DSI-9712D` is explicitly listed with the superseded 1951–1980 product and `NOAA_NCEI_AFI_station_inventory.txt` is cited with the live 1981–2010 normals.

---

### Verification Results

- **Deliverable & Archive Integrity (`verify_deliverables`)**: `ok: true`, `errors: []`, `missing_expected: []` on `dc_structural__foundation_strategy__blind/output/submission.zip` (exact 6 root files, `47,131 bytes`, stored numeric values in `foundation_schedule.xlsx` and `constraint_register.xlsx` verified readable via `openpyxl(..., data_only=True)`).
- **Independent End-to-End Audit (`/tmp/independent_audit.py`)**: **`0 ERRORS, 0 WARNINGS`**:
  - **Optimal Campus Cost**: **`$354,733.15`** (`$274,733.15` direct pads + `$80,000.00` mobilisation for `2` rigs serving `CR-P1`, `CR-P2`, `CR-P4`, `CR-P6`; `CR-P3` and `CR-P5` on `SPREAD`).
  - **Physics Compliance (`G = 1`)**: All 36 foundations verified (`q_allow / method` in `[0.7802, 1.0000]`, max settlement `0.9828 / 0.9914 in <= 1.000 in`, max angular distortion `0.001941 / 0.001947 <= 0.002000`, `Ra` in `[0.3397, 0.4512]`, `qg <= 17,896.5 psf <= 18,000 psf`, Stratum II penetration `+0.40` to `+5.50 ft`, `W1` sliding `2.60–2.86 >= 2.0`, eccentricity `6.73–7.32 in <= min(B/6, L/6)`, uplift `2.94–3.15 >= 2.0`).
  - **Register & Cross-Document Audit**: Confirmed `REQ-009`, `REQ-016`, `REQ-017`, `REQ-029`, `REQ-046`, `REQ-088`, and `REQ-089` directly from the archived workbook and verified zero legacy/erroneous citations and zero $\ge 16$-word verbatim overlaps across `design_basis.md` and `foundation_feasibility_matrix.md`.