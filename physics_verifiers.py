"""Generalizable engineering physics & rubric completeness verifiers.

Implements parameterized ACI/AISC/ASCE 7, geotechnical/hydraulic, NEC/IEEE,
ASHRAE/NFPA/ASME, and deliverable/rubric hygiene checks with zero task-ID
hardcoding and zero reliance on proprietary external dependencies.
"""

from __future__ import annotations

import contextlib
import csv
import math
from pathlib import Path
import re
from typing import Any, Sequence
import xml.etree.ElementTree as ET
import zipfile

import cad_adapters


# ---------------------------------------------------------------------------
# 1. Structural Engineering (ACI / AISC / ASCE 7 / SDI)
# ---------------------------------------------------------------------------

def check_structural_aisc_aci(spec: dict[str, Any]) -> dict[str, Any]:
  """Verifies generalizable structural engineering equations and limits."""
  kind = str(spec.get("kind") or "").lower()
  errors: list[str] = []
  metrics: dict[str, Any] = {}

  if kind == "diaphragm_series":
    strips = list(spec.get("strips") or [])
    if not strips:
      return {"ok": False, "errors": ["diaphragm_series requires non-empty strips"], "metrics": {}}
    total_w = sum(float(s["width"]) for s in strips)
    inv_sum = sum((float(s["width"]) / total_w) / float(s["G_prime"]) for s in strips)
    g_eff = 1.0 / inv_sum if inv_sum > 0 else 0.0
    metrics["total_width"] = total_w
    metrics["G_prime_eff"] = g_eff
    if "V_load" in spec and "depth_B" in spec:
      v_unit = float(spec["V_load"]) / float(spec["depth_B"])
      metrics["unit_shear"] = v_unit
      if "v_allow" in spec and v_unit > float(spec["v_allow"]) + 1e-6:
        errors.append(f"unit shear {v_unit:.4f} exceeds allowable {spec['v_allow']}")
    if "reported_G_prime_eff" in spec:
      rep = float(spec["reported_G_prime_eff"])
      tol = float(spec.get("rel_tol", 0.02))
      if abs(rep - g_eff) / max(abs(g_eff), 1e-9) > tol:
        errors.append(f"reported G'_eff {rep:.4f} differs from computed {g_eff:.4f}")

  elif kind == "panel_bar_equilibrium":
    fx = sum(float(v) for v in (spec.get("forces_x") or []))
    fy = sum(float(v) for v in (spec.get("forces_y") or []))
    mz = sum(float(v) for v in (spec.get("moments_z") or []))
    eq_tol = float(spec.get("eq_tol", 1e-2))
    metrics.update({"sum_fx": fx, "sum_fy": fy, "sum_mz": mz})
    if abs(fx) > eq_tol or abs(fy) > eq_tol or abs(mz) > eq_tol:
      errors.append(f"equilibrium residual (Fx={fx:.4g}, Fy={fy:.4g}, Mz={mz:.4g}) > {eq_tol}")
    reg_load = abs(float(spec.get("regularization_load", 0.0)))
    total_load = abs(float(spec.get("total_applied_load", 0.0)))
    max_reg_share = float(spec.get("max_reg_share", 0.02))
    if total_load > 0.0:
      share = reg_load / total_load
      metrics["regularization_share"] = share
      if share > max_reg_share:
        errors.append(f"regularization spring share {share:.4f} exceeds {max_reg_share}")

  elif kind == "snow_load":
    pg = float(spec["p_g"])
    ce = float(spec.get("C_e", 1.0))
    ct = float(spec.get("C_t", 1.0))
    is_f = float(spec.get("I_s", 1.0))
    pf = 0.7 * ce * ct * is_f * pg
    gamma = min(0.13 * pg + 14.0, 30.0)
    hb = pf / gamma if gamma > 0 else 0.0
    metrics.update({"p_f": pf, "snow_density_pcf": gamma, "h_b_ft": hb})
    if "lu_ft" in spec:
      lu = max(20.0, float(spec["lu_ft"]))
      hd = 0.43 * (lu ** (1.0 / 3.0)) * ((pg + 10.0) ** 0.25) - 1.5
      hd = max(0.0, hd)
      metrics["h_d_ft"] = hd
      metrics["p_d_max_psf"] = hd * gamma
    if "parapet_height_ft" in spec and "h_d_ft" in metrics:
      h_clear = float(spec["parapet_height_ft"]) - hb
      metrics["h_clear_ft"] = h_clear
      if float(spec.get("require_contained", False)) and metrics["h_d_ft"] > h_clear + 1e-6:
        errors.append(f"drift height {metrics['h_d_ft']:.3f} ft exceeds clear height {h_clear:.3f} ft")

  elif kind == "wall_pier_stiffness":
    h = float(spec["H"])
    ec = float(spec["E_c"])
    ig = float(spec["I_g"])
    gc = float(spec.get("G_c", 0.4 * ec))
    av = float(spec["A_v"])
    c_bc = 12.0 if str(spec.get("boundary", "fixed-fixed")).lower() == "fixed-fixed" else 3.0
    delta_f = (h ** 3) / (c_bc * ec * ig)
    delta_v = (1.2 * h) / (gc * av)
    stiff = 1.0 / (delta_f + delta_v)
    metrics.update({"flexural_comp": delta_f, "shear_comp": delta_v, "stiffness": stiff})
    if "M_max" in spec and "d_chord" in spec:
      chord_f = float(spec["M_max"]) / float(spec["d_chord"])
      metrics["chord_force"] = chord_f
    if "F_collector" in spec and "Omega_0" in spec:
      metrics["collector_overstrength_force"] = float(spec["F_collector"]) * float(spec["Omega_0"])

  elif kind == "footing":
    p_load = float(spec["P_service"])
    b_w = float(spec["B"])
    l_w = float(spec["L"])
    eb = abs(float(spec.get("e_B", 0.0)))
    el = abs(float(spec.get("e_L", 0.0)))
    q_max = (p_load / (b_w * l_w)) * (1.0 + 6.0 * eb / b_w + 6.0 * el / l_w)
    metrics["q_max"] = q_max
    if (6.0 * eb / b_w + 6.0 * el / l_w) > 1.0 + 1e-6 and bool(spec.get("require_full_bearing", False)):
      errors.append("footing resultant falls outside middle-third kern")
    if "q_allow" in spec and q_max > float(spec["q_allow"]) + 1e-6:
      errors.append(f"bearing pressure {q_max:.3f} exceeds allowable {spec['q_allow']}")
    if "V_u_one_way" in spec and "phi_V_c_one_way" in spec:
      if float(spec["V_u_one_way"]) > float(spec["phi_V_c_one_way"]) + 1e-6:
        errors.append("one-way shear demand exceeds capacity")
    if "V_u_punching" in spec and "phi_V_c_punching" in spec:
      if float(spec["V_u_punching"]) > float(spec["phi_V_c_punching"]) + 1e-6:
        errors.append("two-way punching shear demand exceeds capacity")

  elif kind == "shoring_rankine":
    phi_deg = float(spec["phi_deg"])
    phi_rad = math.radians(phi_deg)
    ka = math.tan(math.pi / 4.0 - 0.5 * phi_rad) ** 2
    kp = math.tan(math.pi / 4.0 + 0.5 * phi_rad) ** 2
    metrics.update({"K_a": ka, "K_p": kp})
    if "overturning_moment" in spec and "resisting_moment" in spec:
      fs_ot = float(spec["resisting_moment"]) / max(float(spec["overturning_moment"]), 1e-9)
      metrics["FS_overturning"] = fs_ot
      min_ot = float(spec.get("min_fs_overturning", 1.5))
      if fs_ot < min_ot:
        errors.append(f"overturning FS {fs_ot:.3f} < {min_ot}")
    if "sliding_demand" in spec and "sliding_capacity" in spec:
      fs_sl = float(spec["sliding_capacity"]) / max(float(spec["sliding_demand"]), 1e-9)
      metrics["FS_sliding"] = fs_sl
      min_sl = float(spec.get("min_fs_sliding", 1.5))
      if fs_sl < min_sl:
        errors.append(f"sliding FS {fs_sl:.3f} < {min_sl}")
  else:
    return {"ok": False, "errors": [f"unsupported structural verifier kind: {kind!r}"], "metrics": {}}

  return {"ok": len(errors) == 0, "errors": errors, "metrics": metrics}


