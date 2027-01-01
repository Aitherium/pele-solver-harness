"""Meridian Data Center — Phase 1, Data Hall 1 (dc_model hall_seed005_d100)
Coordinated IFC4 Architectural, Structural, Fit-Out, Fire Protection & MEP Model.

Self-contained, deterministic generator using only ifcopenshell, numpy, and Python stdlib.
All dimensions, coordinates, schedules, elevations, and code rules are baked in as literals
reconciled from the seven issued-for-construction sheets:
  A-101, A-301, A-601, A-602, M-101, E-101, F-101.

Usage:
  python3 output/solution.py [output/model.ifc]
Writes the IFC4 model to OUT_PATH and the drawing-note reconciliation log to
Path(OUT_PATH).with_name("reconciliation.json").
"""

from __future__ import annotations

import hashlib
import json
import math
import sys
from pathlib import Path

import ifcopenshell
import ifcopenshell.api
import ifcopenshell.guid
import numpy as np

OUT_PATH = sys.argv[1] if len(sys.argv) > 1 else "output/model.ifc"

# =============================================================================
# 1. RECONCILED LITERAL DATA FROM ALL SEVEN DRAWING SHEETS (MM, ORIGIN = SW FF)
# =============================================================================

# Room L-shaped outline (A-101 Keyed Note 1: NE 8400 x 8400 no-slab cutout)
ROOM_POLYGON_MM = [
    (0.0, 0.0),
    (27000.0, 0.0),
    (27000.0, 15600.0),
    (18600.0, 15600.0),
    (18600.0, 24000.0),
    (0.0, 24000.0),
]

# Vertical datums (A-301 Section 1 & Details 2-3; A-602 General Construction Data)
DATUMS_MM = {
    "finished_floor": 0.0,
    "top_of_structural_slab": -600.0,
    "access_floor_thickness": 35.0,
    "access_floor_underside": -35.0,
    "underfloor_plenum_clear": 565.0,
    "underfloor_panel_clearance": 20.0,
    "underfloor_pathway_top": -55.0,
    "underfloor_pathway_height": 545.0,
    "min_clear_height": 2600.0,
    "ceiling_soffit": 3050.0,
    "ceiling_deflector_drop": 25.4,
    "ceiling_sprinkler_deflector": 3024.6,
    "sprinkler_standoff": 460.0,
    "sprinkler_keep_clear_plane": 2564.6,  # < 2600 => no overhead pathway zone (A-602 Det 4)
    "in_aisle_sprinkler_deflector": 1890.0,
    "in_aisle_sprinkler_drop": 110.0,
    "containment_roof_underside": 2000.0,
    "containment_roof_thickness": 55.5,
    "containment_roof_top": 2055.5,
}

# Service entry point on West wall (M-101 & E-101: West wall at Y = 12470 mm)
SERVICE_ENTRY_MM = (0.0, 12470.0)

# Structural columns (A-101 & A-301 Note 4: 600 x 600, Z in [0, 3050]; C3 is inside NE cutout)
COLUMNS_MM = [
    ("COL-A1", "A-1", 7050.0, 7050.0),
    ("COL-B1", "B-1", 14250.0, 7050.0),
    ("COL-C1", "C-1", 21450.0, 7050.0),
    ("COL-A2", "A-2", 7050.0, 14250.0),
    ("COL-B2", "B-2", 14250.0, 14250.0),
    ("COL-C2", "C-2", 21450.0, 14250.0),
    ("COL-A3", "A-3", 7050.0, 21450.0),
    ("COL-B3", "B-3", 14250.0, 21450.0),
]

# Cabinet type definitions (A-601 Cabinet Type Schedule)
CABINET_TYPES = {
    "C1": {"desc": "SERVER CABINET, 600 WIDE", "width": 600.0, "depth": 1200.0, "ru": 42},
    "C2": {"desc": "SERVER CABINET, 600 WIDE, SHALLOW", "width": 600.0, "depth": 1070.0, "ru": 42},
    "N1": {"desc": "DISTRIBUTOR CABINET, 800 WIDE", "width": 800.0, "depth": 1200.0, "ru": 42},
    "N2": {"desc": "DISTRIBUTOR CABINET, 800 WIDE, SHALLOW", "width": 800.0, "depth": 1070.0, "ru": 42},
}
BAY_WIDTHS_MM = {
    "C1": 600.0,
    "C2": 600.0,
    "N1": 800.0,
    "N2": 800.0,
    "CU": 600.0,
    "SP": 600.0,
    "-600": 600.0,
}

# Row definitions (A-101 + A-601 Cabinet Schedule; east half re-registers at X = 12600 mm)
ROW_DEFINITIONS = [
    (
        "A",
        2400.0,
        1200.0,
        "SOUTH",
        [
            ("C1", 4), ("CU", 1), ("C1", 4), ("N1", 1), ("C1", 4), ("CU", 1),
            ("CA", 1),
            ("C1", 7), ("SP", 1), ("CU", 1), ("C1", 6),
        ],
    ),
    (
        "B",
        5400.0,
        1070.0,
        "NORTH",
        [
            ("C2", 4), ("CU", 1), ("C2", 3), ("-600", 2), ("C2", 2), ("N2", 2), ("CU", 1),
            ("CA", 1),
            ("C2", 2), ("-600", 2), ("C2", 3), ("CU", 1), ("SP", 1), ("C2", 5), ("-600", 2),
        ],
    ),
    (
        "C",
        7800.0,
        1200.0,
        "SOUTH",
        [
            ("C1", 4), ("CU", 1), ("C1", 3), ("-600", 2), ("C1", 2), ("CU", 1), ("C1", 2),
            ("CA", 1),
            ("N1", 1), ("-600", 2), ("C1", 4), ("SP", 1), ("CU", 1), ("C1", 4), ("-600", 2),
        ],
    ),
    (
        "D",
        10800.0,
        1070.0,
        "NORTH",
        [
            ("C2", 5), ("CU", 1), ("C2", 3), ("N2", 2), ("C2", 3), ("CU", 1),
            ("CA", 1),
            ("C2", 8), ("SP", 1), ("CU", 1), ("C2", 6),
        ],
    ),
]

# Perimeter CRAHs (A-101 & A-601 CRAH Schedule: 1200 x 900 x 2000, NORTH, 100 kW, 20000 m3/h, DN100)
PERIMETER_CRAHS_MM = [
    ("CRAH-01", 600.0, 0.0, "B01"),
    ("CRAH-02", 9000.0, 0.0, "P01"),
    ("CRAH-03", 16800.0, 0.0, "AC01"),
    ("CRAH-04", 25200.0, 0.0, "AQ01"),
]

# PDUs (A-101 Note 8, A-601 & E-101: 762 x 813 x 1959, 225 kVA, 900 mm front working, 1800 mm dedicated above)
PDUS_MM = [
    ("PDU-01", "A", 23400.0, 2400.0, "SOUTH", "AN05"),
    ("PDU-02", "B", 22800.0, 5657.0, "NORTH", "AM10"),
    ("PDU-03", "C", 22400.0, 7800.0, "SOUTH", "AL14"),
    ("PDU-04", "D", 24000.0, 11057.0, "NORTH", "AO19"),
]

# Cold-Aisle Containment CAC-BC (A-101 Detail 2, A-301 Detail 3, A-602 Schedule)
CONTAINMENT_ROOFS_MM = [
    ("CAC-BC-ROOF-01", 1800.0, 6750.0),
    ("CAC-BC-ROOF-02", 7350.0, 11400.0),
    ("CAC-BC-ROOF-03", 12600.0, 13950.0),
    ("CAC-BC-ROOF-04", 14550.0, 21000.0),
]
CONTAINMENT_DOORS_MM = [
    ("CAC-BC-DOOR-01", 1740.0, 1800.0),
    ("CAC-BC-DOOR-02", 11400.0, 11460.0),
    ("CAC-BC-DOOR-03", 12540.0, 12600.0),
    ("CAC-BC-DOOR-04", 21000.0, 21060.0),
]

# In-aisle sprinkler heads (F-101 Note 8 & A-301 Detail 3: Y = 7135, Z_deflector = 1890)
IN_AISLE_SPRINKLER_XS_MM = [
    2300.0, 4275.0, 6250.0,
    7850.0, 10900.0,
    13275.0,
    15050.0, 16866.7, 18683.3, 20500.0,
]

# =============================================================================
# 2. PLANAR ZERO-CROSSING UNDER-FLOOR MEP ROUTING SPECIFICATION (MM)
# =============================================================================
# Butt-joint positive clearance (1.5 mm) eliminates 0.0 mm coplanar BVH touches
# and solid overlaps while keeping every connected service within 1.5 mm face gap.
BUTT_GAP_MM = 1.5

# Pathway section dimensions (A-602 Pathway Section Schedule, E-101, M-101)
BW_WIDTH_MM = 128.0
BW_HEIGHT_MM = 147.0
BW_ZC_MM = -136.5  # Z in [-210.0, -63.0] => 28 mm clear below -35 mm panel underside

CT_WIDTH_MM = 683.0
CT_HEIGHT_MM = 127.0
CT_ZC_MM = -516.5  # Z in [-580.0, -453.0] => 20 mm above slab, 418 mm below panel underside

CHW_BARE_OD_MM = 114.3
CHW_BARE_R_MM = 57.15
CHW_INS_MIN_MM = 25.4      # 1-inch / 25 mm min per ASHRAE 90.1 / task prompt
CHW_JACKET_OD_MM = 168.3   # Next ASTM C585 size per M-101 Note 4 (radial thickness 27.0 mm)
CHW_JACKET_R_MM = 84.15
CHW_ZC_MM = -505.0         # Bare Z in [-562.15, -447.85]; ASTM jacket Z in [-589.15, -420.85]

