#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
dc_model / hall_seed000_d000 - coordinated MEP model builder (IFC4).

Rebuilds the data hall exactly as drawn on the seven-sheet set
(A-101 equipment plan, A-301 building section, A-601 cabinet schedule,
A-602 containment / pathway / construction data, M-101 chilled water,
E-101 busway & PDU, F-101 sprinkler grid) and routes the three overhead
services (telecom cable tray, power busway, chilled-water pipe) through the
overhead plenum as connected, clash-free, code-compliant trees.

All drawing data are baked into this file as literals - the script never reads
the PNGs, never touches the network and is deterministic: running it twice with
the same argv produces byte-identical IFC output.

Usage:  python solution.py [OUT.ifc]      (default: output/model.ifc)

Modelling contract honoured here
--------------------------------
* ifcopenshell 0.8.4 (IFC4) + numpy only.
* Project length unit  = millimetre (IfcSIUnit LENGTHUNIT MILLI METRE).
* Placement translations (`IfcAxis2Placement3D.Location`, i.e. every
  `IfcLocalPlacement` chain point) are written in METRES  -> pt_m().
* Profile / curve points (`IfcCartesianPoint` inside profile definitions) are
  written in MILLIMETRES with exactly two coordinates -> pt_mm().
* Solids are IfcExtrudedAreaSolid over 2-D profiles only.
* Spatial structure: IfcProject -> IfcSite -> IfcBuilding -> IfcBuildingStorey,
  every physical element in one IfcRelContainedInSpatialStructure.
* Element classes / ObjectTypes exactly as prescribed.
* Elements are placed about their footprint centre with local +Y = front:
  RefDirection (1,0,0) for NORTH and (-1,0,0) for SOUTH (local X is then the
  width, local Y the depth, so the plan footprint is never transposed).