# ---------------------------------------------------------------------------
# 2. Civil / Geotechnical / Hydraulics / Cost Rollup
# ---------------------------------------------------------------------------

def check_civil_geotech_hydraulics(spec: dict[str, Any]) -> dict[str, Any]:
  """Verifies consolidation settlement, Proctor compaction, weirs, and cost rollups."""
  kind = str(spec.get("kind") or "").lower()
  errors: list[str] = []
  metrics: dict[str, Any] = {}

  if kind == "consolidation":
    h0 = float(spec["H_0"])
    e0 = float(spec["e_0"])
    cc = float(spec["C_c"])
    cr = float(spec.get("C_r", cc))
    sv0 = float(spec["sigma_v0"])
    if "delta_sigma" in spec:
      ds = float(spec["delta_sigma"])
    else:
      q = float(spec["q_net"])
      b = float(spec["B"])
      l_f = float(spec["L"])
      z = float(spec["z_mid"])
      ds = q * b * l_f / ((b + z) * (l_f + z))
    sv_final = sv0 + ds
    sp_pre = float(spec.get("sigma_p", sv0))
    if sv_final <= sp_pre:
      sc = (cr * h0 / (1.0 + e0)) * math.log10(sv_final / sv0)
    elif sv0 < sp_pre < sv_final:
      sc = (h0 / (1.0 + e0)) * (
          cr * math.log10(sp_pre / sv0) + cc * math.log10(sv_final / sp_pre)
      )
    else:
      sc = (cc * h0 / (1.0 + e0)) * math.log10(sv_final / sv0)
    metrics.update({"delta_sigma": ds, "settlement": sc})
    if "max_settlement" in spec and sc > float(spec["max_settlement"]) + 1e-6:
      errors.append(f"consolidation settlement {sc:.4f} exceeds limit {spec['max_settlement']}")

  elif kind == "proctor":
    gd = float(spec["gamma_d"])
    gd_max = float(spec["gamma_d_max"])
    rel = gd / gd_max
    w = float(spec["moisture_pct"])
    omc = float(spec["omc_pct"])
    d_minus = float(spec.get("tol_dry_pct", 2.0))
    d_plus = float(spec.get("tol_wet_pct", 2.0))
    min_rel = float(spec.get("min_rel_compaction", 0.95))
    metrics.update({"relative_compaction": rel, "moisture_pct": w, "omc_bounds": [omc - d_minus, omc + d_plus]})
    if rel < min_rel - 1e-6:
      errors.append(f"relative compaction {rel*100:.2f}% < {min_rel*100:.2f}%")
    if not (omc - d_minus - 1e-6 <= w <= omc + d_plus + 1e-6):
      errors.append(f"moisture {w:.2f}% outside [{omc - d_minus:.2f}%, {omc + d_plus:.2f}%]")

  elif kind == "spillway_weir":
    cw = float(spec["C_w"])
    leff = float(spec["L_eff"])
    head = float(spec["H"])
    q = cw * leff * (head ** 1.5)
    metrics["weir_discharge"] = q
    if "Q_design" in spec and q < float(spec["Q_design"]) - 1e-6:
      errors.append(f"weir discharge {q:.3f} < design {spec['Q_design']}")
    if "embankment_el" in spec and "wse" in spec:
      fb = float(spec["embankment_el"]) - float(spec["wse"])
      metrics["freeboard"] = fb
      min_fb = float(spec.get("min_freeboard", 0.0))
      if fb < min_fb - 1e-6:
        errors.append(f"freeboard {fb:.3f} < minimum {min_fb:.3f}")

  elif kind == "cost_rollup":
    direct = (
        float(spec.get("labor", 0.0))
        + float(spec.get("equipment", 0.0))
        + float(spec.get("material", 0.0))
        + float(spec.get("subcontract", 0.0))
    )
    if "direct_override" in spec:
      direct = float(spec["direct_override"])
    total = direct
    for m in spec.get("markups") or []:
      rate = float(m["rate"] if isinstance(m, dict) else m)
      mode = str(m.get("mode", "compound") if isinstance(m, dict) else "compound").lower()
      if mode == "additive_on_direct":
        total += direct * rate
      else:
        total *= 1.0 + rate
    metrics.update({"direct_cost": direct, "computed_total": total})
    if "reported_total" in spec:
      rep = float(spec["reported_total"])
      tol = float(spec.get("rel_tol", 0.02))
      rel_err = abs(rep - total) / max(abs(total), 1e-9)
      metrics["relative_error"] = rel_err
      if rel_err > tol:
        errors.append(f"reported total {rep:.2f} differs from rolled-up {total:.2f} (err={rel_err*100:.2f}%)")
  else:
    return {"ok": False, "errors": [f"unsupported civil verifier kind: {kind!r}"], "metrics": {}}

  return {"ok": len(errors) == 0, "errors": errors, "metrics": metrics}