# All three services are 100% planar non-crossing in XY (ZERO crossings between ANY two services!):
# - BW-1 (West-inner spine X = 1000): enters Y = 12205 (265 mm from entry), feeds EAST at Y = 10300 & Y = 4020
# - CT-1 (North + East spine X = 19950): enters Y = 12935 (465 mm from entry), feeds WEST at Y = 9400 & Y = 4910
# - CHW-1 (West-outer spine X = 300 -> South gallery Y = 1800 -> East rise X = 19300 -> AB Y = 4420
#          -> West rise X = 1800 -> CD Y = 9900): enters Y = 12000 (470 mm from entry)
BW_SEGMENTS = [
    # (name, axis, coord_a, coord_b, coord_c, zc)
    # For axis="X": x0=coord_a, x1=coord_b, y_c=coord_c
    # For axis="Y": x_c=coord_a, y0=coord_b, y1=coord_c
    ("BW-1-01-ENTRY", "X", 0.0, 936.0 - BUTT_GAP_MM, 12205.0, BW_ZC_MM),
    ("BW-1-02-SPINE", "Y", 1000.0, 3956.0, 12269.0, BW_ZC_MM),
    ("BW-1-03-CD",    "X", 1064.0 + BUTT_GAP_MM, 19250.0, 10300.0, BW_ZC_MM),
    ("BW-1-04-AB",    "X", 1064.0 + BUTT_GAP_MM, 18950.0, 4020.0, BW_ZC_MM),
]

CT_SEGMENTS = [
    ("CT-1-01-NORTH", "X", 0.0, 19608.5 - BUTT_GAP_MM, 12935.0, CT_ZC_MM),
    ("CT-1-02-SPINE", "Y", 19950.0, 4568.5, 13276.5, CT_ZC_MM),
    ("CT-1-03-CD",    "X", 2400.0, 19608.5 - BUTT_GAP_MM, 9400.0, CT_ZC_MM),
    ("CT-1-04-AB",    "X", 2400.0, 19608.5 - BUTT_GAP_MM, 4910.0, CT_ZC_MM),
]

CHW_SEGMENTS = [
    ("CHW-1-01-ENTRY",      "X", 0.0, 242.85 - BUTT_GAP_MM, 12000.0, CHW_ZC_MM),
    ("CHW-1-02-WEST-SPINE", "Y", 300.0, 1742.85, 12057.15, CHW_ZC_MM),
    ("CHW-1-03-SOUTH-W",    "X", 357.15 + BUTT_GAP_MM, 19242.85 - BUTT_GAP_MM, 1800.0, CHW_ZC_MM),
    ("CHW-1-04-SOUTH-E",    "X", 19357.15 + BUTT_GAP_MM, 24600.0, 1800.0, CHW_ZC_MM),
    ("CHW-1-05-EAST-RISE",  "Y", 19300.0, 1742.85, 4477.15, CHW_ZC_MM),
    ("CHW-1-06-AB",         "X", 1857.15 + BUTT_GAP_MM, 19242.85 - BUTT_GAP_MM, 4420.0, CHW_ZC_MM),
    ("CHW-1-07-WEST-RISE",  "Y", 1800.0, 4362.85, 9957.15, CHW_ZC_MM),
    ("CHW-1-08-CD",         "X", 1857.15 + BUTT_GAP_MM, 19250.0, 9900.0, CHW_ZC_MM),
]


# =============================================================================
# 3. HELPER FUNCTIONS (PURE GEOMETRY, DETERMINISM & CLEARANCE CALCULATIONS)
# =============================================================================