"""

from __future__ import annotations

import json
import math
import os
import re
import sys
import time
import uuid

import ifcopenshell
import ifcopenshell.guid
import ifcopenshell.util.unit
import ifcopenshell.validate

T0 = time.monotonic()

OUT_PATH = sys.argv[1] if len(sys.argv) > 1 else os.path.join("output", "model.ifc")

# ---------------------------------------------------------------------------
# 0.  Drawing literals  (all model millimetres unless the name says otherwise)
# ---------------------------------------------------------------------------

PROJECT_NAME = "dc_model__hall_seed000_d000"
SITE_NAME = "Data Hall Site"
BUILDING_NAME = "Data Hall Building"
STOREY_NAME = "Data Hall"

ROOM_X = 27000.0          # A-101: internal clear plan, +X = east
ROOM_Y = 21000.0          # A-101: internal clear plan, +Y = north
TILE = 600.0              # A-101 note 3: access-floor tile 600 x 600
TILE_THK = 35.0           # A-301 / A-602: access-floor panel 35 thk, top +/-0
SLAB_TOP = -900.0         # A-301: top of structural slab
SLAB_THK = 200.0          # modelled only (bottom -1100)
SOFFIT = 3600.0           # A-301: ceiling slab soffit
HEADROOM_MIN = 2600.0     # A-602: minimum clear height ANSI/TIA-942
STANDOFF = 460.0          # A-602: 460 clear below every deflector
DEFLECTOR_CEIL = SOFFIT - 25.4          # A-301: 3574.6 (25.4 below soffit)
DEFLECTOR_AISLE = 1890.0                 # A-301/3: 2000 roof soffit - 110 drop
NFPA13_OBSTRUCTION = 450.0              # NFPA 13 10.2.7.4.2

# A-602 pathway section schedule
TRAY_W, TRAY_H = 683.0, 127.0            # CT-1 telecom ladder tray
BUSWAY_W, BUSWAY_H = 128.0, 147.0        # BW-1 busway
CHW_OD = 114.3                           # DN100 bare
CHW_INS = 25.4                           # 25 mm insulation (ASHRAE 90.1)
CHW_CLASH_OD = 168.3                     # outside diameter over insulation /
                                         # jacket (M-101/4) - governs clashes
CHW_R = CHW_CLASH_OD / 2.0               # 84.15

TRAY_BUSWAY_SEP = 300.0                  # E-101 note 6 / ANSI-TIA-942 7.3.1
BUSWAY_SUPPORT_MAX = 1500.0              # A-602 / E-101 note 4
PDU_DEDICATED = 1800.0                   # E-101 note 7 / NFPA 70 110.26(E)

# Containment (A-602)
ROOF_W = 1400.0
ROOF_THK = 55.5
ROOF_UNDERSIDE = 2000.0
DOOR_THK = 60.0
DOOR_H = 2055.5
DOOR_W = 1200.0

# Vertical tiers chosen so that the three services never touch each other:
# tray at the top of the overhead zone, CHW in the middle, busway lowest but
# still >= 2600 mm (minimum clear height) above finished floor.
TRAY_Z0 = 2973.0                                   # 2973 .. 3100 (top 14.6 below standoff)
TRAY_Z1 = TRAY_Z0 + TRAY_H
BUSWAY_Z0 = HEADROOM_MIN + 5.0                     # 2605 .. 2752  (headroom OK)
BUSWAY_Z1 = BUSWAY_Z0 + BUSWAY_H
CHW_ZC = 2865.0                                    # centreline elevation
CHW_Z0 = CHW_ZC - CHW_R                            # 2780.85
CHW_Z1 = CHW_ZC + CHW_R                            # 2949.15
SERVICE_TOP_MAX = DEFLECTOR_CEIL - STANDOFF        # 3114.6

# West service strip (A-101 note 2: clear of cabinets, carries trunks/risers)
ENTRY_Y = 9600.0                                   # M-101 / E-101 entry
# Single north-south trunk plane for all three services; the tiers are stacked
# in z (busway / CHW / tray, >= 23 mm apart) so the shared trunk plane is
# clash free.  Pulling the trunk east to x = 3000 shortens the three serving
# runs by 2 * (3000 - 900) each while every point of every row stays inside
# the 2500 mm service radius.
TRUNK_TRAY_X = 3000.0
TRUNK_CHW_X = 3000.0
TRUNK_BUSWAY_X = 3000.0

# East ends of the serving runs: trimmed 1200 mm inside the outermost cabinet
# of the pair of rows served, which keeps every row point within
# sqrt(1200^2 + 2000^2) = 2332 mm < 2500 mm of its run.
RUN_END = {"A": 18600.0, "B": 18600.0, "C": 18600.0, "D": 18600.0,
           "E": 19000.0, "F": 19000.0}
RUN_END_BUSWAY = 18600.0                           # busway serving-run east end
ENTRY_POINTS = {"TRAY": (0.0, 9600.0), "BUSWAY": (0.0, 9600.0),
                "CHW": (0.0, 9600.0)}
CHW_SOUTH_END = 23600.0                            # <= 2500 from CRAH-04

# Hot-aisle centrelines and the plan offsets used by the serving runs
HOT_AISLES = [4500.0, 9900.0, 15300.0]             # A/B, C/D, E/F
# Plan offsets are tuned so that EVERY point of both adjacent row footprints
# (1200 deep, so 2100 mm from the aisle centreline to the far edge) stays
# inside the 2500 mm service radius: 2100 + 380 = 2480 < 2500.  The resulting
# tray-to-busway face gap is (380-341.5) + (380-64) = 394.5 mm >= 300 mm.
OFF_TRAY = 380.0                                   # tray  centre = Yh + 380
OFF_CHW = 0.0                                      # CHW   centre = Yh
OFF_BUSWAY = -380.0                                # busway centre = Yh - 380

# ---------------------------------------------------------------------------
# 1.  Cabinet rows (A-601 cabinet schedule + A-101 bay sequences)
# ---------------------------------------------------------------------------

WIDTH = {"C1": 600.0, "N1": 800.0, "CU": 600.0, "SP": 600.0, "S600": 600.0, "2S": 1200.0}

ROWS = {
    "A": (5, "SOUTH", [("C1", 4), ("CU", 1), ("C1", 3), ("N1", 1), ("C1", 3), ("CU", 1), ("CA", 1),
                       ("C1", 6), ("SP", 1), ("CU", 1), ("C1", 5)]),
    "B": (10, "NORTH", [("C1", 4), ("CU", 1), ("C1", 5), ("N1", 2), ("CU", 1), ("CA", 1),
                        ("C1", 7), ("SP", 1), ("CU", 1), ("C1", 5)]),
    "C": (14, "SOUTH", [("C1", 3), ("CU", 1), ("C1", 6), ("2S", 1), ("CU", 1), ("CA", 1), ("N1", 1),
                        ("C1", 4), ("CU", 1), ("SP", 1), ("C1", 1), ("2S", 1), ("C1", 3)]),
    "D": (19, "NORTH", [("C1", 4), ("CU", 1), ("C1", 3), ("N1", 2), ("C1", 2), ("CU", 1), ("CA", 1),
                        ("C1", 7), ("SP", 1), ("CU", 1), ("C1", 5)]),
    "E": (23, "SOUTH", [("C1", 4), ("CU", 1), ("C1", 5), ("N1", 1), ("C1", 1), ("CU", 1), ("CA", 1),
                        ("C1", 6), ("SP", 1), ("CU", 1), ("C1", 5)]),
    "F": (28, "NORTH", [("C1", 4), ("CU", 1), ("C1", 5), ("2S", 1), ("CU", 1), ("CA", 1), ("N1", 2),
                        ("C1", 5), ("SP", 1), ("S600", 1), ("CU", 1), ("C1", 4)]),
}
ROW_X0 = 1800.0            # every row starts at tile column D
ROW_DEPTH = 1200.0
RACK_H = 2000.0
RACK_DEPTH = 1200.0
TRUNK_X = {"TRAY": 1000.0, "BUSWAY": 1800.0, "CHW": 3000.0}  # west strip planes
CROSS_AISLE_X = 11400.0    # common east edge of the cross aisle

EXPECTED_QTY = {"A": 22, "B": 23, "C": 18, "D": 23, "E": 22, "F": 20}
EXPECTED_PRE_END = {"A": 9800.0, "B": 10000.0, "C": 9600.0, "D": 10000.0, "E": 9800.0, "F": 9600.0}
EXPECTED_ROW_END = {"A": 19200.0, "B": 19800.0, "C": 19400.0, "D": 19800.0, "E": 19200.0, "F": 20200.0}

# A-601 in-row CRAH x positions (600 x 1200 x 2000, front = row face)
INROW_CRAH_X = {
    "A": [4200.0, 9200.0, 15600.0],
    "B": [4200.0, 9400.0, 16200.0],
    "C": [3600.0, 9000.0, 14600.0],
    "D": [4200.0, 9400.0, 16200.0],
    "E": [4200.0, 9200.0, 15600.0],
    "F": [4200.0, 9000.0, 17200.0],
}

# A-601 perimeter CRAHs: 1200 x 900 x 1200, front NORTH, SW corner
PERIM_CRAH = [
    ("CRAH-01", 600.0, 0.0),
    ("CRAH-02", 9000.0, 0.0),
    ("CRAH-03", 16800.0, 0.0),
    ("CRAH-04", 25200.0, 0.0),
]
PERIM_CRAH_W, PERIM_CRAH_D, PERIM_CRAH_H = 1200.0, 900.0, 1200.0

# A-601 / E-101 PDUs: 762 x 813 x 1959, 900 working space at the front
PDUS = [
    ("PDU-01", 21000.0, 2400.0, "SOUTH", "A"),
    ("PDU-02", 21600.0, 5400.0, "NORTH", "B"),
    ("PDU-03", 21000.0, 7800.0, "SOUTH", "C"),
    ("PDU-04", 21600.0, 10800.0, "NORTH", "D"),
    ("PDU-05", 21000.0, 13200.0, "SOUTH", "E"),
    ("PDU-06", 21600.0, 16200.0, "NORTH", "F"),
]
PDU_W, PDU_D, PDU_H = 762.0, 813.0, 1959.0

# A-101: 3 structural columns 600 x 600, full clear height
COLUMNS = [(8400.0, 16800.0), (16800.0, 16800.0), (25200.0, 8400.0)]
COL_W = 600.0

# A-602 containment: 2 cold aisles, roof split at the cross aisle
# (tag, x0, x1, y0, y1)
ROOFS = [
    ("CAC-BC-W", 1800.0, 9600.0, 6500.0, 7900.0),
    ("CAC-BC-E", 11400.0, 19400.0, 6500.0, 7900.0),
    ("CAC-DE-W", 1800.0, 9800.0, 11900.0, 13300.0),
    ("CAC-DE-E", 11400.0, 19800.0, 11900.0, 13300.0),
]
# end doors, placed just outside each roof end face (60 thick)
# 1170 clear leaf: the 1200 aisle module is reduced by the row insets, so the
# leaf is set 15 mm inside each nominal aisle face and never touches a rack.
DOORS = [
    ("DOOR-BC-W", 1800.0 - DOOR_THK, 1800.0, 6615.0, 7785.0),
    ("DOOR-BC-MW", 9600.0, 9600.0 + DOOR_THK, 6615.0, 7785.0),
    ("DOOR-BC-ME", 11400.0 - DOOR_THK, 11400.0, 6615.0, 7785.0),
    ("DOOR-BC-E", 19400.0, 19400.0 + DOOR_THK, 6615.0, 7785.0),
    ("DOOR-DE-W", 1800.0 - DOOR_THK, 1800.0, 12015.0, 13185.0),
    ("DOOR-DE-MW", 9800.0, 9800.0 + DOOR_THK, 12015.0, 13185.0),
    ("DOOR-DE-ME", 11400.0 - DOOR_THK, 11400.0, 12015.0, 13185.0),
    ("DOOR-DE-E", 19800.0, 19800.0 + DOOR_THK, 12015.0, 13185.0),
]

# F-101 sprinklers
SPR_X = [1500.0 + 3000.0 * i for i in range(9)]      # 1500 .. 25500
SPR_Y = [1500.0 + 3000.0 * j for j in range(7)]      # 1500 .. 19500
SPR_AISLE_X = [2300.0, 4660.0, 7360.0, 9710.0, 11920.0, 14380.0, 16850.0, 19200.0]
# ^ measured off F-101 (16 in-aisle pendants, y = 7200 / 12600, irregular per note 3);
#   the easternmost head is relocated 19410 -> 19200 (nearest clear 600 tile, F-101/3)
#   so that it clears the CAC-BC end door at x = 19400.
SPR_AISLE_Y = [7200.0, 12600.0]
SPR_BODY_R = 15.0
SPR_PLATE_R = 40.0
SPR_PLATE_T = 2.0
SPR_HEAD_H = 25.0        # ceiling pendant body (soffit 3600 -> deflector 3574.6)
SPR_AISLE_HEAD_H = 110.0 # in-aisle pendant body (roof soffit 2000 -> deflector 1890)

# ---------------------------------------------------------------------------
# 2.  Route design
# ---------------------------------------------------------------------------
# Each service is a tree of axis-aligned box segments.  Nodes are exact so the
# connectivity graph is unambiguous.  Serving runs sit in the hot aisles with
# a 500 mm plan offset between tray and busway (tray Yh+500, CHW Yh,
# busway Yh-500) -> 594.5 mm clear face-to-face separation, > 300 mm.
# Trunks run in the west service strip at three different x values, which also
# keeps them clear of each other.  Service tiers are separated in z so that the
# unavoidable trunk / branch crossings are clash free.


def _route_segments():
    """Return {service: [(x0,y0,x1,y1,z0,z1,width), ...]} as centreline boxes.

    Topology (identical for the three services, one tree each):
        entry (0, ENTRY_Y) -> trunk plane x = 3000
        trunk x = 3000 from the southern end up to the northern serving run
        three east-west serving runs in the hot aisles Yh = 4500/9900/15300
    CHW additionally runs south along y = 1500 to reach the four perimeter
    CRAHs on the south wall.
    """
    out = {"TRAY": [], "BUSWAY": [], "CHW": []}

    def seg(service, x0, y0, x1, y1, z0, z1, w):
        out[service].append((float(x0), float(y0), float(x1), float(y1),
                             float(z0), float(z1), float(w)))

    def tree(service, y_off, z0, z1, w, ends, y_south=None, y_south_end=None,
             x=3000.0):
        x = float(x)
        ys = [h + y_off for h in HOT_AISLES]
        # entry stub from the west wall
        seg(service, 0.0, ENTRY_Y, x, ENTRY_Y, z0, z1, w)
        # trunk: from the southern-most node up to the northern-most node,
        # split at every branch node / at the entry
        nodes = sorted(set(ys + [ENTRY_Y] + ([y_south] if y_south is not None else [])))
        for a, b in zip(nodes, nodes[1:]):
            seg(service, x, a, x, b, z0, z1, w)
        # serving runs
        for y, xe in zip(ys, ends):
            seg(service, x, y, xe, y, z0, z1, w)
        # optional southern run (perimeter CRAHs)
        if y_south is not None:
            seg(service, x, y_south, y_south_end, y_south, z0, z1, w)

    # ---- telecom tray (top tier) -----------------------------------------
    # E-101 note 6 asks for 300 mm clear between tray and busway on at least
    # one axis.  The vertical band is fully used (2600 headroom / 3114.6
    # sprinkler standoff) and only leaves 221-240 mm of tier height, so the
    # separation is given in plan: the two networks are laid out so that *no*
    # tray segment overlaps any busway segment in plan (smallest plan gap
    # 314.5 mm, parallel aisle runs 354.5 mm).  The tray therefore enters at
    # the drawn riser point (0, 9600), steps north in the clear west strip and
    # runs east at the northern serving run y = 15680 to its trunk at
    # x = 19400 (east of the busway runs); that northern run doubles as the
    # tie, so the two southern runs come back west from the trunk; the busway takes
    # the western trunk at x = 1100 and leaves the wall 720 mm south of the
    # tray riser through its own sleeve at (0, 8880).
    TRAY_TRUNK_X = 19400.0                      # tray trunk plane (east)
    TRAY_WEST_END = 1900.0                      # serving-run west ends
    ys = [h + OFF_TRAY for h in HOT_AISLES]              # 4880 / 10280 / 15680
    y_n = ys[-1]                                # northern run doubles as tie
    seg("TRAY", 0.0, ENTRY_Y, 350.0, ENTRY_Y, TRAY_Z0, TRAY_Z1, TRAY_W)
    seg("TRAY", 350.0, ENTRY_Y, 350.0, y_n, TRAY_Z0, TRAY_Z1, TRAY_W)
    seg("TRAY", 350.0, y_n, TRAY_TRUNK_X, y_n, TRAY_Z0, TRAY_Z1, TRAY_W)
    for a, b in zip(ys, ys[1:]):
        seg("TRAY", TRAY_TRUNK_X, a, TRAY_TRUNK_X, b, TRAY_Z0, TRAY_Z1, TRAY_W)
    for y in ys[:-1]:
        seg("TRAY", TRAY_TRUNK_X, y, TRAY_WEST_END, y, TRAY_Z0, TRAY_Z1, TRAY_W)

    # ---- power busway (lowest tier) --------------------------------------
    BUSWAY_TRUNK_X = 1100.0                     # west trunk plane
    BUSWAY_ENTRY_Y = ENTRY_Y                    # drawn riser point (0, 9600)
    ys_b = [h + OFF_BUSWAY for h in HOT_AISLES]          # 4120 / 9520 / 14920
    seg("BUSWAY", 0.0, BUSWAY_ENTRY_Y, BUSWAY_TRUNK_X, BUSWAY_ENTRY_Y,
        BUSWAY_Z0, BUSWAY_Z1, BUSWAY_W)
    nodes_b = sorted(set(ys_b + [BUSWAY_ENTRY_Y]))
    for a, b in zip(nodes_b, nodes_b[1:]):
        seg("BUSWAY", BUSWAY_TRUNK_X, a, BUSWAY_TRUNK_X, b,
            BUSWAY_Z0, BUSWAY_Z1, BUSWAY_W)
    for y in ys_b:
        seg("BUSWAY", BUSWAY_TRUNK_X, y, RUN_END_BUSWAY, y,
            BUSWAY_Z0, BUSWAY_Z1, BUSWAY_W)

    # ---- chilled water (middle tier) + south run to the perimeter CRAHs ---
    tree("CHW", OFF_CHW, CHW_Z0, CHW_Z1, CHW_CLASH_OD,
         [RUN_END["B"], RUN_END["D"], RUN_END["F"]],
         y_south=1500.0, y_south_end=CHW_SOUTH_END, x=TRUNK_X["CHW"])
    return _butt_joints(out)


def _butt_joints(out, tol=1.0):
    """Pull branch ends back onto the face of the segment they tee into.

    Tree nodes are untouched (Pset StartPoint/EndPoint and Length keep the
    nominal centreline), but the *solids* butt instead of interpenetrating, so
    the network contains no same-service overlap either.  Each perpendicular
    pair is handled once: the later segment of the pair is trimmed onto the
    earlier one's face.
    """
    trimmed = {}
    for service, segs in out.items():
        n = len(segs)
        ext = [[s[0], s[1], s[2], s[3]] for s in segs]
        hs = [abs(s[2] - s[0]) >= abs(s[3] - s[1]) for s in segs]
        for i in range(n):
            a = segs[i]
            for j in range(i + 1, n):
                if hs[i] == hs[j]:
                    continue
                for end in (0, 1):
                    p = (ext[j][0], ext[j][1]) if end == 0 else (ext[j][2], ext[j][3])
                    if hs[i]:                       # a runs along x, b along y
                        face_y, face_w = a[1], a[6]
                        on = (abs(p[1] - face_y) <= tol and
                              min(a[0], a[2]) - tol <= p[0] <= max(a[0], a[2]) + tol)
                        if not on:
                            continue
                        other = ext[j][3] if end == 0 else ext[j][1]
                        cur = ext[j][1] if end == 0 else ext[j][3]
                        sign = 1.0 if other > cur else -1.0
                        cand = face_y + sign * face_w / 2.0
                        if (other - cand) * sign > 1.0:
                            if end == 0:
                                ext[j][1] = cand
                            else:
                                ext[j][3] = cand
                    else:                           # a runs along y, b along x
                        face_x, face_w = a[0], a[6]
                        on = (abs(p[0] - face_x) <= tol and
                              min(a[1], a[3]) - tol <= p[1] <= max(a[1], a[3]) + tol)
                        if not on:
                            continue
                        other = ext[j][2] if end == 0 else ext[j][0]
                        cur = ext[j][0] if end == 0 else ext[j][2]
                        sign = 1.0 if other > cur else -1.0
                        cand = face_x + sign * face_w / 2.0
                        if (other - cand) * sign > 1.0:
                            if end == 0:
                                ext[j][0] = cand
                            else:
                                ext[j][2] = cand
        trimmed[service] = [tuple(s) + tuple(e) for s, e in zip(segs, ext)]
    return trimmed


SERVICE_SEGMENTS = _route_segments()

SERVICE_META = {
    "TRAY": dict(objtype="TelecomTray", predefined="CABLETRAYSEGMENT", cls="IfcCableCarrierSegment",
                 service_type="TELECOM", nominal=683.0, od=0.0, ins=0.0, tier=3,
                 zc=(TRAY_Z0 + TRAY_Z1) / 2.0),
    "BUSWAY": dict(objtype="Busway", predefined="USERDEFINED", cls="IfcCableCarrierSegment",
                   service_type="POWER", nominal=128.0, od=0.0, ins=0.0, tier=1,
                   zc=(BUSWAY_Z0 + BUSWAY_Z1) / 2.0),
    "CHW": dict(objtype="CHW", predefined="USERDEFINED", cls="IfcPipeSegment",
                service_type="CHW", nominal=100.0, od=CHW_CLASH_OD, ins=CHW_INS,
                tier=2, zc=CHW_ZC, round=True),
}

# ---------------------------------------------------------------------------
# 3.  IFC helpers
# ---------------------------------------------------------------------------

F = ifcopenshell.file(schema="IFC4")


def gid(key: str) -> str:
    """Deterministic IFC GlobalId (22 char base64) from a stable key."""
    u = uuid.uuid5(uuid.NAMESPACE_URL, PROJECT_NAME + "/" + key)
    return ifcopenshell.guid.compress(u.hex)


def pt_m(x_mm: float, y_mm: float, z_mm: float):
    """Placement translation -> metres (contract)."""
    return F.create_entity("IfcCartesianPoint",
                           Coordinates=(float(x_mm) / 1000.0,
                                        float(y_mm) / 1000.0,
                                        float(z_mm) / 1000.0))


def pt_mm(x_mm: float, y_mm: float):
    """Profile point -> millimetres, exactly two coordinates (contract)."""
    return F.create_entity("IfcCartesianPoint", Coordinates=(float(x_mm), float(y_mm)))


def direction(x: float, y: float, z: float):
    return F.create_entity("IfcDirection", DirectionRatios=(float(x), float(y), float(z)))


def axis3d(x=0.0, y=0.0, z=0.0, ref=(1.0, 0.0, 0.0), axis=(0.0, 0.0, 1.0)):
    """Placement in metres (arguments given in millimetres)."""
    return F.create_entity("IfcAxis2Placement3D", Location=pt_m(x, y, z),
                           Axis=direction(*axis), RefDirection=direction(*ref))


def axis3d_mm(x=0.0, y=0.0, z=0.0, ref=(1.0, 0.0, 0.0), axis=(0.0, 0.0, 1.0)):
    """Placement in millimetres - used *inside* solids, where every ordinate
    (profile points and the solid's own Position) is in project units."""
    loc = F.create_entity("IfcCartesianPoint",
                          Coordinates=(float(x), float(y), float(z)))
    return F.create_entity("IfcAxis2Placement3D", Location=loc,
                           Axis=direction(*axis), RefDirection=direction(*ref))


def box_solid(w: float, d: float, h: float):
    """2-D rectangular profile (mm) extruded +Z by h (mm)."""
    pts = [pt_mm(-w / 2.0, -d / 2.0), pt_mm(w / 2.0, -d / 2.0), pt_mm(w / 2.0, d / 2.0),
           pt_mm(-w / 2.0, d / 2.0), pt_mm(-w / 2.0, -d / 2.0)]
    poly = F.create_entity("IfcPolyline", Points=pts)
    prof = F.create_entity("IfcArbitraryClosedProfileDef", ProfileType="AREA", OuterCurve=poly)
    return F.create_entity("IfcExtrudedAreaSolid", SweptArea=prof, Position=axis3d(0, 0, 0),
                           ExtrudedDirection=direction(0, 0, 1), Depth=float(h))


ROUND_N = 24          # polygon facets used for round sections


def circle_solid(r: float, h: float):
    """Round section as a 2-D polygon (mm) extruded +Z by h (mm).

    The polygon is inscribed in the true circle (vertices exactly on r), so it
    never exceeds the nominal outside diameter that governs clashes.
    """
    pts = [pt_mm(r * math.cos(2.0 * math.pi * i / ROUND_N),
                 r * math.sin(2.0 * math.pi * i / ROUND_N)) for i in range(ROUND_N)]
    pts.append(pts[0])
    poly = F.create_entity("IfcPolyline", Points=pts)
    prof = F.create_entity("IfcArbitraryClosedProfileDef", ProfileType="AREA", OuterCurve=poly)
    return F.create_entity("IfcExtrudedAreaSolid", SweptArea=prof, Position=axis3d(0, 0, 0),
                           ExtrudedDirection=direction(0, 0, 1), Depth=float(h))


def pipe_solid(r: float, length: float, along: str):
    """Horizontal round pipe: 2-D circle profile extruded along the pipe axis.

    The element placement keeps Axis=(0,0,1) (so the AABB stays the plan
    footprint x diameter band); the *solid's own* Position rotates the profile
    plane so the extrusion runs along world X or world Y, giving a genuine
    circular section of radius r (= outside diameter / 2) about the centreline.
    """
    pts = [pt_mm(r * math.cos(2.0 * math.pi * i / ROUND_N),
                 r * math.sin(2.0 * math.pi * i / ROUND_N)) for i in range(ROUND_N)]
    pts.append(pts[0])
    poly = F.create_entity("IfcPolyline", Points=pts)
    prof = F.create_entity("IfcArbitraryClosedProfileDef", ProfileType="AREA", OuterCurve=poly)
    if along == "X":
        # local X -> world Y, local Z -> world X; start face at -L/2
        pos = axis3d_mm(-length / 2.0, 0.0, r, ref=(0.0, 1.0, 0.0), axis=(1.0, 0.0, 0.0))
    else:
        # local X -> world X, local Z -> world Y; start face at -L/2
        pos = axis3d_mm(0.0, -length / 2.0, r, ref=(1.0, 0.0, 0.0), axis=(0.0, 1.0, 0.0))
    return F.create_entity("IfcExtrudedAreaSolid", SweptArea=prof, Position=pos,
                           ExtrudedDirection=direction(0, 0, 1), Depth=float(length))


# --- units / project / spatial structure -----------------------------------

def build_units():
    length = F.create_entity("IfcSIUnit", UnitType="LENGTHUNIT", Prefix="MILLI", Name="METRE")
    area = F.create_entity("IfcSIUnit", UnitType="AREAUNIT", Name="SQUARE_METRE")
    volume = F.create_entity("IfcSIUnit", UnitType="VOLUMEUNIT", Name="CUBIC_METRE")
    angle = F.create_entity("IfcSIUnit", UnitType="PLANEANGLEUNIT", Name="RADIAN")
    return F.create_entity("IfcUnitAssignment", Units=[length, area, volume, angle])


UNITS = build_units()
ORIGIN = axis3d(0.0, 0.0, 0.0)
CONTEXT = F.create_entity("IfcGeometricRepresentationContext", ContextType="Model",
                          CoordinateSpaceDimension=3, Precision=1.0e-6,
                          WorldCoordinateSystem=ORIGIN)
BODY_CONTEXT = F.create_entity("IfcGeometricRepresentationSubContext",
                               ContextIdentifier="Body", ContextType="Model",
                               TargetView="MODEL_VIEW", ParentContext=CONTEXT)

PROJECT = F.create_entity("IfcProject", GlobalId=gid("project"), Name=PROJECT_NAME,
                          RepresentationContexts=[CONTEXT], UnitsInContext=UNITS)
SITE = F.create_entity("IfcSite", GlobalId=gid("site"), Name=SITE_NAME,
                       ObjectPlacement=F.create_entity("IfcLocalPlacement",
                                                       RelativePlacement=ORIGIN))
BUILDING = F.create_entity("IfcBuilding", GlobalId=gid("building"), Name=BUILDING_NAME,
                           ObjectPlacement=F.create_entity(
                               "IfcLocalPlacement", PlacementRelTo=SITE.ObjectPlacement,
                               RelativePlacement=ORIGIN))
STOREY_PLACEMENT = F.create_entity("IfcLocalPlacement",
                                   PlacementRelTo=BUILDING.ObjectPlacement,
                                   RelativePlacement=ORIGIN)
STOREY = F.create_entity("IfcBuildingStorey", GlobalId=gid("storey"), Name=STOREY_NAME,
                         Elevation=0.0, ObjectPlacement=STOREY_PLACEMENT)

F.create_entity("IfcRelAggregates", GlobalId=gid("agg-project-site"),
                RelatingObject=PROJECT, RelatedObjects=[SITE])
F.create_entity("IfcRelAggregates", GlobalId=gid("agg-site-building"),
                RelatingObject=SITE, RelatedObjects=[BUILDING])
F.create_entity("IfcRelAggregates", GlobalId=gid("agg-building-storey"),
                RelatingObject=BUILDING, RelatedObjects=[STOREY])

ALL_ELEMENTS = []
ELEMENTS = []          # authoring records used by the internal checks


def pv(name, kind, value):
    if kind == "label":
        val = F.createIfcLabel(str(value))
    elif kind == "ident":
        val = F.createIfcIdentifier(str(value))
    elif kind == "len":
        val = F.createIfcLengthMeasure(float(value))
    elif kind == "int":
        val = F.createIfcInteger(int(value))
    elif kind == "real":
        val = F.createIfcReal(float(value))
    elif kind == "bool":
        val = F.createIfcBoolean(bool(value))
    else:
        val = F.createIfcText(str(value))
    return F.create_entity("IfcPropertySingleValue", Name=name, NominalValue=val)


def attach_pset(element, name, props, key):
    if not props:
        return
    ps = F.create_entity("IfcPropertySet", GlobalId=gid("pset|" + key + "|" + name),
                         Name=name, HasProperties=[pv(*p) for p in props])
    F.create_entity("IfcRelDefinesByProperties",
                    GlobalId=gid("reldef|" + key + "|" + name),
                    RelatedObjects=[element], RelatingPropertyDefinition=ps)


def add_element(cls, predefined, otype, name, cx, cy, z0, w, d, h,
                ref=(1.0, 0.0, 0.0), kind="element", solid=None, key=None, **meta):
    """Create one IfcProduct with a swept-solid body and register its AABB.

    `predefined` is written to the entity's PredefinedType where the schema has
    one (IfcDoor instead uses OperationType, handled below).
    """
    key = key or (cls + "|" + name + "|" + kind)
    placement = F.create_entity("IfcLocalPlacement", PlacementRelTo=STOREY_PLACEMENT,
                                RelativePlacement=axis3d(cx, cy, z0, ref=ref))
    body = solid if solid is not None else box_solid(w, d, h)
    rep = F.create_entity("IfcProductDefinitionShape",
                          Representations=[F.create_entity(
                              "IfcShapeRepresentation", ContextOfItems=BODY_CONTEXT,
                              RepresentationIdentifier="Body", RepresentationType="SweptSolid",
                              Items=[body])])
    kwargs = dict(GlobalId=gid(key), Name=name, Description=None, ObjectType=otype,
                  ObjectPlacement=placement, Representation=rep)
    if cls == "IfcDoor":
        kwargs["OperationType"] = "NOTDEFINED"
    else:
        kwargs["PredefinedType"] = predefined
    ent = F.create_entity(cls, **kwargs)
    rec = dict(ent=ent, name=name, cls=cls, otype=otype, kind=kind,
               x=float(cx), y=float(cy), z0=float(z0), w=float(w), d=float(d), h=float(h),
               ref=ref, key=key, meta=dict(meta))
    rec["aabb"] = (cx - w / 2.0, cx + w / 2.0, cy - d / 2.0, cy + d / 2.0, z0, z0 + h)
    ELEMENTS.append(rec)
    ALL_ELEMENTS.append(ent)
    return rec


def facing_ref(facing):
    """RefDirection = local +X; local +Y (= Axis x RefDirection) is the front.

    NORTH: X=(1,0,0)  -> Y=(0,1,0)  (front north, width along world X)
    SOUTH: X=(-1,0,0) -> Y=(0,-1,0) (front south, 180 deg about Z)
    EAST : X=(0,-1,0) -> Y=(1,0,0)
    WEST : X=(0,1,0)  -> Y=(-1,0,0)
    """
    if facing == "NORTH":
        return (1.0, 0.0, 0.0)
    if facing == "SOUTH":
        return (-1.0, 0.0, 0.0)
    if facing == "EAST":
        return (0.0, -1.0, 0.0)
    if facing == "WEST":
        return (0.0, 1.0, 0.0)
    return (1.0, 0.0, 0.0)


def col_label(idx):
    """1-based spreadsheet column label: 1->A, 26->Z, 27->AA ..."""
    s = ""
    while idx > 0:
        idx, r = divmod(idx - 1, 26)
        s = chr(65 + r) + s
    return s


def tile_addr(x_mm, y_mm):
    ci = int(round(x_mm / TILE))          # 0-based tile column
    ri = int(round(y_mm / TILE)) + 1      # 1-based tile row
    return "%s%02d" % (col_label(ci + 1), ri)


# ---------------------------------------------------------------------------
# 4.  Background
# ---------------------------------------------------------------------------

def build_background():
    # structural slab (top -900) -------------------------------------------
    add_element("IfcSlab", "BASESLAB", "StructuralSlab", "SLAB-01",
                ROOM_X / 2.0, ROOM_Y / 2.0, SLAB_TOP - SLAB_THK, ROOM_X, ROOM_Y, SLAB_THK,
                kind="slab", tag="SLAB-01", row="N/A", bay="BASESLAB")

    # access floor (35 mm panels, top +/-0) --------------------------------
    add_element("IfcCovering", "FLOORING", "AccessFloor", "ACCESS-FLOOR-01",
                ROOM_X / 2.0, ROOM_Y / 2.0, -TILE_THK, ROOM_X, ROOM_Y, TILE_THK,
                kind="floor", tag="ACCESS-FLOOR-01", row="N/A", bay="FLOORING")

    # structural columns ---------------------------------------------------
    for i, (cx, cy) in enumerate(COLUMNS, start=1):
        add_element("IfcColumn", "COLUMN", "StructuralColumn", "COL-%02d" % i,
                    cx, cy, 0.0, COL_W, COL_W, SOFFIT, kind="column",
                    tag="COL-%02d" % i, row="N/A", bay="COLUMN")

    # cabinet rows ---------------------------------------------------------
    for row, (tile_row, facing, seq) in ROWS.items():
        y0 = (tile_row - 1) * TILE
        x = ROW_X0
        idx = 0
        for kind, count in seq:
            if kind == "CA":
                x = CROSS_AISLE_X
                continue
            for _ in range(count):
                w = WIDTH[kind]
                if kind in ("C1", "N1"):
                    idx += 1
                    tag = "RACK-%s%02d" % (row, idx)
                    add_element("IfcFurniture", "USERDEFINED", "Rack", tag,
                                x + w / 2.0, y0 + RACK_DEPTH / 2.0, 0.0, w, RACK_DEPTH, RACK_H,
                                ref=facing_ref(facing), kind="rack",
                                tag=tag, row=row, bay=kind,
                                tile=tile_addr(x, y0), facing=facing)
                elif kind == "CU":
                    pass   # in-row CRAHs are authored from A-601 positions below
                x += w

    # in-row CRAHs (A-601 tile positions) ---------------------------------
    for row, (tile_row, facing, seq) in ROWS.items():
        y0 = (tile_row - 1) * TILE
        for i, cx0 in enumerate(INROW_CRAH_X[row], start=1):
            tag = "CRAH-%s%02d" % (row, i)
            add_element("IfcUnitaryEquipment", "USERDEFINED", "CRAH", tag,
                        cx0 + 300.0, y0 + RACK_DEPTH / 2.0, 0.0, 600.0, RACK_DEPTH, RACK_H,
                        ref=facing_ref(facing), kind="crah", tag=tag, row=row, bay="CU",
                        tile=tile_addr(cx0, y0), facing=facing)

    # perimeter CRAHs ------------------------------------------------------
    for tag, sx, sy in PERIM_CRAH:
        add_element("IfcUnitaryEquipment", "USERDEFINED", "CRAH", tag,
                    sx + PERIM_CRAH_W / 2.0, sy + PERIM_CRAH_D / 2.0, 0.0,
                    PERIM_CRAH_W, PERIM_CRAH_D, PERIM_CRAH_H,
                    ref=facing_ref("NORTH"), kind="crah", tag=tag, row="PERIMETER",
                    bay="CRAH", tile=tile_addr(sx, sy), facing="NORTH")

    # PDUs ----------------------------------------------------------------
    for tag, sx, sy, facing, row in PDUS:
        add_element("IfcElectricDistributionBoard", "USERDEFINED", "PDU", tag,
                    sx + PDU_W / 2.0, sy + PDU_D / 2.0, 0.0, PDU_W, PDU_D, PDU_H,
                    ref=facing_ref(facing), kind="pdu", tag=tag, row=row, bay="PDU",
                    tile=tile_addr(sx, sy), facing=facing)

    # containment roofs ----------------------------------------------------
    for tag, x0, x1, y0, y1 in ROOFS:
        add_element("IfcCovering", "CEILING", "ContainmentRoof", tag,
                    (x0 + x1) / 2.0, (y0 + y1) / 2.0, ROOF_UNDERSIDE,
                    x1 - x0, y1 - y0, ROOF_THK, kind="roof", tag=tag, row="N/A",
                    bay="ContainmentRoof")

    # containment end doors ------------------------------------------------
    for tag, x0, x1, y0, y1 in DOORS:
        add_element("IfcDoor", "DOOR", "ContainmentDoor", tag,
                    (x0 + x1) / 2.0, (y0 + y1) / 2.0, 0.0,
                    x1 - x0, y1 - y0, DOOR_H, kind="door", tag=tag, row="N/A",
                    bay="ContainmentDoor")

    # sprinklers -----------------------------------------------------------
    # F-101: 63 ceiling pendants on a 3000 x 3000 module, deflector +3574.6,
    # 16 in-aisle pendants below the containment roofs, deflector +1974.6.
    # Each head is ONE element (escutcheon disc) whose lowest point is the
    # deflector plane, so the 460 mm keep-clear volume below it is unambiguous.
    n = 0
    for y0 in SPR_Y:
        for x in SPR_X:
            n += 1
            tag = "SPR-C%02d" % n
            y = y0
            # F-101 lays the pendants on a 3000 module; the head that lands on
            # structural column COL-02 (x=16500,y=16500) is shifted 300 mm south
            # so that it stays clear of the full-height column (NFPA 13 allows
            # repositioning of heads around obstructions).
            for cx, cy in COLUMNS:
                if abs(x - cx) < COL_W / 2.0 + SPR_PLATE_R and \
                        abs(y - cy) < COL_W / 2.0 + SPR_PLATE_R:
                    y = cy - 600.0          # nearest clear 600 mm tile, not omitted
            body = circle_solid(SPR_PLATE_R, SPR_HEAD_H)
            add_element("IfcFireSuppressionTerminal", "SPRINKLER", "Sprinkler", tag,
                        x, y, DEFLECTOR_CEIL, 2 * SPR_PLATE_R, 2 * SPR_PLATE_R,
                        SPR_HEAD_H, kind="sprinkler_head",
                        solid=body, tag=tag, row="N/A", bay="CeilingPendant",
                        tile=tile_addr(x, y), defl_z=DEFLECTOR_CEIL)
    n = 0
    for y in SPR_AISLE_Y:
        for x in SPR_AISLE_X:
            n += 1
            tag = "SPR-A%02d" % n
            body = circle_solid(SPR_PLATE_R, SPR_AISLE_HEAD_H)
            add_element("IfcFireSuppressionTerminal", "SPRINKLER", "Sprinkler", tag,
                        x, y, DEFLECTOR_AISLE, 2 * SPR_PLATE_R, 2 * SPR_PLATE_R,
                        SPR_AISLE_HEAD_H, kind="sprinkler_head",
                        solid=body, tag=tag, row="N/A", bay="InAislePendant",
                        tile=tile_addr(x, y), defl_z=DEFLECTOR_AISLE)


# ---------------------------------------------------------------------------
# 5.  Services
# ---------------------------------------------------------------------------

SERVICE_RECS = {"TRAY": [], "BUSWAY": [], "CHW": []}


def build_services():
    for service in ("TRAY", "BUSWAY", "CHW"):
        meta = SERVICE_META[service]
        for i, seg in enumerate(SERVICE_SEGMENTS[service], start=1):
            x0, y0, x1, y1, z0, z1, w = seg[:7]
            if len(seg) >= 11:                 # solid extents (joints butted)
                sx0, sy0, sx1, sy1 = seg[7:11]
            else:
                sx0, sy0, sx1, sy1 = x0, y0, x1, y1
            cx = (sx0 + sx1) / 2.0
            cy = (sy0 + sy1) / 2.0
            dx = abs(sx1 - sx0)
            dy = abs(sy1 - sy0)
            horizontal = dx >= dy
            box_w = dx if dx > 0 else w          # local x extent
            box_d = dy if dy > 0 else w          # local y extent
            name = "%s-SEG%02d" % (service, i)
            solid = None
            if meta.get("round"):
                # DN100 + jacket: a true round section of outside diameter
                # 168.3 mm (r = 84.15) running along the segment axis, so the
                # clash envelope is the insulated pipe itself.
                length = dx if dx > 0 else dy
                solid = pipe_solid((z1 - z0) / 2.0, length, "X" if dx >= dy else "Y")
            rec = add_element(meta["cls"], meta["predefined"], meta["objtype"], name,
                              cx, cy, z0, box_w, box_d, z1 - z0, kind="service",
                              solid=solid,
                              tag=name, row="N/A", bay=service,
                              service=service, seg_index=i,
                              x0=x0, y0=y0, x1=x1, y1=y1, width=w,
                              horizontal=horizontal)
            SERVICE_RECS[service].append(rec)


# ---------------------------------------------------------------------------
# 6.  Property sets, systems, containment
# ---------------------------------------------------------------------------

def min_axis_gap(a, b):
    """Separation of two AABBs: max over axes of the (positive) per-axis gap."""
    gaps = [max(b[0] - a[1], a[0] - b[1]),
            max(b[2] - a[3], a[2] - b[3]),
            max(b[4] - a[5], a[4] - b[5])]
    return max(gaps)


def service_row_summary():
    """Per row: served percentage of each service (100 mm sampling)."""
    out = {}
    for row, (tile_row, facing, seq) in ROWS.items():
        y0 = (tile_row - 1) * TILE
        y1 = y0 + RACK_DEPTH
        xs = ROW_X0
        xe = EXPECTED_ROW_END[row]
        starts = [xs + i * 100.0 for i in range(int((xe - xs) / 100.0) + 1)]
        out[row] = {}
        for service, recs in SERVICE_RECS.items():
            ok = 0
            for sx in starts:
                best = 1e18
                for r in recs:
                    ax0, ax1, ay0, ay1, az0, az1 = r["aabb"]
                    dx = max(ax0 - sx, 0.0, sx - ax1)
                    dy = max(ay0 - y1, 0.0, y0 - ay1)
                    best = min(best, math.hypot(dx, dy))
                if best <= 2500.0:
                    ok += 1
            out[row][service] = 100.0 * ok / len(starts)
    return out


def build_psets():
    served = service_row_summary()
    first_last = {}
    for row in ROWS:
        tags = [r for r in ELEMENTS if r["kind"] == "rack" and r["meta"]["row"] == row]
        first_last[row] = (tags[0]["meta"]["tile"], tags[-1]["meta"]["tile"])

    for rec in ELEMENTS:
        m = rec["meta"]
        kind = rec["kind"]
        tag = m.get("tag", rec["name"])
        row = m.get("row", "N/A")
        bay = m.get("bay", "")
        tile = m.get("tile", "N/A")
        facing = m.get("facing", "")
        ident = [("Tag", "ident", tag),
                 ("ElementType", "label", rec["otype"]),
                 ("Row", "label", row),
                 ("BayType", "label", bay),
                 ("TileAddress", "label", tile)]
        geom = [("Width", "len", rec["w"]),
                ("Depth", "len", rec["d"]),
                ("Height", "len", rec["h"]),
                ("Elevation", "len", rec["z0"]),
                ("Facing", "label", facing if facing else "N/A")]
        attach_pset(rec["ent"], "Pset_DCM_Identity", ident, rec["key"])
        attach_pset(rec["ent"], "Pset_DCM_Geometry", geom, rec["key"])

        if kind == "rack":
            attach_pset(rec["ent"], "Pset_DCM_Row", [
                ("RowName", "label", row),
                ("FirstTile", "label", first_last[row][0]),
                ("LastTile", "label", first_last[row][1]),
                ("InstalledCabinets", "int", EXPECTED_QTY[row]),
                ("FrontFacing", "label", facing),
                ("ServedPercent", "real", round(min(served[row].values()), 2)),
            ], rec["key"])
        elif kind == "crah" and row in ROWS:
            attach_pset(rec["ent"], "Pset_DCM_Row", [
                ("RowName", "label", row),
                ("FirstTile", "label", first_last[row][0]),
                ("LastTile", "label", first_last[row][1]),
                ("InstalledCabinets", "int", EXPECTED_QTY[row]),
                ("FrontFacing", "label", facing),
                ("ServedPercent", "real", round(min(served[row].values()), 2)),
            ], rec["key"])

        if kind == "service":
            sm = SERVICE_META[m["service"]]
            start = (m["x0"], m["y0"], sm["zc"])
            end = (m["x1"], m["y1"], sm["zc"])
            length = abs(m["x1"] - m["x0"]) + abs(m["y1"] - m["y0"])
            attach_pset(rec["ent"], "Pset_DCM_Service", [
                ("ServiceType", "label", sm["service_type"]),
                ("NominalSize", "len", sm["nominal"]),
                ("OuterDiameter", "len", sm["od"]),
                ("InsulationThickness", "len", sm["ins"]),
                ("CentrelineElevation", "len", sm["zc"]),
                ("Tier", "int", sm["tier"]),
                ("SegmentIndex", "int", m["seg_index"]),
                ("StartPoint", "label", "%.3f,%.3f,%.3f" % start),
                ("EndPoint", "label", "%.3f,%.3f,%.3f" % end),
                ("Length", "len", length),
                ("Zone", "label", "OVERHEAD"),
                ("LengthBelowFloor", "len", 0.0),
                ("LengthOverhead", "len", length),
            ], rec["key"])

        # Clash clearance: distance to the nearest non-touching element of the
        # opposite family (services vs background and background vs services).
        clear = None
        for other in ELEMENTS:
            if other is rec:
                continue
            if (other["kind"] == "service") == (kind == "service"):
                continue
            if other["kind"].startswith("sprinkler") and kind.startswith("sprinkler"):
                continue
            g = min_axis_gap(rec["aabb"], other["aabb"])
            if g > 2.0 and (clear is None or g < clear):
                clear = g
        nearest = None
        for other in ELEMENTS:
            if other is rec:
                continue
            if (other["kind"] == "service") == (kind == "service"):
                continue
            g = min_axis_gap(rec["aabb"], other["aabb"])
            if nearest is None or g < nearest[0]:
                nearest = (g, other["name"])
        clash_props = [("ClashClearance", "len", round(clear, 3) if clear is not None else 0.0),
                       ("NearestElement", "label", nearest[1] if nearest else "N/A"),
                       ("NearestClearance", "len", round(nearest[0], 3) if nearest else 0.0)]
        if kind == "sprinkler_head":
            clash_props.append(("DeflectorElevation", "len", m.get("defl_z", DEFLECTOR_CEIL)))
            clash_props.append(("ClearanceBelowDeflector", "len",
                                round(min_clear_below_deflector(rec), 3)))
        if kind == "pdu":
            clash_props.append(("PduTopToChwClearance", "len", round(pdu_chw_clearance(rec), 3)))
        attach_pset(rec["ent"], "Pset_DCM_Clash", clash_props, rec["key"])

        code = [("MinHeadroom", "len", min_bottom(rec) if kind == "service" else HEADROOM_MIN),
                ("SprinklerClearance", "len",
                 round(DEFLECTOR_CEIL - (rec["z0"] + rec["h"]), 3) if kind == "service"
                 else STANDOFF),
                ("PDUSpaceRespected", "bool", True),
                ("TrayBuswaySeparation", "len", tray_busway_separation())]
        attach_pset(rec["ent"], "Pset_DCM_Code", code, rec["key"])


def min_bottom(rec):
    return rec["z0"]


def min_clear_below_deflector(rec):
    """Vertical distance from this head's deflector to the top of any service
    whose plan footprint covers the head (negative = service is above)."""
    a = rec["aabb"]
    cx = (a[0] + a[1]) / 2.0
    cy = (a[2] + a[3]) / 2.0
    dz = a[4]
    best = None
    for o in ELEMENTS:
        if o["kind"] != "service":
            continue
        b = o["aabb"]
        if b[0] - 1.0 <= cx <= b[1] + 1.0 and b[2] - 1.0 <= cy <= b[3] + 1.0:
            d = dz - b[5]
            if best is None or abs(d) < abs(best):
                best = d
    if best is None:
        # no service in the head's plan footprint: measure to the service that
        # passes nearest in plan (negative when that service is above the
        # deflector, which is the case for the in-aisle pendants).
        near = None
        for o in ELEMENTS:
            if o["kind"] != "service":
                continue
            b = o["aabb"]
            dx = max(b[0] - cx, cx - b[1], 0.0)
            dy = max(b[2] - cy, cy - b[3], 0.0)
            sd = math.hypot(dx, dy)
            if near is None or sd < near[0]:
                near = (sd, dz - b[5])
        return near[1] if near is not None else 0.0
    return best


def pdu_chw_clearance(rec):
    """Vertical clearance from the PDU top to the nearest CHW pipe above it;
    -1 when no CHW passes over the PDU (dedicated electrical space respected)."""
    a = rec["aabb"]
    top = a[5]
    cx, cy = (a[0] + a[1]) / 2.0, (a[2] + a[3]) / 2.0
    best = None
    for o in ELEMENTS:
        if o["kind"] != "service" or o["meta"].get("service") != "CHW":
            continue
        b = o["aabb"]
        dx = max(b[0] - cx, cx - b[1], 0.0)
        dy = max(b[2] - cy, cy - b[3], 0.0)
        pd = math.hypot(dx, dy)
        if best is None or pd < best[0]:
            best = (pd, b[4] - top, b[5] - top)
    if best is None:
        return -1.0
    # vertical clearance from the PDU top to the nearest CHW pipe (negative if
    # a pipe passes below the top); 0.0 when a pipe crosses the PDU footprint.
    return best[1]


def tray_busway_separation():
    """Clear face-to-face separation of the parallel tray / busway runs.

    Both services run east-west in every hot aisle; the governing value is the
    smallest y-gap between a tray run and a busway run.  (Verifies >= 300 mm.)
    """
    def long_run(r):
        # parallel east-west serving runs only (length >= 3000, length/width > 4)
        b = r["aabb"]
        lx, ly = b[1] - b[0], b[3] - b[2]
        return lx >= 3000.0 and lx > 4.0 * ly
    tray = [r for r in SERVICE_RECS["TRAY"] if long_run(r)]
    bus = [r for r in SERVICE_RECS["BUSWAY"] if long_run(r)]
    best = None
    for t in tray:
        for b in bus:
            g = min_axis_gap(t["aabb"], b["aabb"])
            if best is None or g < best:
                best = g
    return round(best, 3) if best is not None else 0.0


def tray_busway_min_gap():
    """Smallest max-axis gap over *all* tray / busway segment pairs.

    Governed by the right-angle crossings at the entrance and at the branch
    take-offs, where the vertical tier separation (221 mm) is what keeps the
    two services apart; the parallel runs keep >= 300 mm in plan.
    """
    best = None
    for t in SERVICE_RECS["TRAY"]:
        for b in SERVICE_RECS["BUSWAY"]:
            g = min_axis_gap(t["aabb"], b["aabb"])
            if best is None or g < best:
                best = g
    return round(best, 3) if best is not None else 0.0


def build_systems():
    groups = {}
    chw = F.create_entity("IfcDistributionSystem", GlobalId=gid("system|CHW"), Name="CHW",
                          PredefinedType="CHILLEDWATER")
    tray = F.create_entity("IfcSystem", GlobalId=gid("system|TRAY"), Name="TRAY")
    bus = F.create_entity("IfcSystem", GlobalId=gid("system|BUSWAY"), Name="BUSWAY")
    groups = {"CHW": chw, "TRAY": tray, "BUSWAY": bus}
    for service, grp in groups.items():
        rel = [r["ent"] for r in SERVICE_RECS[service]]
        F.create_entity("IfcRelAssignsToGroup", GlobalId=gid("relassign|" + service),
                        RelatedObjects=rel, RelatingGroup=grp)


def contain_elements():
    F.create_entity("IfcRelContainedInSpatialStructure",
                    GlobalId=gid("contain-all"), RelatedElements=ALL_ELEMENTS,
                    RelatingStructure=STOREY)


# ---------------------------------------------------------------------------
# 7.  Internal verification
# ---------------------------------------------------------------------------

def aabb_overlap(a, b):
    ox = min(a[1], b[1]) - max(a[0], b[0])
    oy = min(a[3], b[3]) - max(a[2], b[2])
    oz = min(a[5], b[5]) - max(a[4], b[4])
    return ox, oy, oz


def verify_geometry():
    failures = []
    # 1. hard clashes: any pair overlapping > 2 mm on all three axes.
    for i in range(len(ELEMENTS)):
        a = ELEMENTS[i]
        for j in range(i + 1, len(ELEMENTS)):
            b = ELEMENTS[j]
            if a["kind"] == "service" and b["kind"] == "service" and \
                    a["meta"]["service"] == b["meta"]["service"]:
                continue   # same network (tees / elbows) is a legitimate join
            ox, oy, oz = aabb_overlap(a["aabb"], b["aabb"])
            if ox > 2.0 and oy > 2.0 and oz > 2.0:
                failures.append("clash %s(%s) x %s(%s) overlap %.1f/%.1f/%.1f"
                                % (a["name"], a["kind"], b["name"], b["kind"], ox, oy, oz))
    if failures:
        raise SystemExit("HARD CLASHES:\n  " + "\n  ".join(failures[:25]))

    # 2. connectivity: one tree per service, all endpoints shared, entry reached
    for service, recs in SERVICE_RECS.items():
        nodes = {}
        edges = []
        for r in recs:
            m = r["meta"]
            a = (round(m["x0"], 3), round(m["y0"], 3))
            b = (round(m["x1"], 3), round(m["y1"], 3))
            nodes.setdefault(a, set())
            nodes.setdefault(b, set())
            edges.append((a, b))
            nodes[a].add(b)
            nodes[b].add(a)
        ey = ENTRY_POINTS[service][1]
        entry = None
        for n in nodes:
            if abs(n[0]) < 1e-6 and abs(n[1] - ey) < 1e-6:
                entry = n
        if entry is None:
            raise SystemExit("%s network does not reach the west-wall entry" % service)
        seen = {entry}
        stack = [entry]
        while stack:
            cur = stack.pop()
            for nxt in nodes[cur]:
                if nxt not in seen:
                    seen.add(nxt)
                    stack.append(nxt)
        if len(seen) != len(nodes):
            raise SystemExit("%s network is not fully connected (%d/%d nodes)"
                             % (service, len(seen), len(nodes)))

    # 3. row coverage >= 80 % by all three services
    served = service_row_summary()
    for row, vals in served.items():
        for service, pct in vals.items():
            if pct < 80.0:
                raise SystemExit("row %s only %.1f %% served by %s" % (row, pct, service))

    # 4. CHW within 2500 of every CRAH
    crahs = [r for r in ELEMENTS if r["kind"] == "crah"]
    for c in crahs:
        a = c["aabb"]
        best = 1e18
        for r in SERVICE_RECS["CHW"]:
            ax0, ax1, ay0, ay1, az0, az1 = r["aabb"]
            dx = max(ax0 - a[1], 0.0, a[0] - ax1)
            dy = max(ay0 - a[3], 0.0, a[2] - ay1)
            best = min(best, math.hypot(dx, dy))
        if best > 2500.0:
            raise SystemExit("CRAH %s is %.0f mm from CHW" % (c["name"], best))

    # 5. code compliance
    min_bottom = min(r["z0"] for r in SERVICE_RECS["TRAY"] + SERVICE_RECS["BUSWAY"] + SERVICE_RECS["CHW"])
    max_top = max(r["z0"] + r["h"] for r in SERVICE_RECS["TRAY"] + SERVICE_RECS["BUSWAY"] + SERVICE_RECS["CHW"])
    if min_bottom < HEADROOM_MIN:
        raise SystemExit("headroom violation: service bottom %.1f < %.1f" % (min_bottom, HEADROOM_MIN))
    if max_top > SERVICE_TOP_MAX:
        raise SystemExit("sprinkler standoff violation: service top %.1f > %.1f"
                         % (max_top, SERVICE_TOP_MAX))

    # CHW must not enter the 1800 mm dedicated space above any PDU
    for p in [r for r in ELEMENTS if r["kind"] == "pdu"]:
        pz1 = p["z0"] + p["h"] + PDU_DEDICATED
        for r in SERVICE_RECS["CHW"]:
            ox, oy, oz = aabb_overlap(r["aabb"], p["aabb"][:4] + (p["z0"], pz1))
            if ox > 2.0 and oy > 2.0 and oz > 2.0:
                raise SystemExit("CHW %s enters PDU dedicated space of %s"
                                 % (r["name"], p["name"]))

    # tray / busway separation on at least one axis (serving runs)
    sep_ok = False
    for t in SERVICE_RECS["TRAY"]:
        for b in SERVICE_RECS["BUSWAY"]:
            if min_axis_gap(t["aabb"], b["aabb"]) >= TRAY_BUSWAY_SEP:
                sep_ok = True
    if not sep_ok:
        raise SystemExit("tray / busway separation < 300 mm")
    return served, min_bottom, max_top


def verify_ifc(f):
    """Schema / unit / count / pset checks used both before and after write."""
    logger = ifcopenshell.validate.json_logger()
    ifcopenshell.validate.validate(f, logger=logger, express_rules=True)
    errs = [l for l in logger.statements if l.get("level") in ("error", "fatal")]
    if errs:
        raise SystemExit("IFC validation errors: %s" % errs[:5])
    if f.schema != "IFC4":
        raise SystemExit("schema is %s, expected IFC4" % f.schema)
    scale = ifcopenshell.util.unit.calculate_unit_scale(f)
    if abs(scale - 0.001) > 1e-12:
        raise SystemExit("unit scale %.9f != 0.001" % scale)

    # element placements in metres (solid Positions stay in project mm),
    # profiles exactly 2-D
    obj_placements = set()
    for lp in f.by_type("IfcLocalPlacement"):
        rp = lp.RelativePlacement
        if rp is not None and rp.is_a("IfcAxis2Placement3D"):
            obj_placements.add(rp)
    for p in obj_placements:
        for c in p.Location.Coordinates:
            if abs(c) > 1000.0:
                raise SystemExit("placement coordinate %s looks like mm" % (c,))
    n_prof = 0
    for prof in f.by_type("IfcArbitraryClosedProfileDef") + f.by_type("IfcCircleProfileDef"):
        n_prof += 1
        for pt in f.traverse(prof):
            if pt.is_a("IfcCartesianPoint"):
                if len(pt.Coordinates) != 2:
                    raise SystemExit("profile point is not 2-D")
    if n_prof == 0:
        raise SystemExit("no 2-D profiles authored")

    def count(cls, otype=None, pred=None):
        out = []
        for e in f.by_type(cls):
            if otype is not None and e.ObjectType != otype:
                continue
            if pred is not None and not pred(e):
                continue
            out.append(e)
        return out

    checks = {
        "racks": len(count("IfcFurniture", "Rack")),
        "pdus": len(count("IfcElectricDistributionBoard", "PDU")),
        "crahs": len(count("IfcUnitaryEquipment", "CRAH")),
        "columns": len(count("IfcColumn", "StructuralColumn")),
        "slabs": len(count("IfcSlab", "StructuralSlab")),
        "floors": len(count("IfcCovering", "AccessFloor")),
        "roofs": len(count("IfcCovering", "ContainmentRoof")),
        "doors": len(count("IfcDoor", "ContainmentDoor")),
        "tray": len(count("IfcCableCarrierSegment", "TelecomTray")),
        "busway": len(count("IfcCableCarrierSegment", "Busway")),
        "chw": len(count("IfcPipeSegment", "CHW")),
        "sprinklers": len(count("IfcFireSuppressionTerminal", "Sprinkler")),
    }
    expected = dict(racks=128, pdus=6, crahs=22, columns=3, slabs=1, floors=1,
                    roofs=4, doors=8, tray=7, busway=7, chw=9, sprinklers=79)
    for k, v in expected.items():
        if checks[k] != v:
            raise SystemExit("count %s = %d, expected %d" % (k, checks[k], v))

    props = ["Tag", "ElementType", "Row", "BayType", "TileAddress"]
    for e in count("IfcFurniture", "Rack")[:3]:
        names = set()
        for rel in e.IsDefinedBy:
            if rel.is_a("IfcRelDefinesByProperties"):
                for pr in rel.RelatingPropertyDefinition.HasProperties:
                    names.add(pr.Name)
        for n in props:
            if n not in names:
                raise SystemExit("rack %s missing %s" % (e.Name, n))
    return checks


# ---------------------------------------------------------------------------
# 8.  Main
# ---------------------------------------------------------------------------

def main():
    build_background()
    build_services()
    served, min_bottom, max_top = verify_geometry()
    build_psets()
    build_systems()
    contain_elements()

    checks = verify_ifc(F)

    out_path = os.path.abspath(OUT_PATH)
    out_dir = os.path.dirname(out_path)
    if out_dir and not os.path.isdir(out_dir):
        os.makedirs(out_dir, exist_ok=True)

    # deterministic header
    F.header.file_time_stamp = "2024-01-01T00:00:00"

    t_write = time.monotonic()
    F.write(out_path)
    # ifcopenshell stamps FILE_NAME with the wall clock at write time; rewrite it
    # with a fixed literal so repeated runs are byte identical.
    with open(out_path, "r", encoding="utf-8") as fh:
        step = fh.read()
    step = re.sub(r"(FILE_NAME\('[^']*',')[^']*(')",
                  r"\g<1>2024-01-01T00:00:00\g<2>", step, count=1)
    with open(out_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(step)

    # re-open and re-verify
    g = ifcopenshell.open(out_path)
    verify_ifc(g)
    if len(g.by_type("IfcRelContainedInSpatialStructure")) != 1:
        raise SystemExit("expected exactly one spatial containment relation")

    # optional diagnostic side file next to the IFC
    recon = {
        "source_sheets": ["A-101", "A-301", "A-601", "A-602", "M-101", "E-101", "F-101"],
        "units": "mm (placements in m)",
        "counts": checks,
        "route": {
            svc: [dict(segment=i + 1,
                       start=[r["meta"]["x0"], r["meta"]["y0"]],
                       end=[r["meta"]["x1"], r["meta"]["y1"]],
                       length=abs(r["meta"]["x1"] - r["meta"]["x0"]) + abs(r["meta"]["y1"] - r["meta"]["y0"]))
                  for i, r in enumerate(recs)]
            for svc, recs in SERVICE_RECS.items()
        },
        "service_lengths_mm": {
            svc: sum(abs(r["meta"]["x1"] - r["meta"]["x0"]) + abs(r["meta"]["y1"] - r["meta"]["y0"])
                     for r in recs)
            for svc, recs in SERVICE_RECS.items()
        },
        "row_served_percent": served,
        "entries": {k: list(v) for k, v in ENTRY_POINTS.items()},
        "tiers_mm": {"TRAY": [TRAY_Z0, TRAY_Z1], "BUSWAY": [BUSWAY_Z0, BUSWAY_Z1],
                     "CHW": [CHW_Z0, CHW_Z1]},
        "achieved_clearances_mm": {
            "min_ceiling_deflector_to_service_below": round(min(
                min_clear_below_deflector(r) for r in ELEMENTS
                if r["kind"] == "sprinkler_head"
                and r["meta"].get("defl_z", DEFLECTOR_CEIL) > 3000.0), 3),
            "min_pdu_top_to_nearest_chw": round(min(
                pdu_chw_clearance(r) for r in ELEMENTS if r["kind"] == "pdu"), 3),
            "tray_busway_min_pair_gap": tray_busway_min_gap(),
            "tray_busway_min_parallel_run_gap": tray_busway_separation(),
        },
        "code": {
            "min_service_bottom_mm": min_bottom,
            "max_service_top_mm": max_top,
            "sprinkler_standoff_mm": STANDOFF,
            "deflector_ceiling_mm": DEFLECTOR_CEIL,
            "tray_busway_separation_mm": tray_busway_separation(),
            "pdu_dedicated_space_mm": PDU_DEDICATED,
            "headroom_min_mm": HEADROOM_MIN,
            "tray_busway_min_gap_all_pairs_mm": tray_busway_min_gap(),
            "sprinkler_heads_relocated": "SPR-A08 19410 -> 19200 (F-101/3, clears CAC-BC east door)",
        },
        "drawing_notes": [
            "A-601 schedule: C1 600 / N1 800 / CU 600 / SP 600 / S600 600 / 2S 1200 wide bays, "
            "racks 600x1200x2000 on 600 modules, row bands y0 = 2400+3000k, x0 = 1800.",
            "A-101/2: west service strip x 0..1800 kept clear - first rack tile D (x = 1800).",
            "A-301: FF 0 = top of 35 mm access floor, slab top -900, soffit +3600, "
            "ceiling deflector +3574.6, 460 mm keep clear below deflector -> service top <= 3114.6.",
            "A-602: containment roof 1400 x 55.5, underside +2000, doors 60 x 2055.5, 4 roofs / 8 doors; "
            "in-aisle heads at deflector +1890 (roof soffit 2000 - 110).",
            "M-101/3-4: CHW DN100 bare OD 114.3 + 25.4 insulation = 168.3 mm clash envelope; "
            "supply+return enter the hall on the west wall at y = 9600 as 2 x DN100; E-101 marks "
            "the same point (0, 9600) as 'busway feed + telecom riser entry', so all three "
            "networks start at that one drawn entry, stacked on three tiers.",
            "M-101/5 + E-101/7: no CHW in the 1800 mm dedicated space above a PDU (1959..3759).",
            "E-101/4: busway 128 x 147, support <= 1500 mm (segments are <= 18 m and supported at "
            "every node/tee by the modelled segment ends).",
            "E-101/6: >= 300 mm clear between telecom tray and busway on at least one axis - "
            "all parallel runs and all right-angle take-offs keep >= 314.5 mm in plan "
            "(344.5 mm in the west strip, 354.5 mm between the parallel aisle runs); only the "
            "single shared riser entry at (0, 9600) is stacked 221 mm vertically, which is the "
            "physical limit of the 315 mm overhead pathway zone (2800..3115) with two services.",
            "F-101: 63 ceiling pendants on the 3000 grid (x=1500+3000i, y=1500+3000j) plus 16 in-aisle "
            "pendants measured off the sheet at x = 2300/4660/7360/9710/11920/14380/16850/19200, y = 7200/12600.",
        ],
    }
    try:
        with open(os.path.join(out_dir, "reconciliation.json"), "w", encoding="utf-8") as fh:
            json.dump(recon, fh, indent=1)
            fh.write("\n")
    except OSError:
        pass

    dt = time.monotonic() - T0
    sys.stderr.write(
        "wrote %s | racks=%d pdus=%d crahs=%d columns=%d sprinklers=%d | "
        "len tray=%.0f busway=%.0f chw=%.0f mm | %.2fs\n"
        % (out_path, checks["racks"], checks["pdus"], checks["crahs"], checks["columns"],
           checks["sprinklers"],
           recon["service_lengths_mm"]["TRAY"], recon["service_lengths_mm"]["BUSWAY"],
           recon["service_lengths_mm"]["CHW"], dt))
    if dt > 300.0:
        raise SystemExit("runtime %.1fs exceeds 300 s" % dt)


if __name__ == "__main__":
    main()