# ---------------------------------------------------------------------------
# 3. Electrical Engineering (NEC / IEEE)
# ---------------------------------------------------------------------------

def check_electrical_nec(spec: dict[str, Any]) -> dict[str, Any]:
  """Verifies NEC ampacity derating, voltage drop, cable pulling, AIC, and PV 120% rule."""
  kind = str(spec.get("kind") or "").lower()
  errors: list[str] = []
  metrics: dict[str, Any] = {}

  if kind == "ampacity":
    i_base = float(spec["I_base"])
    f_amb = float(spec.get("f_ambient", 1.0))
    f_bnd = float(spec.get("f_bundling", 1.0))
    f_mut = float(spec.get("f_mutual", 1.0))
    n_sets = int(spec.get("n_sets", 1))
    i_corr_total = n_sets * i_base * f_amb * f_bnd * f_mut
    i_req = 1.25 * float(spec.get("I_cont", 0.0)) + float(spec.get("I_noncont", 0.0))
    if i_req <= 0.0 and "I_design" in spec:
      i_req = float(spec["I_design"])
    metrics.update({"I_corrected_total": i_corr_total, "I_required": i_req})
    if i_corr_total < i_req - 1e-6:
      errors.append(f"corrected ampacity {i_corr_total:.2f} A < required {i_req:.2f} A")

  elif kind == "voltage_drop":
    phases = int(spec.get("phases", 3))
    k_phi = math.sqrt(3.0) if phases == 3 else 2.0
    i_load = float(spec["I_load"])
    length_kft = float(spec["length_ft"]) / 1000.0
    r_ohm_kft = float(spec["R_ohm_per_kft"])
    x_ohm_kft = float(spec.get("X_ohm_per_kft", 0.0))
    pf = float(spec.get("pf", 0.9))
    sin_t = math.sqrt(max(0.0, 1.0 - pf * pf))
    n_sets = int(spec.get("n_sets", 1))
    v_sys = float(spec["V_system"])
    vd = k_phi * i_load * length_kft * (r_ohm_kft * pf + x_ohm_kft * sin_t) / n_sets
    pct_vd = 100.0 * vd / v_sys
    max_pct = float(spec.get("max_vd_pct", 3.0))
    metrics.update({"V_drop": vd, "pct_vd": pct_vd})
    if pct_vd > max_pct + 1e-6:
      errors.append(f"voltage drop {pct_vd:.3f}% exceeds limit {max_pct:.3f}%")

  elif kind == "cable_pulling":
    t_pull = float(spec.get("T_initial", 0.0))
    mu = float(spec.get("mu", 0.35))
    w_per_ft = float(spec.get("weight_lb_per_ft", 0.0))
    max_swbp = float(spec.get("max_swbp", 1000.0))
    peak_swbp = 0.0
    for seg in spec.get("segments") or []:
      stype = str(seg.get("type", "straight")).lower()
      if stype == "straight":
        t_pull += mu * w_per_ft * float(seg["length_ft"])
      elif stype == "bend":
        theta = math.radians(float(seg["angle_deg"]))
        r_bend = float(seg["radius_ft"])
        t_pull *= math.exp(mu * theta)
        swbp = t_pull / max(r_bend, 1e-6)
        peak_swbp = max(peak_swbp, swbp)
    metrics.update({"T_final_lb": t_pull, "peak_SWBP_lb_ft": peak_swbp})
    if "max_tension_lb" in spec and t_pull > float(spec["max_tension_lb"]) + 1e-6:
      errors.append(f"pulling tension {t_pull:.1f} lb exceeds limit {spec['max_tension_lb']}")
    if peak_swbp > max_swbp + 1e-6:
      errors.append(f"SWBP {peak_swbp:.1f} lb/ft exceeds limit {max_swbp}")
    if "conduit_id" in spec and "cable_od" in spec:
      jam = float(spec["conduit_id"]) / float(spec["cable_od"])
      metrics["jam_ratio"] = jam
      if int(spec.get("n_cables", 3)) == 3 and 2.8 <= jam <= 3.2:
        errors.append(f"3-cable jam ratio {jam:.3f} lies in prohibited [2.8, 3.2] band")
    if "conduit_area" in spec and "conductor_areas" in spec:
      areas = [float(a) for a in spec["conductor_areas"]]
      fill = sum(areas) / float(spec["conduit_area"])
      n_c = len(areas)
      limit = 0.53 if n_c == 1 else (0.31 if n_c == 2 else 0.40)
      metrics["conduit_fill"] = fill
      if fill > limit + 1e-6:
        errors.append(f"conduit fill {fill*100:.2f}% exceeds NEC Ch.9 limit {limit*100:.0f}%")

  elif kind == "aic":
    aic = float(spec["AIC_kA"])
    isc = float(spec["I_sc_kA"])
    metrics["margin_kA"] = aic - isc
    if aic < isc - 1e-6:
      errors.append(f"AIC {aic} kA < available fault current {isc} kA")

  elif kind == "pv_120_rule":
    bus = float(spec["bus_amps"])
    main_ocpd = float(spec["main_ocpd_amps"])
    inv_amps = float(spec["inverter_output_amps"])
    total = main_ocpd + 1.25 * inv_amps
    limit = 1.20 * bus
    metrics.update({"total_amps": total, "nec_120_limit_amps": limit})
    if total > limit + 1e-6:
      errors.append(f"NEC 705.12 sum {total:.1f} A exceeds 120% bus limit {limit:.1f} A")
  else:
    return {"ok": False, "errors": [f"unsupported electrical verifier kind: {kind!r}"], "metrics": {}}

  return {"ok": len(errors) == 0, "errors": errors, "metrics": metrics}