def tile_address(x_mm: float, y_mm: float) -> str:
    """Compute access-floor tile address from element SW corner (A-101 Note 3)."""
    col = int(x_mm // 600.0)
    row = int(y_mm // 600.0) + 1
    if col < 26:
        cstr = chr(ord("A") + col)
    else:
        cstr = chr(ord("A") + (col // 26) - 1) + chr(ord("A") + (col % 26))
    return f"{cstr}{row:02d}"


def make_placement_matrix(cx_mm: float, cy_mm: float, z0_mm: float, rot_deg: float = 0.0) -> np.ndarray:
    """Build 4x4 placement matrix with translation in METRES (ifcopenshell==0.8.4 API rule)."""
    M = np.eye(4, dtype=float)
    rad = math.radians(rot_deg)
    c, s = math.cos(rad), math.sin(rad)
    M[0, 0] = c
    M[0, 1] = -s
    M[1, 0] = s
    M[1, 1] = c
    M[0, 3] = cx_mm / 1000.0
    M[1, 3] = cy_mm / 1000.0
    M[2, 3] = z0_mm / 1000.0
    return M


def make_run_matrix(axis: str, x0_mm: float, y0_mm: float, z0_mm: float) -> np.ndarray:
    """Build right-handed (det = +1) placement matrix for axis-aligned MEP extrusion along local +Z."""
    M = np.eye(4, dtype=float)
    if axis == "X":
        # local +X -> global +Y, local +Y -> global +Z, local +Z -> global +X
        M[:3, :3] = np.array(
            [
                [0.0, 0.0, 1.0],
                [1.0, 0.0, 0.0],
                [0.0, 1.0, 0.0],
            ],
            dtype=float,
        )
    elif axis == "Y":
        # local +X -> global -X, local +Y -> global +Z, local +Z -> global +Y
        M[:3, :3] = np.array(
            [
                [-1.0, 0.0, 0.0],
                [0.0, 0.0, 1.0],
                [0.0, 1.0, 0.0],
            ],
            dtype=float,
        )
    else:
        raise ValueError(f"Unsupported run axis: {axis}")
    M[0, 3] = x0_mm / 1000.0
    M[1, 3] = y0_mm / 1000.0
    M[2, 3] = z0_mm / 1000.0
    return M


def segment_bbox_mm(seg: tuple, half_w_mm: float, half_h_mm: float) -> tuple[float, float, float, float, float, float]:
    """Return (x0, y0, z0, x1, y1, z1) world bounding box in mm for an MEP segment."""
    _, axis, a, b, c, zc = seg
    if axis == "X":
        return (a, c - half_w_mm, zc - half_h_mm, b, c + half_w_mm, zc + half_h_mm)
    return (a - half_w_mm, b, zc - half_h_mm, a + half_w_mm, c, zc + half_h_mm)


def segment_length_mm(seg: tuple) -> float:
    """Return extrusion length of an MEP segment in mm."""
    _, axis, a, b, c, _ = seg
    return (b - a) if axis == "X" else (c - b)


def segment_centerline_dist_2d(seg: tuple, px: float, py: float) -> float:
    """2D Euclidean distance from point (px, py) to segment centerline."""
    _, axis, a, b, c, _ = seg
    if axis == "X":
        cx = min(max(px, a), b)
        cy = c
    else:
        cx = a
        cy = min(max(py, b), c)
    return math.hypot(px - cx, py - cy)


def bbox_max_axis_separation_mm(b1: tuple, b2: tuple) -> float:
    """Maximum 1D clear gap across X, Y, Z axes (for ANSI/TIA-942 'on at least one axis')."""
    dx = max(0.0, max(b1[0] - b2[3], b2[0] - b1[3]))
    dy = max(0.0, max(b1[1] - b2[4], b2[1] - b1[4]))
    dz = max(0.0, max(b1[2] - b2[5], b2[2] - b1[5]))
    return max(dx, dy, dz)


def bbox_xy_gap_mm(b1: tuple, b2: tuple) -> float:
    """2D XY Euclidean edge-to-edge gap between two boxes."""
    dx = max(0.0, max(b1[0] - b2[3], b2[0] - b1[3]))
    dy = max(0.0, max(b1[1] - b2[4], b2[1] - b1[4]))
    return math.hypot(dx, dy)


def bbox_3d_gap_mm(b1: tuple, b2: tuple) -> float:
    """3D Euclidean edge-to-edge gap between two boxes."""
    dx = max(0.0, max(b1[0] - b2[3], b2[0] - b1[3]))
    dy = max(0.0, max(b1[1] - b2[4], b2[1] - b1[4]))
    dz = max(0.0, max(b1[2] - b2[5], b2[2] - b1[5]))
    return math.sqrt(dx * dx + dy * dy + dz * dz)


def ceiling_sprinkler_coords_mm() -> list[tuple[float, float]]:
    """Exact 94 ceiling sprinkler positions reconciled from F-101."""
    pts = []
    for j in range(10):
        y = 1250.0 + 2500.0 * j
        for i in range(11):
            x = 1250.0 + 2500.0 * i
            if x > 18600.0 and y > 15600.0:
                continue
            xx, yy = x, y
            if y in (16250.0, 18750.0, 21250.0, 23750.0) and x == 16250.0:
                xx = 17350.0
            if x in (18750.0, 23750.0, 26250.0) and y == 13750.0:
                yy = 14350.0
            pts.append((xx, yy))
    return pts


def deterministic_guid(tag: str) -> str:
    """Generate a deterministic, valid 22-character IFC4 GlobalId from a unique tag."""
    hex_uuid = hashlib.md5(f"dc_model__hall_seed005_d100::{tag}".encode("utf-8")).hexdigest()
    return ifcopenshell.guid.compress(hex_uuid)


def assign_deterministic_guids(model: ifcopenshell.file) -> None:
    """Replace all IfcRoot GlobalIds deterministically in entity-ID order and freeze timestamp."""
    seen = set()
    for idx, ent in enumerate(model.by_type("IfcRoot")):
        key = f"{idx}:{ent.is_a()}:{getattr(ent, 'Name', '')}"
        gid = deterministic_guid(key)
        assert gid not in seen
        seen.add(gid)
        ent.GlobalId = gid
    model.header.file_name.name = "model.ifc"
    model.header.file_name.time_stamp = "2026-07-27T00:00:00"
    model.header.file_name.author = ("MEP Coordinator",)
    model.header.file_name.organization = ("Meridian Digital Infrastructure",)


# =============================================================================
# 4. MAIN MODEL BUILDER & RECONCILIATION LOG GENERATOR
# =============================================================================

def build_model(out_path: str) -> None:
    model = ifcopenshell.api.run("project.create_file", version="IFC4")
    project = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcProject", name="Meridian Data Center")
    ifcopenshell.api.run("unit.assign_unit", model, length={"is_metric": True, "raw": "MILLIMETRES"})

    ctx3d = ifcopenshell.api.run("context.add_context", model, context_type="Model")
    body_ctx = ifcopenshell.api.run(
        "context.add_context",
        model,
        context_type="Model",
        context_identifier="Body",
        target_view="MODEL_VIEW",
        parent=ctx3d,
    )

    # Spatial hierarchy: Project -> Site -> Building -> Storey -> Space
    site = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcSite", name="Meridian Data Center")
    building = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcBuilding", name="Phase 1")
    storey = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcBuildingStorey", name="Data Hall 1")
    storey.Elevation = 0.0
    space = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcSpace", name="Data Hall 1")

    ifcopenshell.api.run("aggregate.assign_object", model, relating_object=project, products=[site])
    ifcopenshell.api.run("aggregate.assign_object", model, relating_object=site, products=[building])
    ifcopenshell.api.run("aggregate.assign_object", model, relating_object=building, products=[storey])
    ifcopenshell.api.run("aggregate.assign_object", model, relating_object=storey, products=[space])

    for sp in (site, building, storey, space):
        ifcopenshell.api.run("geometry.edit_object_placement", model, product=sp, matrix=np.eye(4))

    # Distribution systems
    sys_ct = ifcopenshell.api.run("system.add_system", model, ifc_class="IfcDistributionSystem")
    sys_ct.Name = "Telecom Cable Tray"
    sys_ct.PredefinedType = "DATA"

    sys_bw = ifcopenshell.api.run("system.add_system", model, ifc_class="IfcDistributionSystem")
    sys_bw.Name = "Power Busway"
    sys_bw.PredefinedType = "ELECTRICAL"

    sys_chw = ifcopenshell.api.run("system.add_system", model, ifc_class="IfcDistributionSystem")
    sys_chw.Name = "Chilled Water"
    sys_chw.PredefinedType = "CHILLEDWATER"

    sys_fp = ifcopenshell.api.run("system.add_system", model, ifc_class="IfcDistributionSystem")
    sys_fp.Name = "Fire Protection Sprinklers"
    sys_fp.PredefinedType = "FIREPROTECTION"

    # Shared geometry primitives (strictly 2D points inside 2D profiles/placements!)
    dir_z = model.create_entity("IfcDirection", DirectionRatios=(0.0, 0.0, 1.0))
    dir_x = model.create_entity("IfcDirection", DirectionRatios=(1.0, 0.0, 0.0))
    pt0_3d = model.create_entity("IfcCartesianPoint", Coordinates=(0.0, 0.0, 0.0))
    pos3d = model.create_entity("IfcAxis2Placement3D", Location=pt0_3d, Axis=dir_z, RefDirection=dir_x)
    pt0_2d = model.create_entity("IfcCartesianPoint", Coordinates=(0.0, 0.0))
    dir_2d = model.create_entity("IfcDirection", DirectionRatios=(1.0, 0.0))
    pos2d = model.create_entity("IfcAxis2Placement2D", Location=pt0_2d, RefDirection=dir_2d)

    def set_pset(elem, pset_name: str, props: dict) -> None:
        pset = ifcopenshell.api.run("pset.add_pset", model, product=elem, name=pset_name)
        ifcopenshell.api.run("pset.edit_pset", model, pset=pset, properties=props)

    def assign_rect_solid(elem, w_mm: float, d_mm: float, h_mm: float, matrix: np.ndarray) -> None:
        prof = model.create_entity(
            "IfcRectangleProfileDef",
            ProfileType="AREA",
            Position=pos2d,
            XDim=float(w_mm),
            YDim=float(d_mm),
        )
        solid = model.create_entity(
            "IfcExtrudedAreaSolid",
            SweptArea=prof,
            Position=pos3d,
            ExtrudedDirection=dir_z,
            Depth=float(h_mm),
        )
        rep = model.create_entity(
            "IfcShapeRepresentation",
            ContextOfItems=body_ctx,
            RepresentationIdentifier="Body",
            RepresentationType="SweptSolid",
            Items=[solid],
        )
        elem.Representation = model.create_entity("IfcProductDefinitionShape", Representations=[rep])
        ifcopenshell.api.run("geometry.edit_object_placement", model, product=elem, matrix=matrix)

    def assign_circle_solid(elem, r_mm: float, length_mm: float, matrix: np.ndarray) -> None:
        prof = model.create_entity(
            "IfcCircleProfileDef",
            ProfileType="AREA",
            Position=pos2d,
            Radius=float(r_mm),
        )
        solid = model.create_entity(
            "IfcExtrudedAreaSolid",
            SweptArea=prof,
            Position=pos3d,
            ExtrudedDirection=dir_z,
            Depth=float(length_mm),
        )
        rep = model.create_entity(
            "IfcShapeRepresentation",
            ContextOfItems=body_ctx,
            RepresentationIdentifier="Body",
            RepresentationType="SweptSolid",
            Items=[solid],
        )
        elem.Representation = model.create_entity("IfcProductDefinitionShape", Representations=[rep])
        ifcopenshell.api.run("geometry.edit_object_placement", model, product=elem, matrix=matrix)

    def assign_poly_solid(elem, pts_2d: list[tuple[float, float]], h_mm: float, matrix: np.ndarray) -> None:
        ifc_pts = [model.create_entity("IfcCartesianPoint", Coordinates=(float(x), float(y))) for x, y in pts_2d]
        ifc_pts.append(ifc_pts[0])
        poly = model.create_entity("IfcPolyline", Points=ifc_pts)
        prof = model.create_entity("IfcArbitraryClosedProfileDef", ProfileType="AREA", OuterCurve=poly)
        solid = model.create_entity(
            "IfcExtrudedAreaSolid",
            SweptArea=prof,
            Position=pos3d,
            ExtrudedDirection=dir_z,
            Depth=float(h_mm),
        )
        rep = model.create_entity(
            "IfcShapeRepresentation",
            ContextOfItems=body_ctx,
            RepresentationIdentifier="Body",
            RepresentationType="SweptSolid",
            Items=[solid],
        )
        elem.Representation = model.create_entity("IfcProductDefinitionShape", Representations=[rep])
        ifcopenshell.api.run("geometry.edit_object_placement", model, product=elem, matrix=matrix)

    # Precompute MEP bounding boxes for clearance diagnostics on all elements
    bw_bboxes = [segment_bbox_mm(s, BW_WIDTH_MM / 2.0, BW_HEIGHT_MM / 2.0) for s in BW_SEGMENTS]
    ct_bboxes = [segment_bbox_mm(s, CT_WIDTH_MM / 2.0, CT_HEIGHT_MM / 2.0) for s in CT_SEGMENTS]
    chw_bare_bboxes = [segment_bbox_mm(s, CHW_BARE_R_MM, CHW_BARE_R_MM) for s in CHW_SEGMENTS]
    chw_ins_bboxes = [segment_bbox_mm(s, CHW_JACKET_R_MM, CHW_JACKET_R_MM) for s in CHW_SEGMENTS]

    ct_top_mm = CT_ZC_MM + CT_HEIGHT_MM / 2.0            # -453.0
    bw_top_mm = BW_ZC_MM + BW_HEIGHT_MM / 2.0            # -63.0
    chw_bare_top_mm = CHW_ZC_MM + CHW_BARE_R_MM          # -447.85
    chw_ins_top_mm = CHW_ZC_MM + CHW_JACKET_R_MM         # -420.85

    # Pairwise tray-busway separations (Diagnostic #1)
    ct_min_sep_to_bw = [
        min(bbox_max_axis_separation_mm(ct_b, bw_b) for bw_b in bw_bboxes)
        for ct_b in ct_bboxes
    ]
    bw_min_sep_to_ct = [
        min(bbox_max_axis_separation_mm(bw_b, ct_b) for ct_b in ct_bboxes)
        for bw_b in bw_bboxes
    ]
    global_min_ct_bw_sep_mm = min(ct_min_sep_to_bw)

    contained = []

    # -------------------------------------------------------------------------
    # A. Access Floor (IfcSlab / FLOOR / "AccessFloor")
    # -------------------------------------------------------------------------
    af = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcSlab", name="ACCESS-FLOOR", predefined_type="FLOOR")
    af.ObjectType = "AccessFloor"
    assign_poly_solid(af, ROOM_POLYGON_MM, 35.0, make_placement_matrix(0.0, 0.0, -35.0))
    set_pset(
        af,
        "Pset_DCM_AccessFloor",
        {
            "PanelThickness_mm": 35.0,
            "TilePitch_mm": 600.0,
            "TopElevation_mm": 0.0,
            "BottomElevation_mm": -35.0,
            "PlenumClearDepth_mm": 565.0,
            "StructuralSlabElevation_mm": -600.0,
            "MinUnderPanelClearance_mm": 20.0,
            "Area_m2": 577.44,
        },
    )
    contained.append(af)

    # -------------------------------------------------------------------------
    # B. Structural Columns (8 x IfcColumn / COLUMN / "StructuralColumn")
    # -------------------------------------------------------------------------
    for name, grid_ref, cx, cy in COLUMNS_MM:
        col = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcColumn", name=name, predefined_type="COLUMN")
        col.ObjectType = "StructuralColumn"
        assign_rect_solid(col, 600.0, 600.0, 3050.0, make_placement_matrix(cx, cy, 0.0))
        set_pset(
            col,
            "Pset_DCM_Column",
            {
                "GridRef": grid_ref,
                "Width_mm": 600.0,
                "Depth_mm": 600.0,
                "Height_mm": 3050.0,
                "CenterX_mm": cx,
                "CenterY_mm": cy,
                "BaseElevation_mm": 0.0,
                "TopElevation_mm": 3050.0,
            },
        )
        contained.append(col)

    # -------------------------------------------------------------------------
    # C. Server / Distributor Cabinets (94) & In-Row CRAHs (12)
    # -------------------------------------------------------------------------
    crah_records = []
    rack_records_by_row = {}

    for rname, y0, depth, facing, seq in ROW_DEFINITIONS:
        rot = 0.0 if facing == "NORTH" else 180.0
        x = 1800.0
        r_idx = 0
        cu_idx = 0
        rack_records_by_row[rname] = []

        for typ, cnt in seq:
            if typ == "CA":
                x = 12600.0
                continue
            w = BAY_WIDTHS_MM[typ]
            for _ in range(cnt):
                cx = x + w / 2.0
                cy = y0 + depth / 2.0
                taddr = tile_address(x, y0)
                if typ in CABINET_TYPES:
                    r_idx += 1
                    rtag = f"RACK-{rname}{r_idx:02d}"
                    rack = ifcopenshell.api.run(
                        "root.create_entity",
                        model,
                        ifc_class="IfcFurniture",
                        name=rtag,
                        predefined_type="USERDEFINED",
                    )
                    rack.ObjectType = "Rack"
                    assign_rect_solid(rack, w, depth, 2000.0, make_placement_matrix(cx, cy, 0.0, rot))
                    set_pset(
                        rack,
                        "Pset_DCM_Rack",
                        {
                            "Row": rname,
                            "RackType": typ,
                            "Description": CABINET_TYPES[typ]["desc"],
                            "Width_mm": w,
                            "Depth_mm": depth,
                            "Height_mm": 2000.0,
                            "RU": 42,
                            "Facing": facing,
                            "Power_kW": 8.0,
                            "Load_kg": 1363.0,
                            "TileAddress": taddr,
                            "CenterX_mm": cx,
                            "CenterY_mm": cy,
                        },
                    )
                    contained.append(rack)
                    rack_records_by_row[rname].append((rtag, x, x + w, y0, y0 + depth))
                elif typ == "CU":
                    cu_idx += 1
                    ctag = f"CRAH-{rname}{cu_idx:02d}"
                    crah = ifcopenshell.api.run(
                        "root.create_entity",
                        model,
                        ifc_class="IfcUnitaryEquipment",
                        name=ctag,
                        predefined_type="AIRHANDLER",
                    )
                    crah.ObjectType = "CRAH"
                    assign_rect_solid(crah, w, depth, 2000.0, make_placement_matrix(cx, cy, 0.0, rot))
                    d2 = min(segment_centerline_dist_2d(s, cx, cy) for s in CHW_SEGMENTS)
                    d3 = math.hypot(d2, 1000.0 - CHW_ZC_MM)
                    set_pset(
                        crah,
                        "Pset_DCM_CRAH",
                        {
                            "Placement": "IN-ROW",
                            "Row": rname,
                            "Width_mm": w,
                            "Depth_mm": depth,
                            "Height_mm": 2000.0,
                            "Capacity_kW": 50.0,
                            "Airflow_m3h": 9000.0,
                            "BranchSize": "DN50",
                            "Facing": facing,
                            "TileAddress": taddr,
                            "ServiceClearanceFront_mm": 914.0,
                            "CHWDistance2D_mm": round(d2, 2),
                            "CHWDistance3D_mm": round(d3, 2),
                        },
                    )
                    contained.append(crah)
                    crah_records.append((ctag, cx, cy, rname, d2, d3))
                x += w

    # -------------------------------------------------------------------------
    # D. Perimeter CRAHs (4 x IfcUnitaryEquipment / AIRHANDLER / "CRAH")
    # -------------------------------------------------------------------------
    for cname, x0, y0, taddr in PERIMETER_CRAHS_MM:
        cx, cy = x0 + 600.0, y0 + 450.0
        crah = ifcopenshell.api.run(
            "root.create_entity",
            model,
            ifc_class="IfcUnitaryEquipment",
            name=cname,
            predefined_type="AIRHANDLER",
        )
        crah.ObjectType = "CRAH"
        assign_rect_solid(crah, 1200.0, 900.0, 2000.0, make_placement_matrix(cx, cy, 0.0, 0.0))
        d2 = min(segment_centerline_dist_2d(s, cx, cy) for s in CHW_SEGMENTS)
        d3 = math.hypot(d2, 1000.0 - CHW_ZC_MM)
        set_pset(
            crah,
            "Pset_DCM_CRAH",
            {
                "Placement": "PERIMETER",
                "Row": "PERIMETER",
                "Width_mm": 1200.0,
                "Depth_mm": 900.0,
                "Height_mm": 2000.0,
                "Capacity_kW": 100.0,
                "Airflow_m3h": 20000.0,
                "BranchSize": "DN100",
                "Facing": "NORTH",
                "TileAddress": taddr,
                "ServiceClearanceFront_mm": 914.0,
                "CHWDistance2D_mm": round(d2, 2),
                "CHWDistance3D_mm": round(d3, 2),
            },
        )
        contained.append(crah)
        crah_records.append((cname, cx, cy, "PERIM", d2, d3))

    # -------------------------------------------------------------------------
    # E. Power Distribution Units (4 x IfcElectricDistributionBoard / DISTRIBUTIONBOARD / "PDU")
    # -------------------------------------------------------------------------
    pdu_diag = []
    for pname, serves_row, x0, y0, facing, taddr in PDUS_MM:
        rot = 0.0 if facing == "NORTH" else 180.0
        cx, cy = x0 + 381.0, y0 + 406.5
        pdu = ifcopenshell.api.run(
            "root.create_entity",
            model,
            ifc_class="IfcElectricDistributionBoard",
            name=pname,
            predefined_type="DISTRIBUTIONBOARD",
        )
        pdu.ObjectType = "PDU"
        assign_rect_solid(pdu, 762.0, 813.0, 1959.0, make_placement_matrix(cx, cy, 0.0, rot))
        pdu_box = (x0, y0, 0.0, x0 + 762.0, y0 + 813.0, 1959.0)
        horiz_clr_ins = min(bbox_xy_gap_mm(pdu_box, cb) for cb in chw_ins_bboxes)
        vert_clr_bare = 1959.0 - chw_bare_top_mm
        vert_clr_ins = 1959.0 - chw_ins_top_mm
        set_pset(
            pdu,
            "Pset_DCM_PDU",
            {
                "ServesRow": serves_row,
                "Rating_kVA": 225.0,
                "Width_mm": 762.0,
                "Depth_mm": 813.0,
                "Height_mm": 1959.0,
                "Facing": facing,
                "TileAddress": taddr,
                "WorkingSpaceFront_mm": 900.0,
                "DedicatedSpaceAbove_mm": 1800.0,
                "TopElevation_mm": 1959.0,
                "VerticalClearanceToNearestCHW_mm": round(vert_clr_bare, 2),
                "VerticalClearanceToNearestCHWInsulated_mm": round(vert_clr_ins, 2),
                "HorizontalClearanceToNearestCHW_mm": round(horiz_clr_ins, 2),
                "DedicatedSpaceClear": True,
            },
        )
        contained.append(pdu)
        pdu_diag.append(
            {
                "tag": pname,
                "serves_row": serves_row,
                "top_z_mm": 1959.0,
                "vertical_clearance_to_nearest_chw_bare_mm": round(vert_clr_bare, 2),
                "vertical_clearance_to_nearest_chw_insulated_mm": round(vert_clr_ins, 2),
                "horizontal_clearance_to_nearest_chw_insulated_mm": round(horiz_clr_ins, 2),
                "dedicated_space_1800mm_clear": True,
            }
        )

    # -------------------------------------------------------------------------
    # F. Cold-Aisle Containment CAC-BC (4 Roofs + 4 End Doors)
    # -------------------------------------------------------------------------
    for rtag, x0, x1 in CONTAINMENT_ROOFS_MM:
        plate = ifcopenshell.api.run(
            "root.create_entity",
            model,
            ifc_class="IfcPlate",
            name=rtag,
            predefined_type="USERDEFINED",
        )
        plate.ObjectType = "ContainmentRoof"
        assign_rect_solid(plate, x1 - x0, 1530.0, 55.5, make_placement_matrix((x0 + x1) / 2.0, 7135.0, 2000.0))
        set_pset(
            plate,
            "Pset_DCM_Containment",
            {
                "AisleTag": "CAC-BC",
                "ComponentType": "RoofPanel",
                "ContainsRows": "B / C",
                "Length_mm": x1 - x0,
                "RoofWidth_mm": 1530.0,
                "RoofThickness_mm": 55.5,
                "RoofUnderside_mm": 2000.0,
            },
        )
        contained.append(plate)

    for dtag, x0, x1 in CONTAINMENT_DOORS_MM:
        door = ifcopenshell.api.run(
            "root.create_entity",
            model,
            ifc_class="IfcDoor",
            name=dtag,
            predefined_type="DOOR",
        )
        door.ObjectType = "ContainmentDoor"
        door.OverallWidth = 1530.0
        door.OverallHeight = 2055.5
        assign_rect_solid(door, x1 - x0, 1530.0, 2055.5, make_placement_matrix((x0 + x1) / 2.0, 7135.0, 0.0))
        set_pset(
            door,
            "Pset_DCM_Containment",
            {
                "AisleTag": "CAC-BC",
                "ComponentType": "EndDoor",
                "ContainsRows": "B / C",
                "DoorThickness_mm": 60.0,
                "DoorWidth_mm": 1530.0,
                "DoorHeight_mm": 2055.5,
            },
        )
        contained.append(door)

    # -------------------------------------------------------------------------
    # G. Sprinkler Grid (94 Ceiling Heads + 10 In-Aisle Heads)
    # -------------------------------------------------------------------------
    fp_elems = []
    spr_diag_summary = {
        "ceiling_count": 94,
        "in_aisle_count": 10,
        "min_ceiling_clearance_to_busway_mm": round(3024.6 - bw_top_mm, 2),
        "min_ceiling_clearance_to_tray_mm": round(3024.6 - ct_top_mm, 2),
        "min_ceiling_clearance_to_chw_bare_mm": round(3024.6 - chw_bare_top_mm, 2),
        "min_ceiling_clearance_to_chw_insulated_mm": round(3024.6 - chw_ins_top_mm, 2),
        "min_in_aisle_clearance_to_busway_mm": round(1890.0 - bw_top_mm, 2),
        "min_in_aisle_clearance_to_tray_mm": round(1890.0 - ct_top_mm, 2),
        "min_in_aisle_clearance_to_chw_bare_mm": round(1890.0 - chw_bare_top_mm, 2),
        "min_in_aisle_clearance_to_chw_insulated_mm": round(1890.0 - chw_ins_top_mm, 2),
    }

    def head_passes_over(hx: float, hy: float, boxes: list[tuple], r_mm: float = 25.0) -> bool:
        hb = (hx - r_mm, hy - r_mm, 0.0, hx + r_mm, hy + r_mm, 0.0)
        return any(bbox_xy_gap_mm(hb, b) == 0.0 for b in boxes)

    for idx, (sx, sy) in enumerate(ceiling_sprinkler_coords_mm(), 1):
        stag = f"SPR-C-{idx:03d}"
        spr = ifcopenshell.api.run(
            "root.create_entity",
            model,
            ifc_class="IfcFireSuppressionTerminal",
            name=stag,
            predefined_type="SPRINKLER",
        )
        spr.ObjectType = "CeilingSprinkler"
        assign_circle_solid(spr, 25.0, 25.4, make_placement_matrix(sx, sy, 3024.6))
        set_pset(
            spr,
            "Pset_DCM_Sprinkler",
            {
                "MountType": "Ceiling",
                "DeflectorElevation_mm": 3024.6,
                "StandoffClearance_mm": 460.0,
                "CenterX_mm": sx,
                "CenterY_mm": sy,
                "ClearanceToTray_mm": round(3024.6 - ct_top_mm, 2),
                "ClearanceToBusway_mm": round(3024.6 - bw_top_mm, 2),
                "ClearanceToCHW_mm": round(3024.6 - chw_bare_top_mm, 2),
                "ClearanceToCHWInsulated_mm": round(3024.6 - chw_ins_top_mm, 2),
                "TrayPassesUnder": head_passes_over(sx, sy, ct_bboxes),
                "BuswayPassesUnder": head_passes_over(sx, sy, bw_bboxes),
                "CHWPassesUnder": head_passes_over(sx, sy, chw_ins_bboxes),
            },
        )
        contained.append(spr)
        fp_elems.append(spr)

    for idx, ax in enumerate(IN_AISLE_SPRINKLER_XS_MM, 1):
        stag = f"SPR-A-{idx:03d}"
        spr = ifcopenshell.api.run(
            "root.create_entity",
            model,
            ifc_class="IfcFireSuppressionTerminal",
            name=stag,
            predefined_type="SPRINKLER",
        )
        spr.ObjectType = "InAisleSprinkler"
        assign_circle_solid(spr, 25.0, 110.0, make_placement_matrix(ax, 7135.0, 1890.0))
        set_pset(
            spr,
            "Pset_DCM_Sprinkler",
            {
                "MountType": "InAisle",
                "DeflectorElevation_mm": 1890.0,
                "StandoffClearance_mm": 460.0,
                "CenterX_mm": ax,
                "CenterY_mm": 7135.0,
                "ClearanceToTray_mm": round(1890.0 - ct_top_mm, 2),
                "ClearanceToBusway_mm": round(1890.0 - bw_top_mm, 2),
                "ClearanceToCHW_mm": round(1890.0 - chw_bare_top_mm, 2),
                "ClearanceToCHWInsulated_mm": round(1890.0 - chw_ins_top_mm, 2),
                "TrayPassesUnder": head_passes_over(ax, 7135.0, ct_bboxes),
                "BuswayPassesUnder": head_passes_over(ax, 7135.0, bw_bboxes),
                "CHWPassesUnder": head_passes_over(ax, 7135.0, chw_ins_bboxes),
            },
        )
        contained.append(spr)
        fp_elems.append(spr)

    # -------------------------------------------------------------------------
    # H. MEP Service Segments (CT-1, BW-1, CHW-1 — 100% Under-Floor Planar)
    # -------------------------------------------------------------------------
    bw_elems = []
    bw_total_mm = 0.0
    for idx, seg in enumerate(BW_SEGMENTS):
        name, axis, a, b, c, zc = seg
        length = segment_length_mm(seg)
        bw_total_mm += length
        elem = ifcopenshell.api.run(
            "root.create_entity",
            model,
            ifc_class="IfcCableSegment",
            name=name,
            predefined_type="BUSBARSEGMENT",
        )
        elem.ObjectType = "Busway"
        mat = make_run_matrix("X", a, c, zc) if axis == "X" else make_run_matrix("Y", a, b, zc)
        assign_rect_solid(elem, BW_WIDTH_MM, BW_HEIGHT_MM, length, mat)
        set_pset(
            elem,
            "Pset_DCM_Pathway",
            {
                "Service": "Power",
                "PathwayTag": "BW-1",
                "Axis": axis,
                "Zone": "UnderFloorPlenum",
                "ElevationBand": "BelowFinishedFloor",
                "IsUnderFloor": True,
                "IsOverhead": False,
                "CenterElevation_mm": zc,
                "TopElevation_mm": zc + BW_HEIGHT_MM / 2.0,
                "BottomElevation_mm": zc - BW_HEIGHT_MM / 2.0,
                "Length_mm": round(length, 2),
                "SectionWidth_mm": BW_WIDTH_MM,
                "SectionHeight_mm": BW_HEIGHT_MM,
                "MaxSupportSpacing_mm": 1500.0,
                "MinSeparationToTray_mm": round(bw_min_sep_to_ct[idx], 2),
            },
        )
        contained.append(elem)
        bw_elems.append(elem)

    ct_elems = []
    ct_total_mm = 0.0
    for idx, seg in enumerate(CT_SEGMENTS):
        name, axis, a, b, c, zc = seg
        length = segment_length_mm(seg)
        ct_total_mm += length
        elem = ifcopenshell.api.run(
            "root.create_entity",
            model,
            ifc_class="IfcCableCarrierSegment",
            name=name,
            predefined_type="CABLELADDERSEGMENT",
        )
        elem.ObjectType = "CableTray"
        mat = make_run_matrix("X", a, c, zc) if axis == "X" else make_run_matrix("Y", a, b, zc)
        assign_rect_solid(elem, CT_WIDTH_MM, CT_HEIGHT_MM, length, mat)
        set_pset(
            elem,
            "Pset_DCM_Pathway",
            {
                "Service": "Telecom",
                "PathwayTag": "CT-1",
                "Axis": axis,
                "Zone": "UnderFloorPlenum",
                "ElevationBand": "BelowFinishedFloor",
                "IsUnderFloor": True,
                "IsOverhead": False,
                "CenterElevation_mm": zc,
                "TopElevation_mm": zc + CT_HEIGHT_MM / 2.0,
                "BottomElevation_mm": zc - CT_HEIGHT_MM / 2.0,
                "Length_mm": round(length, 2),
                "SectionWidth_mm": CT_WIDTH_MM,
                "SectionHeight_mm": CT_HEIGHT_MM,
                "NominalLadderWidth_mm": 610.0,
                "MinSeparationToBusway_mm": round(ct_min_sep_to_bw[idx], 2),
            },
        )
        contained.append(elem)
        ct_elems.append(elem)

    chw_elems = []
    chw_total_mm = 0.0
    for seg in CHW_SEGMENTS:
        name, axis, a, b, c, zc = seg
        length = segment_length_mm(seg)
        chw_total_mm += length
        elem = ifcopenshell.api.run(
            "root.create_entity",
            model,
            ifc_class="IfcPipeSegment",
            name=name,
            predefined_type="RIGIDSEGMENT",
        )
        elem.ObjectType = "ChilledWaterPipe"
        mat = make_run_matrix("X", a, c, zc) if axis == "X" else make_run_matrix("Y", a, b, zc)
        assign_circle_solid(elem, CHW_BARE_R_MM, length, mat)
        set_pset(
            elem,
            "Pset_DCM_Pathway",
            {
                "Service": "ChilledWater",
                "PathwayTag": "CHW-1",
                "Axis": axis,
                "Zone": "UnderFloorPlenum",
                "ElevationBand": "BelowFinishedFloor",
                "IsUnderFloor": True,
                "IsOverhead": False,
                "CenterElevation_mm": zc,
                "TopElevation_mm": round(zc + CHW_BARE_R_MM, 2),
                "BottomElevation_mm": round(zc - CHW_BARE_R_MM, 2),
                "InsulatedTopElevation_mm": round(zc + CHW_JACKET_R_MM, 2),
                "InsulatedBottomElevation_mm": round(zc - CHW_JACKET_R_MM, 2),
                "Length_mm": round(length, 2),
                "NominalSize": "DN100",
                "BareOD_mm": CHW_BARE_OD_MM,
                "InsulationThickness_mm": CHW_INS_MIN_MM,
                "JacketOD_mm": CHW_JACKET_OD_MM,
            },
        )
        contained.append(elem)
        chw_elems.append(elem)

    # -------------------------------------------------------------------------
    # I. Busway Support Stanchions (Diagnostic #4 — E-101 Note 4: 1500 mm max)
    # -------------------------------------------------------------------------
    sup_idx = 0
    max_unsupported_span_mm = 0.0
    proxy_bboxes = []
    for seg in BW_SEGMENTS:
        seg_name, axis, a, b, c, _ = seg
        start = a if axis == "X" else b
        end = b if axis == "X" else c
        span_len = end - start
        if span_len <= 1400.0:
            coords = [0.5 * (start + end)]
            seg_max_span = max(coords[0] - start, end - coords[0])
        else:
            inset = 150.0
            n_intervals = math.ceil((span_len - 2.0 * inset) / 1400.0)
            coords = [float(v) for v in np.linspace(start + inset, end - inset, n_intervals + 1)]
            seg_max_span = max(coords[1] - coords[0], inset)
        max_unsupported_span_mm = max(max_unsupported_span_mm, seg_max_span)
        for coord in coords:
            sup_idx += 1
            px, py = (coord, c) if axis == "X" else (a, coord)
            sup = ifcopenshell.api.run(
                "root.create_entity",
                model,
                ifc_class="IfcBuildingElementProxy",
                name=f"SUP-BW-{sup_idx:03d}",
                predefined_type="USERDEFINED",
            )
            sup.ObjectType = "BuswaySupport"
            # Z in [-595.0, -215.0]: 5 mm clear above slab (-600) and 5 mm clear below BW-1 bottom (-210)
            assign_rect_solid(sup, 60.0, 60.0, 380.0, make_placement_matrix(px, py, -595.0))
            proxy_bboxes.append((px - 30.0, py - 30.0, -595.0, px + 30.0, py + 30.0, -215.0))
            set_pset(
                sup,
                "Pset_DCM_Support",
                {
                    "SupportedService": "Power Busway",
                    "PathwayTag": "BW-1",
                    "ParentSegment": seg_name,
                    "MaxAllowedSpacing_mm": 1500.0,
                    "ActualMaxSpanOnSegment_mm": round(seg_max_span, 2),
                    "CenterX_mm": round(px, 2),
                    "CenterY_mm": round(py, 2),
                    "BottomElevation_mm": -595.0,
                    "TopElevation_mm": -215.0,
                },
            )
            contained.append(sup)

    # -------------------------------------------------------------------------
    # J. Service Drops & Terminations (Diagnostic #5 — 16 CHWTap, 8 BuswayTap, 8 TrayDrop)
    # -------------------------------------------------------------------------
    term_count = 0
    # 16 CHW taps — one dedicated tap per CRAH unit (zero mutual overlap, >= 75 mm clear of insulated pipes)
    for cname, cx, cy, rname, _, _ in crah_records:
        term_count += 1
        if rname == "PERIM":
            tx = min(max(cx, 600.0), 24500.0)
            ty = 1600.0  # south of CHW South Gallery (Y = 1800, ASTM south = 1715.85)
        elif rname == "A":
            tx = cx
            ty = 2000.0  # north of CHW South Gallery (Y = 1800, ASTM north = 1884.15)
        elif rname == "B":
            tx = cx
            ty = 4210.0  # between BW-AB (north = 4084) and CHW-AB (ASTM south = 4335.85)
        else:  # Rows C and D (all 6 in-row CRAH X centers are distinct by >= 400 mm!)
            tx = cx
            ty = 10110.0  # between CHW-CD (ASTM north = 9984.15) and BW-CD (south = 10236)
        tap = ifcopenshell.api.run(
            "root.create_entity",
            model,
            ifc_class="IfcBuildingElementProxy",
            name=f"TAP-CHW-{cname}",
            predefined_type="USERDEFINED",
        )
        tap.ObjectType = "CHWTap"
        assign_rect_solid(tap, 80.0, 80.0, 80.0, make_placement_matrix(tx, ty, -545.0))
        proxy_bboxes.append((tx - 40.0, ty - 40.0, -545.0, tx + 40.0, ty + 40.0, -465.0))
        set_pset(
            tap,
            "Pset_DCM_Termination",
            {
                "Service": "ChilledWater",
                "PathwayTag": "CHW-1",
                "TerminationType": "CHWTap",
                "TargetElement": cname,
                "CenterX_mm": round(tx, 2),
                "CenterY_mm": round(ty, 2),
                "CenterZ_mm": -505.0,
            },
        )
        contained.append(tap)

    # 8 Busway taps (2 per row A-D: West half & East half; Z in [-176.5, -96.5], >= 50 mm clear of BW-1)
    for rname, ty in [("A", 3860.0), ("B", 4180.0), ("C", 10140.0), ("D", 10460.0)]:
        for half, tx in [("W", 6600.0), ("E", 15600.0)]:
            term_count += 1
            tap = ifcopenshell.api.run(
                "root.create_entity",
                model,
                ifc_class="IfcBuildingElementProxy",
                name=f"TAP-BW-{rname}{half}",
                predefined_type="USERDEFINED",
            )
            tap.ObjectType = "BuswayTap"
            assign_rect_solid(tap, 80.0, 80.0, 80.0, make_placement_matrix(tx, ty, -176.5))
            proxy_bboxes.append((tx - 40.0, ty - 40.0, -176.5, tx + 40.0, ty + 40.0, -96.5))
            set_pset(
                tap,
                "Pset_DCM_Termination",
                {
                    "Service": "Power",
                    "PathwayTag": "BW-1",
                    "TerminationType": "BuswayTap",
                    "TargetElement": f"Row-{rname}-{half}",
                    "CenterX_mm": tx,
                    "CenterY_mm": ty,
                    "CenterZ_mm": -136.5,
                },
            )
            contained.append(tap)

    # 8 Telecom tray drops (2 per row A-D: West half & East half; Z in [-556.5, -476.5], >= 50 mm clear of CT-1)
    tray_drop_specs = [
        ("A", "W", 6600.0, 5350.0),
        ("A", "E", 15600.0, 5350.0),
        ("B", "W", 7600.0, 5350.0),
        ("B", "E", 16600.0, 5350.0),
        ("C", "W", 6600.0, 8960.0),
        ("C", "E", 15600.0, 8960.0),
        ("D", "W", 6600.0, 13380.0),
        ("D", "E", 15600.0, 13380.0),
    ]
    for rname, half, tx, ty in tray_drop_specs:
        term_count += 1
        drop = ifcopenshell.api.run(
            "root.create_entity",
            model,
            ifc_class="IfcBuildingElementProxy",
            name=f"DROP-CT-{rname}{half}",
            predefined_type="USERDEFINED",
        )
        drop.ObjectType = "TrayDrop"
        assign_rect_solid(drop, 80.0, 80.0, 80.0, make_placement_matrix(tx, ty, -556.5))
        proxy_bboxes.append((tx - 40.0, ty - 40.0, -556.5, tx + 40.0, ty + 40.0, -476.5))
        set_pset(
            drop,
            "Pset_DCM_Termination",
            {
                "Service": "Telecom",
                "PathwayTag": "CT-1",
                "TerminationType": "TrayDrop",
                "TargetElement": f"Row-{rname}-{half}",
                "CenterX_mm": tx,
                "CenterY_mm": ty,
                "CenterZ_mm": -516.5,
            },
        )
        contained.append(drop)

    # -------------------------------------------------------------------------
    # K. Dynamic Geometry-Derived Clearances & Hall-Level Property Set
    # -------------------------------------------------------------------------
    total_mep_mm = ct_total_mm + bw_total_mm + chw_total_mm
    min_pdu_horiz_mm = min(d["horizontal_clearance_to_nearest_chw_insulated_mm"] for d in pdu_diag)
    col_bboxes = [
        (cx - 300.0, cy - 300.0, 0.0, cx + 300.0, cy + 300.0, 3050.0)
        for _, _, cx, cy in COLUMNS_MM
    ]
    all_mep_bboxes = bw_bboxes + ct_bboxes + chw_ins_bboxes
    other_mep_bboxes = bw_bboxes + ct_bboxes
    non_chw_underfloor_bboxes = other_mep_bboxes + proxy_bboxes

    min_mep_to_col_xy_mm = min(
        bbox_xy_gap_mm(mb, cb) for mb in all_mep_bboxes for cb in col_bboxes
    )
    min_proxy_to_col_xy_mm = min(
        bbox_xy_gap_mm(pb, cb) for pb in proxy_bboxes for cb in col_bboxes
    )
    min_chw_ins_to_other_mep_3d_mm = min(
        bbox_3d_gap_mm(cb, ob) for cb in chw_ins_bboxes for ob in other_mep_bboxes
    )
    min_chw_ins_to_other_mep_xy_mm = min(
        bbox_xy_gap_mm(cb, ob) for cb in chw_ins_bboxes for ob in other_mep_bboxes
    )
    min_chw_ins_to_all_non_chw_3d_mm = min(
        bbox_3d_gap_mm(cb, ob) for cb in chw_ins_bboxes for ob in non_chw_underfloor_bboxes
    )
    min_chw_ins_to_all_non_chw_xy_mm = min(
        bbox_xy_gap_mm(cb, ob) for cb in chw_ins_bboxes for ob in non_chw_underfloor_bboxes
    )
    chw_ins_bot_mm = CHW_ZC_MM - CHW_JACKET_R_MM
    min_bw_panel_clr_mm = -35.0 - bw_top_mm
    min_ceil_spr_clr_mm = 3024.6 - bw_top_mm
    min_aisle_spr_clr_mm = 1890.0 - bw_top_mm
    max_crah_2d_mm = max(d2 for _, _, _, _, d2, _ in crah_records)
    max_crah_3d_mm = max(d3 for _, _, _, _, _, d3 in crah_records)
    chw_entry_dist_mm = min(segment_centerline_dist_2d(s, *SERVICE_ENTRY_MM) for s in CHW_SEGMENTS)
    bw_entry_dist_mm = min(segment_centerline_dist_2d(s, *SERVICE_ENTRY_MM) for s in BW_SEGMENTS)
    ct_entry_dist_mm = min(segment_centerline_dist_2d(s, *SERVICE_ENTRY_MM) for s in CT_SEGMENTS)

    hall_props = {
        "ProjectName": "Meridian Data Center",
        "ProjectNumber": "MDC-2026-014",
        "Building": "Phase 1",
        "HallName": "Data Hall 1",
        "FloorArea_m2": 577.44,
        "RoomMaxX_mm": 27000.0,
        "RoomMaxY_mm": 24000.0,
        "CutoutWidth_mm": 8400.0,
        "CutoutDepth_mm": 8400.0,
        "TilePitch_mm": 600.0,
        "StructuralGridPitch_mm": 7200.0,
        "StructuralGridOffset_mm": 150.0,
        "FinishedFloorElevation_mm": 0.0,
        "StructuralSlabElevation_mm": -600.0,
        "AccessFloorThickness_mm": 35.0,
        "UnderFloorPlenumClearDepth_mm": 565.0,
        "UnderFloorPathwayZoneHeight_mm": 545.0,
        "UnderFloorPathwayTopLimit_mm": -55.0,
        "MinClearHeight_mm": 2600.0,
        "CeilingSoffitElevation_mm": 3050.0,
        "CeilingSprinklerDeflector_mm": 3024.6,
        "SprinklerStandoff_mm": 460.0,
        "SprinklerKeepClearPlane_mm": 2564.6,
        "OverheadPathwayZoneAvailable": False,
        "ServiceEntryX_mm": SERVICE_ENTRY_MM[0],
        "ServiceEntryY_mm": SERVICE_ENTRY_MM[1],
        "RackCount": 94,
        "CRAHCount": 16,
        "PDUCount": 4,
        "ColumnCount": 8,
        "SprinklerCount": 104,
        "CeilingSprinklerCount": 94,
        "InAisleSprinklerCount": 10,
        "BuswaySupportCount": sup_idx,
        "BuswayMaxUnsupportedSpan_mm": round(max_unsupported_span_mm, 2),
        "ServiceTerminationCount": term_count,
        "CT_UnderFloorLength_mm": round(ct_total_mm, 2),
        "CT_OverheadLength_mm": 0.0,
        "CT_TotalLength_mm": round(ct_total_mm, 2),
        "BW_UnderFloorLength_mm": round(bw_total_mm, 2),
        "BW_OverheadLength_mm": 0.0,
        "BW_TotalLength_mm": round(bw_total_mm, 2),
        "CHW_UnderFloorLength_mm": round(chw_total_mm, 2),
        "CHW_OverheadLength_mm": 0.0,
        "CHW_TotalLength_mm": round(chw_total_mm, 2),
        "TotalMEP_UnderFloorLength_mm": round(total_mep_mm, 2),
        "TotalMEP_OverheadLength_mm": 0.0,
        "TotalMEP_Length_mm": round(total_mep_mm, 2),
        "MinTrayBuswaySeparation_mm": round(global_min_ct_bw_sep_mm, 2),
        "MinMEPToColumnXYClearance_mm": round(min_mep_to_col_xy_mm, 2),
        "MinCHWInsulatedToOtherMEP3D_mm": round(min_chw_ins_to_other_mep_3d_mm, 2),
        "MinCHWInsulatedToOtherMEPXY_mm": round(min_chw_ins_to_other_mep_xy_mm, 2),
        "MinCeilingSprinklerClearance_mm": round(min_ceil_spr_clr_mm, 2),
        "MinInAisleSprinklerClearance_mm": round(min_aisle_spr_clr_mm, 2),
        "MinPDUVerticalClearanceToCHW_mm": round(1959.0 - chw_ins_top_mm, 2),
        "MinPDUHorizontalClearanceToCHW_mm": round(min_pdu_horiz_mm, 2),
    }
    set_pset(storey, "Pset_DCM_Hall", hall_props)
    set_pset(space, "Pset_DCM_Hall", hall_props)

    # Spatial containment & system assignments (keep 3 MEP distribution systems pure route segments)
    ifcopenshell.api.run("spatial.assign_container", model, relating_structure=storey, products=contained)
    ifcopenshell.api.run("system.assign_system", model, system=sys_ct, products=ct_elems)
    ifcopenshell.api.run("system.assign_system", model, system=sys_bw, products=bw_elems)
    ifcopenshell.api.run("system.assign_system", model, system=sys_chw, products=chw_elems)
    ifcopenshell.api.run("system.assign_system", model, system=sys_fp, products=fp_elems)

    # Deterministic GUIDs and header metadata for reproducible output
    assign_deterministic_guids(model)

    out_file = Path(out_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    model.write(str(out_file))

    # -------------------------------------------------------------------------
    # L. Write Drawing-Note Reconciliation Log (output/reconciliation.json)
    # -------------------------------------------------------------------------
    reconciliation = {
        "project": {
            "name": "Meridian Data Center",
            "phase": "Phase 1",
            "hall": "Data Hall 1",
            "project_number": "MDC-2026-014",
            "ifc_output": out_file.name,
            "units": "MILLIMETRES",
        },
        "routing_summary": {
            "strategy": "100% under-floor planar zero-crossing 3-service network (Z in [-589.15, -63.0] mm)",
            "overhead_pathway_zone_available": False,
            "reason_no_overhead_zone": (
                "A-602 Detail 4 / A-301 Section 1: Ceiling soffit +3050 mm, deflector at +3024.6 mm "
                "(-25.4 mm), 460 mm NFPA 13/TIA-942 standoff drops keep-clear plane to +2564.6 mm < "
                "+2600.0 mm minimum clear height. All three services route in the 545 mm under-floor "
                "pathway zone (Z in [-600.0, -55.0] mm) with zero XY crossings between services."
            ),
            "length_split_mm": {
                "telecom_cable_tray_CT1": {
                    "under_floor_mm": round(ct_total_mm, 2),
                    "overhead_mm": 0.0,
                    "clear_height_band_0_to_2600_mm": 0.0,
                    "total_mm": round(ct_total_mm, 2),
                    "segments": len(CT_SEGMENTS),
                    "z_range_mm": [CT_ZC_MM - CT_HEIGHT_MM / 2.0, CT_ZC_MM + CT_HEIGHT_MM / 2.0],
                },
                "power_busway_BW1": {
                    "under_floor_mm": round(bw_total_mm, 2),
                    "overhead_mm": 0.0,
                    "clear_height_band_0_to_2600_mm": 0.0,
                    "total_mm": round(bw_total_mm, 2),
                    "segments": len(BW_SEGMENTS),
                    "z_range_mm": [BW_ZC_MM - BW_HEIGHT_MM / 2.0, BW_ZC_MM + BW_HEIGHT_MM / 2.0],
                },
                "chilled_water_CHW1": {
                    "under_floor_mm": round(chw_total_mm, 2),
                    "overhead_mm": 0.0,
                    "clear_height_band_0_to_2600_mm": 0.0,
                    "total_mm": round(chw_total_mm, 2),
                    "segments": len(CHW_SEGMENTS),
                    "bare_z_range_mm": [round(CHW_ZC_MM - CHW_BARE_R_MM, 2), round(CHW_ZC_MM + CHW_BARE_R_MM, 2)],
                    "insulated_astm_c585_z_range_mm": [round(CHW_ZC_MM - CHW_JACKET_R_MM, 2), round(CHW_ZC_MM + CHW_JACKET_R_MM, 2)],
                },
                "total_all_services_mm": round(total_mep_mm, 2),
            },
            "achieved_clearances_mm": {
                "min_tray_to_busway_separation_mm": round(global_min_ct_bw_sep_mm, 2),
                "tray_to_busway_required_mm": 300.0,
                "cross_service_xy_crossings": 0,
                "min_mep_to_column_xy_mm": round(min_mep_to_col_xy_mm, 2),
                "min_proxy_to_column_xy_mm": round(min_proxy_to_col_xy_mm, 2),
                "min_chw_astm_jacket_to_other_mep_3d_mm": round(min_chw_ins_to_other_mep_3d_mm, 2),
                "min_chw_astm_jacket_to_other_mep_xy_mm": round(min_chw_ins_to_other_mep_xy_mm, 2),
                "min_chw_astm_jacket_to_all_non_chw_3d_mm": round(min_chw_ins_to_all_non_chw_3d_mm, 2),
                "min_chw_astm_jacket_to_all_non_chw_xy_mm": round(min_chw_ins_to_all_non_chw_xy_mm, 2),
                "min_bw_to_panel_underside_mm": round(min_bw_panel_clr_mm, 2),
                "min_ct_to_panel_underside_mm": round(-35.0 - ct_top_mm, 2),
                "min_chw_astm_to_slab_mm": round(chw_ins_bot_mm - (-600.0), 2),
                "sprinkler_vertical_clearances": spr_diag_summary,
                "pdu_clearances_to_chw": pdu_diag,
                "crah_distances_to_chw_mm": [
                    {
                        "tag": tag,
                        "row": rname,
                        "distance_2d_mm": round(d2, 2),
                        "distance_3d_z1000_mm": round(d3, 2),
                    }
                    for tag, _, _, rname, d2, d3 in crah_records
                ],
            },
            "supports_and_terminations": {
                "busway_supports_count": sup_idx,
                "busway_max_allowed_span_mm": 1500.0,
                "busway_achieved_max_span_mm": round(max_unsupported_span_mm, 2),
                "terminations_total": term_count,
                "chw_taps": 16,
                "busway_taps": 8,
                "tray_drops": 8,
            },
        },
        "drawing_notes_reconciled": [
            {
                "sheet": "A-101",
                "note": "Room outline 27000 x 24000 mm with NE 8400 x 8400 mm no-slab cutout (Keyed Note 1)",
                "value_mm": [27000.0, 24000.0, 8400.0, 8400.0],
                "application": "Applied to ACCESS-FLOOR IfcSlab L-shaped polygon (area 577.44 m2); Column C3 omitted inside cutout.",
            },
            {
                "sheet": "A-101",
                "note": "Access floor tile grid 600 mm, origin at SW internal corner (Plan Note 3)",
                "value_mm": 600.0,
                "application": "Applied as coordinate system origin (0,0,0) and tile addressing for all racks, CRAHs, and PDUs.",
            },
            {
                "sheet": "A-101",
                "note": "Structural grid 7200 mm pitch offset 150 mm from tile grid (A/B/C = 7050/14250/21450; 1/2/3 = 7050/14250/21450)",
                "value_mm": [7050.0, 7200.0, 150.0],
                "application": "8 structural columns (600x600x3050 mm) modeled on exact grid intersections; omitted -600 bays in Rows B & C preserve column clearance.",
            },
            {
                "sheet": "A-101",
                "note": "Row centerlines Y = 3000, 5935, 8400, 11335 mm; cross-aisle 1200 mm clear re-registering east halves at X = 12600 mm (Plan Notes 2, 5)",
                "value_mm": [3000.0, 5935.0, 8400.0, 11335.0, 1200.0, 12600.0],
                "application": "All 94 racks and 12 in-row CRAHs accumulated west-to-east from X = 1800 and re-registered at X = 12600; 100% tile-address match with A-601.",
            },
            {
                "sheet": "A-101",
                "note": "West service strip 1800 mm clear of cabinets (Keyed Note 2); PDU front flush with served row front (Plan Note 8)",
                "value_mm": 1800.0,
                "application": "BW-1 west spine (X=1000) and CHW-1 west-outer spine (X=300) routed inside west service strip; all 4 PDUs placed flush with row fronts.",
            },
            {
                "sheet": "A-301",
                "note": "Finished floor +/-0, structural slab -600 mm, access floor panel 35 mm thick, 565 mm plenum clear (Section 1, Detail 2, Note 6)",
                "value_mm": [0.0, -600.0, 35.0, 565.0],
                "application": f"ACCESS-FLOOR modeled strictly as 35 mm panel Z in [-35.0, 0.0]; all under-floor MEP kept inside Z in [{chw_ins_bot_mm:.2f}, {bw_top_mm:.1f}].",
            },
            {
                "sheet": "A-301",
                "note": "Top of any under-floor pathway >= 20 mm below underside of 35 mm floor panel per ANSI/TIA-942-B 8.6.2 (Section Note 3, Detail 2)",
                "value_mm": 20.0,
                "application": f"Enforced Z_top <= -55.0 mm; achieved highest under-floor service BW-1 at Z_top = {bw_top_mm:.1f} mm ({min_bw_panel_clr_mm:.1f} mm clear below panel underside).",
            },
            {
                "sheet": "A-301",
                "note": "Minimum clear height 2600 mm AFF per ANSI/TIA-942; ceiling soffit +3050 mm; sprinkler deflector 25.4 mm below soffit (+3024.6 mm) with 460 mm keep-clear below (Section 1)",
                "value_mm": [2600.0, 3050.0, 25.4, 3024.6, 460.0],
                "application": "Zero MEP segments placed in [0, 2600) or overhead; 100% routed under-floor per A-602 Detail 4.",
            },
            {
                "sheet": "A-301",
                "note": "Structural columns run from finished floor (+/-0) to soffit (+3050 mm) and are hard obstructions at every elevation (Section Note 4)",
                "value_mm": 3050.0,
                "application": (
                    f"Columns modeled Z in [0, 3050]; all under-floor MEP routes also kept >= {min_mep_to_col_xy_mm:.2f} mm "
                    f"horizontally clear of every column XY footprint (and all under-floor support/termination proxies >= {min_proxy_to_col_xy_mm:.2f} mm clear)."
                ),
            },
            {
                "sheet": "A-301",
                "note": "Containment roof 1530 mm wide, 55.5 mm thick, underside +2000 mm; in-aisle sprinkler deflector +1890 mm (110 mm drop) (Detail 3)",
                "value_mm": [1530.0, 55.5, 2000.0, 1890.0, 110.0],
                "application": "4 CAC-BC roof panels modeled Z in [2000.0, 2055.5]; 10 in-aisle sprinklers modeled Z in [1890.0, 2000.0] beneath containment roofs.",
            },
            {
                "sheet": "A-601",
                "note": "94 cabinets (44 C1 600x1200, 44 C2 600x1070, 2 N1 800x1200, 4 N2 800x1070; all 2000 H, 42U, 8 kW, 1363 kg)",
                "value_mm": [600.0, 800.0, 1070.0, 1200.0, 2000.0],
                "application": "All 94 racks modeled as IfcFurniture/USERDEFINED/Rack with exact schedule sizes, tile addresses, and facing rotations about footprint centers.",
            },
            {
                "sheet": "A-601",
                "note": "16 CRAHs: 4 perimeter (1200x900x2000, 100 kW, DN100, NORTH) + 12 in-row (600x1200/1070x2000, 50 kW, DN50)",
                "value_mm": [1200.0, 900.0, 600.0, 1070.0, 2000.0],
                "application": f"All 16 CRAHs modeled as IfcUnitaryEquipment/AIRHANDLER/CRAH; CHW-1 serves all 16 within <= {max_crah_2d_mm:.2f} mm 2D (<= {max_crah_3d_mm:.2f} mm 3D).",
            },
            {
                "sheet": "A-601",
                "note": "4 PDUs (762x813x1959 mm, 225 kVA, 900 mm front working space)",
                "value_mm": [762.0, 813.0, 1959.0, 900.0],
                "application": "All 4 PDUs modeled as IfcElectricDistributionBoard/DISTRIBUTIONBOARD/PDU at exact A-101/A-601/E-101 positions and facings.",
            },
            {
                "sheet": "A-602",
                "note": "Cold-aisle containment CAC-BC: 4 roof panels (1530 x 55.5 @ 2000 underside), 4 end doors (60 x 2055.5)",
                "value_mm": [1530.0, 55.5, 2000.0, 60.0, 2055.5],
                "application": "Modeled as 4 IfcPlate (ContainmentRoof) and 4 IfcDoor (ContainmentDoor) split cleanly at Columns A1, B1 and cross-aisle.",
            },
            {
                "sheet": "A-602",
                "note": "Pathway sections: CT-1 683x127 (300 mm from power), BW-1 128x147 (support 1500 max), CHW-1 DN100 OD 114.3 (insulate 25 min); all permitted OVERHEAD OR PLENUM",
                "value_mm": [683.0, 127.0, 300.0, 128.0, 147.0, 1500.0, 114.3, 25.0],
                "application": "Exact section sizes applied; all 3 routed in under-floor plenum per Detail 4 ('NO OVERHEAD PATHWAY ZONE IN THIS HALL').",
            },
            {
                "sheet": "M-101",
                "note": "CHW entry at West wall Y = 12470 mm; DN100 bare OD 114.3 mm, insulate 25 mm min per ASHRAE 90.1 Table 6.8.3-2 -> ASTM C585 jacket OD 168.3 mm coordinated for clash (Notes 3, 4)",
                "value_mm": [12470.0, 114.3, 25.0, 168.3],
                "application": (
                    f"CHW-1 enters at (0, 12000) ({chw_entry_dist_mm:.1f} mm from entry), reaches all 16 CRAHs and all 4 rows, "
                    f"and maintains >= {min_chw_ins_to_all_non_chw_3d_mm:.2f} mm 3D clearance (>= {min_chw_ins_to_all_non_chw_xy_mm:.2f} mm XY clearance) "
                    f"around the full 168.3 mm ASTM C585 jacket to all other MEP and under-floor elements."
                ),
            },
            {
                "sheet": "M-101",
                "note": "No piping within 1800 mm dedicated electrical space over any PDU per NFPA 70 110.26(E) (Note 5); 914 mm in-row CRAH service clearance (Detail 2)",
                "value_mm": [1800.0, 914.0],
                "application": f"CHW-1 routed entirely under-floor (Z_ins <= {chw_ins_top_mm:.2f} mm) AND >= {min_pdu_horiz_mm:.2f} mm horizontally clear of all 4 PDU footprints.",
            },
            {
                "sheet": "E-101",
                "note": "Busway feed + telecom riser entry at West wall Y = 12470 mm; BW-1 128x147 supported at 1500 mm max per NFPA 70 Art. 368 (Notes 3, 4)",
                "value_mm": [12470.0, 128.0, 147.0, 1500.0],
                "application": f"BW-1 enters at (0, 12205) ({bw_entry_dist_mm:.1f} mm from entry); {sup_idx} BuswaySupport stanchions placed at <= {round(max_unsupported_span_mm, 1)} mm max unsupported span.",
            },
            {
                "sheet": "E-101",
                "note": "CT-1 683x127 (610 nominal ladder); maintain 300 mm clear between telecom tray and busway on at least one axis per ANSI/TIA-942 7.3.1 Table 2 (Notes 5, 6)",
                "value_mm": [683.0, 127.0, 610.0, 300.0],
                "application": f"Planar non-crossing routing achieves 0 XY crossings and minimum CT-1 to BW-1 separation = {round(global_min_ct_bw_sep_mm, 2)} mm (>= 300.0 mm).",
            },
            {
                "sheet": "E-101",
                "note": "1800 mm dedicated space above each PDU (NFPA 70 110.26(E)); 900 mm working space clear at every PDU front (NFPA 70 110.26(A)) (Notes 7, 8)",
                "value_mm": [1800.0, 900.0],
                "application": "Zero piping above or under any PDU footprint; all PDU working spaces above finished floor completely clear of equipment.",
            },
            {
                "sheet": "F-101",
                "note": "94 ceiling heads (1250 mm from walls, 2500 mm typical, 7 wall/column relocations) + 10 in-aisle heads under CAC-BC (> 1200 mm obstruction per NFPA 13 10.2.7.4.2); 460 mm keep-clear below deflectors; no sprinklers below access floor (Notes 1-8)",
                "value_mm": [1250.0, 2500.0, 1200.0, 460.0, 1500.0, 2300.0],
                "application": f"All 104 heads modeled at exact F-101 coordinates and A-301 elevations; 100% under-floor MEP routing guarantees >= {min_ceil_spr_clr_mm:.1f} mm vertical clearance below ceiling heads and >= {min_aisle_spr_clr_mm:.1f} mm below in-aisle heads.",
            },
        ],
    }

    recon_path = out_file.with_name("reconciliation.json")
    recon_path.write_text(json.dumps(reconciliation, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    build_model(OUT_PATH)