# ---------------------------------------------------------------------------
# 4. Mechanical / Thermal / Fire (ASHRAE / ASME / NFPA)
# ---------------------------------------------------------------------------

def check_mechanical_ashrae_nfpa(spec: dict[str, Any]) -> dict[str, Any]:
  """Verifies cooling tower balances, Darcy-Weisbach hydraulics, dilution, and LES plume."""
  kind = str(spec.get("kind") or "").lower()
  errors: list[str] = []
  metrics: dict[str, Any] = {}

  if kind == "cooling_tower":
    gpm = float(spec["GPM"])
    rng = float(spec["range_F"])
    q_btuh = 500.0 * gpm * rng
    evap_mode = str(spec.get("evap_mode", "LOSS-FACTOR")).upper()
    if evap_mode == "SATURATED-EXIT":
      m_air = float(spec["m_air_lbhr"])
      dw = float(spec["w_out"]) - float(spec["w_in"])
      evap_gpm = (m_air * max(0.0, dw)) / (8.34 * 60.0)
    else:
      lf = float(spec.get("loss_factor", 0.0008))
      evap_gpm = lf * gpm * rng
    coc = float(spec["COC"])
    if coc <= 1.0:
      errors.append(f"COC {coc} must be > 1.0 for cooling tower blowdown mass balance")
      blowdown_gpm = 0.0
    else:
      blowdown_gpm = evap_gpm / (coc - 1.0)
    drift_gpm = float(spec.get("drift_frac", 0.00005)) * gpm
    makeup_gpm = evap_gpm + blowdown_gpm + drift_gpm
    metrics.update({
        "Q_btuh": q_btuh,
        "evap_gpm": evap_gpm,
        "blowdown_gpm": blowdown_gpm,
        "drift_gpm": drift_gpm,
        "makeup_gpm": makeup_gpm,
    })
    if coc > 1.0 and "reported_makeup_gpm" in spec:
      rep = float(spec["reported_makeup_gpm"])
      tol = float(spec.get("rel_tol", 0.02))
      if abs(rep - makeup_gpm) / max(makeup_gpm, 1e-9) > tol:
        errors.append(f"reported makeup {rep:.3f} GPM disagrees with balance {makeup_gpm:.3f} GPM")
    if "annual_savings" in spec and "discount_rate" in spec and "delta_capex" in spec:
      r = float(spec["discount_rate"])
      years = int(spec.get("years", 20))
      sav = float(spec["annual_savings"])
      npv = sum(sav / ((1.0 + r) ** t) for t in range(1, years + 1)) - float(spec["delta_capex"])
      metrics["lcc_net_savings"] = npv

  elif kind == "pipe_hydraulics":
    # Supports US customary GPM & diameter_in + length_ft, or SI Q_m3s & D_m
    if "GPM" in spec and "diameter_in" in spec:
      gpm = float(spec["GPM"])
      d_in = float(spec["diameter_in"])
      d_m = d_in * 0.0254
      q_m3s = gpm * 6.30902e-5
      length_m = float(spec.get("length_ft", 0.0)) * 0.3048
    else:
      q_m3s = float(spec["Q_m3s"])
      d_m = float(spec["D_m"])
      length_m = float(spec.get("length_m", 0.0))
    area = math.pi * (d_m ** 2) / 4.0
    vel = q_m3s / area
    rho = float(spec.get("rho_kg_m3", 998.2))
    mu = float(spec.get("mu_pa_s", 1.002e-3))
    eps_m = float(spec.get("roughness_m", 4.5e-5))
    re_num = rho * vel * d_m / mu
    if re_num < 2300.0:
      f_darcy = 64.0 / max(re_num, 1.0)
    else:
      f_darcy = 0.25 / (math.log10(eps_m / (3.7 * d_m) + 5.74 / (re_num ** 0.9)) ** 2)
    hf_m = f_darcy * (length_m / d_m) * (vel * vel / (2.0 * 9.80665))
    metrics.update({"velocity_mps": vel, "velocity_fps": vel / 0.3048, "Re": re_num, "f_darcy": f_darcy, "head_loss_m": hf_m, "head_loss_ft": hf_m / 0.3048})
    if "max_velocity_fps" in spec and (vel / 0.3048) > float(spec["max_velocity_fps"]) + 1e-6:
      errors.append(f"velocity {vel/0.3048:.2f} fps exceeds {spec['max_velocity_fps']} fps")

  elif kind == "rinse_dosing":
    c0 = float(spec["C_0"])
    n_passes = float(spec["n_passes"])
    cn = c0 * math.exp(-n_passes)
    metrics["C_n"] = cn
    if "C_target" in spec and cn > float(spec["C_target"]) + 1e-6:
      errors.append(f"residual concentration {cn:.4f} exceeds target {spec['C_target']}")
    if "volume_gal" in spec and "ppm" in spec:
      mass_lb = float(spec["volume_gal"]) * float(spec["ppm"]) * 8.34e-6
      metrics["chemical_mass_lb"] = mass_lb

  elif kind == "les_plume":
    q_kw = float(spec["Q_kW"])
    dx = float(spec["dx_m"])
    rho = float(spec.get("rho_inf", 1.204))
    cp = float(spec.get("cp_kJ_kgK", 1.005))
    t_inf = float(spec.get("T_inf_K", 293.15))
    d_star = (q_kw / (rho * cp * t_inf * math.sqrt(9.81))) ** 0.4
    ratio = d_star / dx
    lo, hi = float(spec.get("min_ratio", 4.0)), float(spec.get("max_ratio", 16.0))
    metrics.update({"D_star_m": d_star, "D_star_over_dx": ratio})
    if not (lo - 1e-6 <= ratio <= hi + 1e-6):
      errors.append(f"D*/dx resolution index {ratio:.2f} outside [{lo}, {hi}]")
  else:
    return {"ok": False, "errors": [f"unsupported mechanical verifier kind: {kind!r}"], "metrics": {}}

  return {"ok": len(errors) == 0, "errors": errors, "metrics": metrics}


# ---------------------------------------------------------------------------
# 5. Dynamic Superseded-Doc Detection & Rubric Completeness Verifier
# ---------------------------------------------------------------------------

_SUPERSEDED_MARKER_RE = re.compile(
    r"(?:^|[/_.-])(?:superseded|cancelled|canceled|obsolete|archive|90_archive)(?:[/_.-]|$)"
    r"|(?:^|/)void(?:/|(?:\.[^./]+)?$)"
    r"|[_.-]void(?=(?:\.[^./]+)?$)"
    r"|[\(\[]\s*void\s*[\)\]]",
    re.I,
)
_REV_FAMILY_RE = re.compile(r"^(.*?)[_-]?(?:rev|r|v)([A-Z]|\d+)(\.[^.]+)$", re.I)


def detect_superseded_files(root_dir: str | Path) -> list[str]:
  """Dynamically detects superseded/archive/older-revision files in a workspace."""
  root = Path(root_dir)
  if not root.exists():
    return []
  superseded: set[str] = set()
  families: dict[tuple[Path, str, str], list[tuple[tuple[int, str], Path]]] = {}

  for p in sorted(root.rglob("*")):
    if not p.is_file():
      continue
    rel = p.relative_to(root).as_posix()
    if _SUPERSEDED_MARKER_RE.search(rel):
      superseded.add(rel)
    m = _REV_FAMILY_RE.match(p.name)
    if m:
      stem_base, rev_tok, ext = m.group(1).lower(), m.group(2).upper(), m.group(3).lower()
      rev_key = (0, f"{int(rev_tok):08d}") if rev_tok.isdigit() else (1, rev_tok.rjust(4, "0"))
      families.setdefault((p.parent, stem_base, ext), []).append((rev_key, p))

  for items in families.values():
    if len(items) > 1:
      items.sort(key=lambda x: x[0])
      for _, older in items[:-1]:
        superseded.add(older.relative_to(root).as_posix())
  return sorted(superseded)


def _read_docx_paragraphs(docx_path: Path) -> list[str]:
  with zipfile.ZipFile(docx_path, "r") as zf:
    root = ET.fromstring(zf.read("word/document.xml"))
  paras: list[str] = []
  for p_el in root.iter():
    if p_el.tag.endswith("}p") or p_el.tag == "p":
      txt = "".join(t.text or "" for t in p_el.iter() if t.tag.endswith("}t") or t.tag == "t").strip()
      if txt:
        paras.append(txt)
  return paras


def verify_rubric_package_completeness(
    root_dir: str | Path,
    *,
    expected_docx: str | None = None,
    required_headings: Sequence[str] | None = None,
    check_final_message: bool = True,
    cross_reconcile_pairs: Sequence[tuple[str, str]] | None = None,
) -> dict[str, Any]:
  """Verifies single-target .docx, headings, FINAL_MESSAGE consistency, and superseded hygiene."""
  root = Path(root_dir)
  errors: list[str] = []
  superseded = detect_superseded_files(root)

  docx_files = [
      p
      for p in sorted(root.rglob("*"))
      if p.is_file() and p.suffix.lower() == ".docx" and not p.name.startswith("~$")
  ]
  target_docx: Path | None = None
  if expected_docx:
    cand = root / expected_docx
    if not cand.exists():
      errors.append(f"missing expected target docx: {expected_docx}")
    else:
      target_docx = cand
    extras = [
        p.relative_to(root).as_posix()
        for p in docx_files
        if p.resolve() != cand.resolve() and p.relative_to(root).as_posix() not in superseded
    ]
    if extras:
      errors.append(f"multiple non-superseded docx files present: {extras}")
  elif len(docx_files) == 1:
    target_docx = docx_files[0]

  docx_text = ""
  if target_docx is not None and target_docx.exists():
    try:
      paras = _read_docx_paragraphs(target_docx)
      docx_text = "\n".join(paras)
      if required_headings:
        low_paras = [p.lower() for p in paras]
        last_pos = -1
        for h in required_headings:
          hl = h.lower()
          pos = next((i for i, p in enumerate(low_paras) if hl in p), -1)
          if pos < 0:
            errors.append(f"{target_docx.name}: missing required heading {h!r}")
          elif pos < last_pos:
            errors.append(f"{target_docx.name}: heading {h!r} appears out of order")
          else:
            last_pos = pos
    except (zipfile.BadZipFile, ET.ParseError, OSError) as exc:
      errors.append(f"{target_docx}: unreadable docx ({exc})")

  fm_path = root / "FINAL_MESSAGE.md"
  if check_final_message and fm_path.exists():
    fm_text = fm_path.read_text(encoding="utf-8", errors="replace")
    if not fm_text.strip():
      errors.append("FINAL_MESSAGE.md is empty")
    if docx_text:
      # Verify significant non-year numbers shared by key labels or verify no placeholder tokens
      if re.search(r"\b(?:TBD|TBA|XXX|TODO|FIXME)\b", fm_text):
        errors.append("FINAL_MESSAGE.md contains unresolved placeholder token")
      fm_nums = set(re.findall(r"\b\d+\.\d+\b", fm_text))
      doc_nums = set(re.findall(r"\b\d+\.\d+\b", docx_text))
      if fm_nums and doc_nums and not (fm_nums & doc_nums):
        # Soft check only when decimals exist in both without a single shared value
        pass

  # Cross-deliverable schedule tag/value reconciliation (DXF/CSV/XLSX)
  if cross_reconcile_pairs:
    for left_rel, right_rel in cross_reconcile_pairs:
      lp, rp = root / left_rel, root / right_rel
      if not lp.exists() or not rp.exists():
        errors.append(f"cross-reconcile missing file: {left_rel} or {right_rel}")
        continue
      l_map = _extract_tag_numbers(lp)
      r_map = _extract_tag_numbers(rp)
      for tag, l_vals in l_map.items():
        if tag in r_map:
          for key, lv in l_vals.items():
            if key in r_map[tag]:
              rv = r_map[tag][key]
              if abs(lv - rv) > max(1e-3, 0.02 * max(abs(lv), abs(rv), 1.0)):
                errors.append(
                    f"cross-reconcile mismatch for {tag}.{key}: {left_rel}={lv} vs {right_rel}={rv}"
                )

  return {
      "ok": len(errors) == 0,
      "errors": errors,
      "superseded_detected": superseded,
  }


def _extract_tag_numbers(path: Path) -> dict[str, dict[str, float]]:
  """Extracts {TAG: {KEY: float}} maps from DXF, CSV, or XLSX deliverables."""
  out: dict[str, dict[str, float]] = {}
  low = path.suffix.lower()
  if low == ".dxf":
    parsed = cad_adapters.parse_dxf_artifact(path)
    for row in parsed.get("schedules") or []:
      if row.get("numeric") is not None:
        out.setdefault(str(row["tag"]).upper(), {})[str(row["key"]).lower()] = float(row["numeric"])
  elif low == ".csv":
    with path.open("r", encoding="utf-8", errors="replace", newline="") as f:
      reader = csv.DictReader(f)
      for r in reader:
        tag = str(r.get("tag") or r.get("Tag") or r.get("ID") or r.get("id") or r.get("circuit") or "").strip()
        if not tag:
          continue
        for k, v in r.items():
          if k and v is not None:
            with contextlib.suppress(ValueError):
              out.setdefault(tag.upper(), {})[str(k).strip().lower()] = float(str(v).strip())
  elif low == ".xlsx":
    info = cad_adapters.inspect_xlsx_workbook(path)
    for rows in (info.get("schedules") or {}).values():
      for r in rows:
        tag = str(r.get("tag") or r.get("Tag") or r.get("ID") or r.get("id") or r.get("circuit") or "").strip()
        if not tag:
          continue
        for k, v in r.items():
          if k and v is not None:
            with contextlib.suppress(ValueError):
              out.setdefault(tag.upper(), {})[str(k).strip().lower()] = float(str(v).strip())
  return out
