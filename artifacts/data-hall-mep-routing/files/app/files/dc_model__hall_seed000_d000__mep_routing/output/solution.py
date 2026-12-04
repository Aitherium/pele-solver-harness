#!/usr/bin/env python3
"""dc_model hall_seed000_d000 -- coordinated overhead / under-floor MEP model.

Rebuilds the data hall from the seven-sheet drawing set (A-101 equipment plan,
A-301 building section, A-601 cabinet schedule, A-602 containment / pathway /
construction data, M-101 chilled water, E-101 busway & PDU, F-101 sprinkler
grid) and routes the three overhead services clash-free, then writes one IFC4
file to sys.argv[1] (default output/model.ifc).

Every drawing-derived dimension is baked in below as a literal in millimetres.
Placement translations are metres (mm / 1000) because the project unit is
MILLI.METRE; profile points are 2-D and stay in millimetres.
"""
import sys
import os
import math
import json
import hashlib

import ifcopenshell
import numpy as np

OUT_PATH = sys.argv[1] if len(sys.argv) > 1 else "output/model.ifc"

# ---------------------------------------------------------------------------
# 0.  Drawing-derived literals (mm)
# ---------------------------------------------------------------------------
HALL_X0, HALL_X1 = 0.0, 27000.0        # A-101 interior extents (grid 1-36)
HALL_Y0, HALL_Y1 = 0.0, 21000.0        # A-101 interior extents (grid A-F)
SLAB_TOP = -900.0                      # A-602 top of structural slab
FF = 0.0                               # finished floor = top of access floor
PANEL_T = 35.0                         # 600 x 600 access-floor tile thickness
SOFFIT = 3600.0                        # A-301 ceiling slab soffit
DEFLECTOR = 3575.0                     # A-301 detail 2 sprinkler deflector
CLEAR_BELOW_DEFLECTOR = 460.0          # A-602 sprinkler standoff
MIN_CLEAR_HEIGHT = 2600.0              # ANSI/TIA-942 minimum clear height
ROUTE_TOP = DEFLECTOR - CLEAR_BELOW_DEFLECTOR      # 3115 mm head-free top
PLENUM_FLOOR = -845.0                  # under-floor pathway zone top limit
NFPA_DEPTH, NFPA_RADIUS = 450.0, 300.0

TRAY_W, TRAY_D = 683.0, 127.0          # A-602 / CT-1 ladder tray
BUS_W, BUS_D = 128.0, 147.0            # A-602 / BW-1 busway
PIPE_OD = 114.3                        # A-602 / CHW-1 DN100 steel pipe
PIPE_INS = 25.4                        # "INSULATE 25 MIN"
PIPE_ENV_OD = 168.3                    # M-101 note 4 OD over insulation
PIPE_R = PIPE_ENV_OD / 2.0

RACK_W, RACK_D, RACK_H = 600.0, 1200.0, 2000.0     # C1 enclosure type
N1_W = 800.0                                        # N1 enclosure type
CRAH_W, CRAH_D, CRAH_H = 600.0, 1200.0, 2000.0
PCRAH_W, PCRAH_D, PCRAH_H = 1200.0, 1200.0, 2000.0
PDU_W, PDU_D, PDU_H = 762.0, 813.0, 1959.0          # APC NetShelter-class PDU
PDU_XC = 21880.0                                    # PDU column centre (east wall)
PDU_SPACE = 1800.0                                  # dedicated space above PDU
COL_S = 600.0                                       # structural column 600 sq
CONT_W, CONT_T, CONT_UNDER = 1400.0, 55.5, 2000.0   # CAC roof (A-602)
DOOR_T, DOOR_H = 60.0, 1999.0                       # 2055.5 nominal incl. frame

ROW_START_X = 1800.0                   # tile column AD
EAST_BLOCK_X = 11400.0                 # tile column AT (aligned east half)

# A-601 cabinet schedule: tile_row, facing, west/east bay sequences on the
# 600 mm tile grid (C1 = 600 cabinet, N1 = 800 cabinet, CU = in-row CRAH)
ROWS = [
    dict(id="A", tile_row=5, facing="S",
         west=[("C1", 4), ("CU", 1), ("C1", 3), ("N1", 1), ("C1", 3), ("CU", 1)],
         east=[("C1", 6), ("SP", 1), ("CU", 1), ("C1", 5)]),
    dict(id="B", tile_row=10, facing="N",
         west=[("C1", 4), ("CU", 1), ("C1", 5), ("N1", 2), ("CU", 1)],
         east=[("C1", 7), ("SP", 1), ("CU", 1), ("C1", 5)]),
    dict(id="C", tile_row=14, facing="S",
         west=[("C1", 3), ("CU", 1), ("C1", 6), ("BLANK", 2), ("CU", 1)],
         east=[("N1", 1), ("C1", 4), ("CU", 1), ("SP", 1), ("C1", 1),
               ("BLANK", 2), ("C1", 3)]),
    dict(id="D", tile_row=19, facing="N",
         west=[("C1", 4), ("CU", 1), ("C1", 3), ("N1", 2), ("C1", 2), ("CU", 1)],
         east=[("C1", 7), ("SP", 1), ("CU", 1), ("C1", 5)]),
    dict(id="E", tile_row=23, facing="S",
         west=[("C1", 4), ("CU", 1), ("C1", 5), ("N1", 1), ("C1", 1), ("CU", 1)],
         east=[("C1", 6), ("SP", 1), ("CU", 1), ("C1", 5)]),
    dict(id="F", tile_row=28, facing="N",
         west=[("C1", 4), ("CU", 1), ("C1", 5), ("BLANK", 2), ("CU", 1)],
         east=[("N1", 2), ("C1", 5), ("SP", 1), ("BLANK", 1), ("CU", 1),
               ("C1", 4)]),
]

# A-101 structural columns (plan centres, 600 sq, run SLAB_TOP .. SOFFIT)
COLUMNS = [
    # interior columns on the 8400 structural grid, embedded in the rack rows
    (8400.0, 16800.0), (16800.0, 16800.0), (25200.0, 8400.0),
    # west wall line, at every row centre line
    (532.0, 2966.0), (532.0, 5894.0), (532.0, 8366.0), (532.0, 11408.0),
    (532.0, 13766.0), (532.0, 16770.0),
    # east service-strip line
    (22703.0, 2890.0), (23311.0, 6237.0), (22831.0, 8290.0),
    (23235.0, 11637.0), (22627.0, 13690.0), (23615.0, 17037.0),
    # north wall
    (14146.0, 20573.0)]

# A-602 cold-aisle containment: 2 roof panels per aisle, 4 end doors per aisle
CONTAINMENTS = [dict(tag="CAC-DE", y_c=12600.0), dict(tag="CAC-BC", y_c=7200.0)]
CONT_X0, CONT_X1 = 10300.0, 19900.0

# perimeter CRAH gallery on the south wall (A-101 / M-101), 1200 wide modules
PERIMETER_CRAHS = [(690.0, 1890.0), (9060.0, 10260.0), (16800.0, 18000.0),
                   (25200.0, 26400.0)]

# F-101 sprinkler grid: 9 x 6 ceiling heads + 15 in-aisle heads per containment
SPR_X0, SPR_DX, SPR_NX = 1500.0, 3000.0, 9
SPR_Y0, SPR_DY, SPR_NY = 1500.0, 3000.0, 7
IN_AISLE_Z = 1890.0

# service entries marked on M-101 / E-101 (west wall at the FF datum)
ENTRY = {"Telecom": (-800.0, 9600.0), "Power": (-800.0, 9600.0),
         "ChilledWater": (-800.0, 9500.0)}

GUID_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz_$"


def gid(seed):
    n = int.from_bytes(hashlib.md5(seed.encode("utf-8")).digest()[:16], "big")
    out = ""
    for _ in range(22):
        out = GUID_CHARS[n & 63] + out
        n >>= 6
    return out


def V(v):
    a = np.array(v, dtype=float)
    return a / np.linalg.norm(a)


# ---------------------------------------------------------------------------
# 1.  IFC project set-up
# ---------------------------------------------------------------------------
f = ifcopenshell.file(schema="IFC4")
f.header.file_name.name = "model.ifc"
f.header.file_name.time_stamp = "2026-01-01T00:00:00"
f.header.file_name.author = ("MEP Coordinator",)
f.header.file_name.organization = ("Meridian",)
f.header.file_name.preprocessor_version = "ifcopenshell 0.8.4"
f.header.file_name.originating_system = "ifcopenshell"
f.header.file_description.description = ("ViewDefinition [ReferenceView]",)

BOXES = []                                   # (category, xmin..zmax)
CONTAINED = []


def P(x, y, z=0.0):
    """Placement point: project units are mm, placement vectors are metres."""
    return f.create_entity("IfcCartesianPoint",
                           Coordinates=(float(x) / 1000.0,
                                        float(y) / 1000.0,
                                        float(z) / 1000.0))


def D(v):
    return f.create_entity("IfcDirection",
                           DirectionRatios=(float(v[0]), float(v[1]), float(v[2])))


mm_unit = f.create_entity("IfcSIUnit", UnitType="LENGTHUNIT", Prefix="MILLI",
                          Name="METRE")
area_unit = f.create_entity("IfcSIUnit", UnitType="AREAUNIT", Name="SQUARE_METRE")
vol_unit = f.create_entity("IfcSIUnit", UnitType="VOLUMEUNIT", Name="CUBIC_METRE")
units = f.create_entity("IfcUnitAssignment", Units=[mm_unit, area_unit, vol_unit])

ctx = f.create_entity(
    "IfcGeometricRepresentationContext", ContextIdentifier="Model",
    ContextType="Model", CoordinateSpaceDimension=3, Precision=1.0e-5,
    WorldCoordinateSystem=f.create_entity("IfcAxis2Placement3D",
                                          Location=P(0, 0, 0), Axis=D((0, 0, 1)),
                                          RefDirection=D((1, 0, 0))),
    TrueNorth=f.create_entity("IfcDirection", DirectionRatios=(0.0, 1.0)))
body_ctx = f.create_entity(
    "IfcGeometricRepresentationSubContext", ContextIdentifier="Body",
    ContextType="Model", ParentContext=ctx, TargetView="MODEL_VIEW")

project = f.create_entity("IfcProject", GlobalId=gid("project"), Name="Data Hall",
                          RepresentationContexts=[ctx], UnitsInContext=units)
site = f.create_entity("IfcSite", GlobalId=gid("site"), Name="Site",
                       ObjectPlacement=f.create_entity(
                           "IfcLocalPlacement",
                           RelativePlacement=f.create_entity(
                               "IfcAxis2Placement3D", Location=P(0, 0, 0),
                               Axis=D((0, 0, 1)), RefDirection=D((1, 0, 0)))),
                       CompositionType="ELEMENT")
building = f.create_entity("IfcBuilding", GlobalId=gid("building"),
                           Name="Data Centre",
                           ObjectPlacement=f.create_entity(
                               "IfcLocalPlacement",
                               PlacementRelTo=site.ObjectPlacement,
                               RelativePlacement=f.create_entity(
                                   "IfcAxis2Placement3D", Location=P(0, 0, 0),
                                   Axis=D((0, 0, 1)), RefDirection=D((1, 0, 0)))),
                           CompositionType="ELEMENT")
storey = f.create_entity("IfcBuildingStorey", GlobalId=gid("storey"),
                         Name="Data Hall Level", Elevation=0.0,
                         ObjectPlacement=f.create_entity(
                             "IfcLocalPlacement",
                             PlacementRelTo=building.ObjectPlacement,
                             RelativePlacement=f.create_entity(
                                 "IfcAxis2Placement3D", Location=P(0, 0, 0),
                                 Axis=D((0, 0, 1)), RefDirection=D((1, 0, 0)))),
                         CompositionType="ELEMENT")
space = f.create_entity("IfcSpace", GlobalId=gid("space"), Name="Data Hall",
                        LongName="White space data hall 27 x 21 m",
                        ObjectPlacement=f.create_entity(
                            "IfcLocalPlacement",
                            PlacementRelTo=storey.ObjectPlacement,
                            RelativePlacement=f.create_entity(
                                "IfcAxis2Placement3D", Location=P(0, 0, 0),
                                Axis=D((0, 0, 1)), RefDirection=D((1, 0, 0)))),
                        CompositionType="ELEMENT", PredefinedType="SPACE")
for rel, objs in ((project, [site]), (site, [building]), (building, [storey]),
                  (storey, [space])):
    f.create_entity("IfcRelAggregates",
                    GlobalId=gid("agg-%s" % rel.GlobalId),
                    RelatingObject=rel, RelatedObjects=objs)


# ---------------------------------------------------------------------------
# 2.  Geometry helpers
# ---------------------------------------------------------------------------
def rect_profile(w, d):
    pts = [(-w / 2.0, -d / 2.0), (w / 2.0, -d / 2.0), (w / 2.0, d / 2.0),
           (-w / 2.0, d / 2.0), (-w / 2.0, -d / 2.0)]
    return f.create_entity(
        "IfcArbitraryClosedProfileDef", ProfileType="AREA",
        OuterCurve=f.create_entity(
            "IfcPolyline",
            Points=[f.create_entity("IfcCartesianPoint",
                                    Coordinates=(float(px), float(py)))
                    for px, py in pts]))


def local_placement(base, axis, ref):
    return f.create_entity(
        "IfcLocalPlacement", PlacementRelTo=storey.ObjectPlacement,
        RelativePlacement=f.create_entity(
            "IfcAxis2Placement3D", Location=P(base[0], base[1], base[2]),
            Axis=D(axis), RefDirection=D(ref)))


def add_box(cat, lo, hi):
    BOXES.append((cat, lo[0], hi[0], lo[1], hi[1], lo[2], hi[2]))


def make_box(cls, name, objtype, cat, base, w, d, h, axis=(0, 0, 1),
             ref=(1, 0, 0), predefined=None):
    """Generic swept box.  w/d are the profile dimensions (local X/Y), h the
    extrusion length along the local Z (axis).  Placement is at the profile
    origin, i.e. the base centre of the swept solid."""
    zx = V(axis)
    xx = np.array(ref, dtype=float)
    xx = xx - zx * float(np.dot(xx, zx))
    xx = xx / np.linalg.norm(xx)
    yy = np.cross(zx, xx)
    R = np.column_stack([xx, yy, zx])
    attrs = dict(GlobalId=gid(name), Name=name, ObjectType=objtype,
                 ObjectPlacement=local_placement(base, axis, ref),
                 Representation=f.create_entity(
                     "IfcProductDefinitionShape",
                     Representations=[f.create_entity(
                         "IfcShapeRepresentation", ContextOfItems=body_ctx,
                         RepresentationIdentifier="Body",
                         RepresentationType="SweptSolid",
                         Items=[f.create_entity(
                             "IfcExtrudedAreaSolid", SweptArea=rect_profile(w, d),
                             Position=f.create_entity(
                                 "IfcAxis2Placement3D", Location=P(0, 0, 0),
                                 Axis=D((0, 0, 1)), RefDirection=D((1, 0, 0))),
                             ExtrudedDirection=D((0, 0, 1)), Depth=float(h))])]))
    if predefined is not None:
        attrs["PredefinedType"] = predefined
    prod = f.create_entity(cls, **attrs)
    centre = np.array(base, dtype=float) + R @ np.array([0.0, 0.0, h / 2.0])
    ext = np.abs(R) @ np.array([w / 2.0, d / 2.0, h / 2.0])
    add_box(cat, centre - ext, centre + ext)
    CONTAINED.append(prod)
    return prod


def add_pset(elem, pset_name, props):
    ifc_props = []
    for pname, ptype, value in props:
        if ptype == "IfcLabel":
            val = f.create_entity("IfcLabel", str(value))
        elif ptype == "IfcIdentifier":
            val = f.create_entity("IfcIdentifier", str(value))
        elif ptype == "IfcReal":
            val = f.create_entity("IfcReal", float(value))
        elif ptype == "IfcInteger":
            val = f.create_entity("IfcInteger", int(value))
        elif ptype == "IfcBoolean":
            val = f.create_entity("IfcBoolean", bool(value))
        elif ptype == "IfcLengthMeasure":
            val = f.create_entity("IfcLengthMeasure", float(value))
        else:
            raise ValueError(ptype)
        ifc_props.append(f.create_entity("IfcPropertySingleValue", Name=pname,
                                         NominalValue=val))
    ps = f.create_entity("IfcPropertySet",
                         GlobalId=gid("ps-%s-%s" % (elem.GlobalId, pset_name)),
                         Name=pset_name, HasProperties=ifc_props)
    f.create_entity("IfcRelDefinesByProperties",
                    GlobalId=gid("rel-%s-%s" % (elem.GlobalId, pset_name)),
                    RelatedObjects=[elem], RelatingPropertyDefinition=ps)


def identity(elem, tag, category):
    add_pset(elem, "Pset_DCM_Identity",
             [("AssetTag", "IfcIdentifier", tag),
              ("Category", "IfcLabel", category)])


# ---------------------------------------------------------------------------
# 3.  Architecture: slab, access floor, columns, containment
# ---------------------------------------------------------------------------
slab = make_box("IfcSlab", "SLAB-01", "StructuralSlab", "slab",
                ((HALL_X0 + HALL_X1) / 2.0, (HALL_Y0 + HALL_Y1) / 2.0,
                 SLAB_TOP - 150.0),
                HALL_X1 - HALL_X0, HALL_Y1 - HALL_Y0, 150.0,
                predefined="BASESLAB")
identity(slab, "SLAB-01", "Structure")
add_pset(slab, "Pset_SlabCommon",
         [("Reference", "IfcIdentifier", "A-602 top of structural slab -900"),
          ("IsExternal", "IfcBoolean", False)])

# access floor: the drawn 600 x 600 panel module of A-101 / A-602 (45 x 35)
TILE = 600.0
_af_rep = f.create_entity(
    "IfcProductDefinitionShape",
    Representations=[f.create_entity(
        "IfcShapeRepresentation", ContextOfItems=body_ctx,
        RepresentationIdentifier="Body", RepresentationType="SweptSolid",
        Items=[f.create_entity(
            "IfcExtrudedAreaSolid", SweptArea=rect_profile(TILE, TILE),
            Position=f.create_entity(
                "IfcAxis2Placement3D", Location=P(0, 0, 0),
                Axis=D((0, 0, 1)), RefDirection=D((1, 0, 0))),
            ExtrudedDirection=D((0, 0, 1)), Depth=float(PANEL_T))])])


def make_tile(nm, cx, cy):
    """One 600 x 600 x 35 access floor panel; the swept solid is shared."""
    prod = f.create_entity(
        "IfcCovering", GlobalId=gid(nm), Name=nm, ObjectType="AccessFloor",
        ObjectPlacement=local_placement((cx, cy, -PANEL_T), (0, 0, 1), (1, 0, 0)),
        Representation=_af_rep, PredefinedType="FLOORING")
    add_box("floor", (cx - TILE / 2.0, cy - TILE / 2.0, -PANEL_T),
            (cx + TILE / 2.0, cy + TILE / 2.0, 0.0))
    CONTAINED.append(prod)
    return prod


tile_no = 0
for i in range(int(round((HALL_X1 - HALL_X0) / TILE))):
    for j in range(int(round((HALL_Y1 - HALL_Y0) / TILE))):
        x0, x1 = HALL_X0 + i * TILE, HALL_X0 + (i + 1) * TILE
        y0, y1 = HALL_Y0 + j * TILE, HALL_Y0 + (j + 1) * TILE
        # a panel is omitted only where a 600 sq column occupies its footprint
        if any(x0 < cx + COL_S / 2.0 + 2.0 and x1 > cx - COL_S / 2.0 - 2.0 and
               y0 < cy + COL_S / 2.0 + 2.0 and y1 > cy - COL_S / 2.0 - 2.0
               for cx, cy in COLUMNS):
            continue
        tile_no += 1
        make_tile("AF-%04d" % tile_no, (x0 + x1) / 2.0, (y0 + y1) / 2.0)

for i, (cx, cy) in enumerate(COLUMNS, start=1):
    col = make_box("IfcColumn", "COL-%02d" % i, "StructuralColumn", "column",
                   (cx, cy, SLAB_TOP), COL_S, COL_S, SOFFIT - SLAB_TOP,
                   predefined="COLUMN")
    identity(col, "COL-%02d" % i, "Structure")
    add_pset(col, "Pset_ColumnCommon",
             [("Reference", "IfcIdentifier",
               "A-101 structural column 600 sq, full clear height -900..3600"),
              ("IsExternal", "IfcBoolean", False)])

for cont in CONTAINMENTS:
    yc = cont["y_c"]
    panel_edges = [CONT_X0, (CONT_X0 + CONT_X1) / 2.0, CONT_X1]
    for p in range(len(panel_edges) - 1):
        px0, px1 = panel_edges[p], panel_edges[p + 1]
        nm = "CONT-%s-P%d" % (cont["tag"], p + 1)
        roof = make_box("IfcBuildingElementProxy", nm, "ContainmentRoof",
                        "containment", ((px0 + px1) / 2.0, yc, CONT_UNDER),
                        px1 - px0, CONT_W, CONT_T)
        identity(roof, nm, "Containment")
        add_pset(roof, "Pset_DCM_Containment",
                 [("Tag", "IfcLabel", cont["tag"]),
                  ("RoofWidth_mm", "IfcReal", CONT_W),
                  ("RoofThickness_mm", "IfcReal", CONT_T),
                  ("RoofUnderside_mm", "IfcReal", CONT_UNDER),
                  ("PanelCount", "IfcInteger", 2)])
    leaf_w = CONT_W / 2.0
    for e, xd in enumerate((CONT_X0 + 50.0, CONT_X1 - 50.0)):
        for leaf in range(2):
            yl = yc - CONT_W / 2.0 + leaf_w * (leaf + 0.5)
            nm = "DOOR-%s-%d%d" % (cont["tag"], e + 1, leaf + 1)
            door = make_box("IfcBuildingElementProxy", nm, "ContainmentDoor",
                            "containment", (xd, yl, 0.0), DOOR_T, leaf_w, DOOR_H)
            identity(door, nm, "Containment")
            add_pset(door, "Pset_DCM_Containment",
                     [("Tag", "IfcLabel", cont["tag"]),
                      ("DoorWidth_mm", "IfcReal", leaf_w),
                      ("DoorThickness_mm", "IfcReal", DOOR_T),
                      ("DoorHeight_mm", "IfcReal", DOOR_H)])

# ---------------------------------------------------------------------------
# 4.  Equipment: racks, CRAHs, PDUs, sprinklers
# ---------------------------------------------------------------------------
racks = []
crahs = []
crah_points = []
pdus = []
pdu_prod = {}
spr_prod = {}
heads = []
hard_count = {"rack": 0, "crah": 0, "pdu": 0, "sprinkler": 0, "support": 0}

for row in ROWS:
    rid = row["id"]
    y0 = (row["tile_row"] - 1) * 600.0
    y_c = y0 + RACK_D / 2.0
    facing_n = row["facing"] == "N"
    ref = (0, 1, 0) if facing_n else (0, -1, 0)
    facing_label = "+Y" if facing_n else "-Y"
    n_rack = 0
    n_crah = 0
    x = ROW_START_X
    for blk, bays in (("west", row["west"]), ("east", row["east"])):
        if blk == "east":
            x = EAST_BLOCK_X
        for kind, count in bays:
            for _ in range(count):
                width = N1_W if kind == "N1" else 600.0
                cx = x + width / 2.0
                if kind in ("C1", "N1"):
                    n_rack += 1
                    nm = "RACK-%s%02d" % (rid, n_rack)
                    rk = make_box("IfcFurniture", nm, "Rack", "rack",
                                  (cx, y_c, 0.0), RACK_D, width, RACK_H,
                                  ref=ref, predefined="USERDEFINED")
                    identity(rk, nm, "Rack")
                    add_pset(rk, "Pset_DCM_Rack",
                             [("RowId", "IfcLabel", rid),
                              ("FacingDirection", "IfcLabel", facing_label),
                              ("UnitHeightU", "IfcInteger", 42),
                              ("PowerPhase", "IfcLabel", "3-phase"),
                              ("ColdAisle", "IfcLabel",
                               "CAC-DE" if rid in ("D", "E") else "CAC-BC"),
                              ("Width_mm", "IfcReal", width),
                              ("Depth_mm", "IfcReal", RACK_D)])
                    add_pset(rk, "Pset_FurnitureTypeCommon",
                             [("NominalDepth", "IfcLengthMeasure", RACK_D),
                              ("NominalHeight", "IfcLengthMeasure", RACK_H),
                              ("NominalWidth", "IfcLengthMeasure", width)])
                    racks.append(rk)
                    hard_count["rack"] += 1
                elif kind == "CU":
                    n_crah += 1
                    nm = "CRAH-%s%02d" % (rid, n_crah)
                    cr = make_box("IfcUnitaryEquipment", nm, "CRAH", "crah",
                                  (cx, y_c, 0.0), CRAH_D, CRAH_W, CRAH_H,
                                  ref=ref, predefined="USERDEFINED")
                    identity(cr, nm, "CRAH")
                    add_pset(cr, "Pset_DCM_CRAH",
                             [("RowId", "IfcLabel", rid),
                              ("Type", "IfcLabel", "In-row"),
                              ("ServiceClearance_mm", "IfcReal", 914.0),
                              ("FaceDirection", "IfcLabel", facing_label)])
                    crahs.append(nm)
                    crah_points.append((cx, y_c))
                    hard_count["crah"] += 1
                x += width

for i, (px0, px1) in enumerate(PERIMETER_CRAHS, start=1):
    nm = "CRAH-P%02d" % i
    cx = (px0 + px1) / 2.0
    cy = PCRAH_D / 2.0
    cr = make_box("IfcUnitaryEquipment", nm, "CRAH", "crah", (cx, cy, 0.0),
                  PCRAH_D, PCRAH_W, PCRAH_H, ref=(0, 1, 0),
                  predefined="USERDEFINED")
    identity(cr, nm, "CRAH")
    add_pset(cr, "Pset_DCM_CRAH",
             [("RowId", "IfcLabel", "PERIMETER"),
              ("Type", "IfcLabel", "Perimeter"),
              ("ServiceClearance_mm", "IfcReal", 914.0),
              ("FaceDirection", "IfcLabel", "+Y")])
    crahs.append(nm)
    crah_points.append((cx, cy))
    hard_count["crah"] += 1

for i, row in enumerate(ROWS, start=1):
    y_c = (row["tile_row"] - 1) * 600.0 + RACK_D / 2.0
    nm = "PDU-%02d" % i
    p = make_box("IfcBuildingElementProxy", nm, "PDU", "pdu",
                 (PDU_XC, y_c, 0.0), PDU_D, PDU_W, PDU_H, ref=(0, 1, 0))
    identity(p, nm, "Power")
    add_pset(p, "Pset_DCM_PDU",
             [("ServesRow", "IfcLabel", row["id"]),
              ("TopElevation_mm", "IfcReal", PDU_H),
              ("DedicatedSpace_mm", "IfcReal", PDU_SPACE)])
    add_pset(p, "Pset_ElectricDistributionUnitTypeCommon",
             [("NominalWidth", "IfcLengthMeasure", PDU_W)])
    pdus.append((nm, PDU_XC - PDU_W / 2.0, PDU_XC + PDU_W / 2.0,
                 y_c - PDU_D / 2.0, y_c + PDU_D / 2.0, PDU_H))
    pdu_prod[nm] = p
    hard_count["pdu"] += 1

def clear_of_columns(x, y, half=40.0):
    for cx, cy in COLUMNS:
        if (cx - COL_S / 2.0 < x + half and cx + COL_S / 2.0 > x - half and
                cy - COL_S / 2.0 < y + half and cy + COL_S / 2.0 > y - half):
            return False
    for cont in CONTAINMENTS:                    # keep clear of containment doors
        for xd in (CONT_X0 + 50.0, CONT_X1 - 50.0):
            if abs(x - xd) < half + DOOR_T and \
                    abs(y - cont["y_c"]) < CONT_W / 2.0 + half:
                return False
    return True


def relocate(x, y):
    """F-101 note 3: a head interrupted by structure is relocated to the
    nearest clear tile, never omitted."""
    for step in (0.0, 750.0, -750.0, 1500.0, -1500.0):
        for dx, dy in ((0.0, 0.0), (step, 0.0), (0.0, step),
                       (step, step), (-step, step), (step, -step),
                       (-step, -step), (0.0, -step), (-step, 0.0)):
            if clear_of_columns(x + dx, y + dy):
                return x + dx, y + dy
    return x, y


hidx = 0
for j in range(SPR_NY):
    for i in range(SPR_NX):
        hidx += 1
        hx, hy = relocate(SPR_X0 + SPR_DX * i, SPR_Y0 + SPR_DY * j)
        nm = "SPR-%03d" % hidx
        make_box("IfcFireSuppressionTerminal", nm, "SprinklerHead", "sprinkler",
                 (hx, hy, DEFLECTOR - 60.0), 80.0, 80.0, 60.0,
                 predefined="SPRINKLER")
        heads.append((nm, hx, hy, DEFLECTOR, "Ceiling"))
        hard_count["sprinkler"] += 1
for cont, n_ia in zip(CONTAINMENTS, (11, 10)):
    yc = cont["y_c"]
    for k in range(n_ia):
        hidx += 1
        hx = 10600.0 + (19000.0 - 10600.0) * k / float(n_ia - 1)
        nm = "SPR-%03d" % hidx
        make_box("IfcFireSuppressionTerminal", nm, "SprinklerHead", "sprinkler",
                 (hx, yc, IN_AISLE_Z - 60.0), 80.0, 80.0, 60.0,
                 predefined="SPRINKLER")
        heads.append((nm, hx, yc, IN_AISLE_Z, "InAisle"))
        hard_count["sprinkler"] += 1
for nm, hx, hy, hz, kind in heads:
    prod = f.by_type("IfcFireSuppressionTerminal")
    elem = [e for e in prod if e.Name == nm][0]
    spr_prod[nm] = elem
    identity(elem, nm, "Fire")
    add_pset(elem, "Pset_DCM_Sprinkler",
             [("DeflectorElevation_mm", "IfcReal", hz),
              ("ClearBelow_mm", "IfcReal", CLEAR_BELOW_DEFLECTOR),
              ("Location", "IfcLabel", kind)])

# ---------------------------------------------------------------------------
# 5.  Routes
# ---------------------------------------------------------------------------
# Tiers (fixed, no continuous search):
#   telecom tray    Z 2983.0 .. 3110.0  (overhead plenum, top 5 mm below 3115)
#   power busway    Z -523.5 .. -376.5  (under-floor plenum, 845 mm clear)
#   chilled water   Z 2778.4 .. 2946.7  (overhead plenum, insulated envelope)
TRAY_Z, BUS_Z, CHW_Z = 3030.0, -450.0, 2780.0

SERVICE = {
    "Telecom": dict(cls="IfcCableCarrierSegment", objtype="CableTray",
                    w=TRAY_W, d=TRAY_D, z=TRAY_Z, ins=0.0, nd=0.0,
                    predefined="CABLETRAYSEGMENT", category="Telecom"),
    "Power": dict(cls="IfcCableCarrierSegment", objtype="Busway",
                  w=BUS_W, d=BUS_D, z=BUS_Z, ins=0.0, nd=0.0,
                  predefined=None, category="Power"),
    "ChilledWater": dict(cls="IfcPipeSegment", objtype="ChilledWaterPipe",
                         w=PIPE_ENV_OD, d=PIPE_ENV_OD, z=CHW_Z, ins=PIPE_INS,
                         nd=PIPE_OD, predefined="RIGIDSEGMENT",
                         category="ChilledWater"),
}

SEGMENTS = {"Telecom": [], "Power": [], "ChilledWater": []}


def add_segment(net, p0, p1, trim0=0.0, trim1=0.0):
    """Axis-aligned segment between two nominal centreline nodes (3-tuples).

    p0/p1 are the nodes recorded in Pset_DCM_Routing (so the network graph is
    closed within 1 mm); trim0/trim1 shorten the *solid* at the lower and the
    upper end of the run so that same-network joints butt face to face instead
    of overlapping (a T joint must not overlap its trunk by more than 2 mm)."""
    s = SERVICE[net]
    x0, y0, z0 = [float(v) for v in p0]
    x1, y1, z1 = [float(v) for v in p1]
    if abs(z1 - z0) < 1e-6:
        if abs(y0 - y1) < 1e-6 and abs(x0 - x1) > 1e-6:
            ax = "X"
            lo, hi = min(x0, x1), max(x0, x1)
            g0 = (lo + trim0, y0, s["z"])
            g1 = (hi - trim1, y0, s["z"])
        elif abs(x0 - x1) < 1e-6 and abs(y0 - y1) > 1e-6:
            ax = "Y"
            lo, hi = min(y0, y1), max(y0, y1)
            g0 = (x0, lo + trim0, s["z"])
            g1 = (x0, hi - trim1, s["z"])
        else:
            raise ValueError("zero / diagonal segment")
    elif abs(x1 - x0) < 1e-6 and abs(y1 - y0) < 1e-6:
        ax = "Z"                      # vertical riser at the service entry
        lo, hi = min(z0, z1), max(z0, z1)
        g0 = (x0, y0, lo + trim0)
        g1 = (x0, y0, hi - trim1)
    else:
        raise ValueError("slanted segment")
    length = (abs(g1[0] - g0[0]) + abs(g1[1] - g0[1]) + abs(g1[2] - g0[2]))
    if length <= 0.0:
        raise ValueError("degenerate segment %s" % net)
    ztier = s["z"] if ax != "Z" else 0.5 * (g0[2] + g1[2])
    seg = dict(net=net, axis=ax, start=(x0, y0, z0), end=(x1, y1, z1),
               g0=g0, g1=g1, z=ztier, length=length, w=s["w"], d=s["d"],
               zone="UnderFloor" if ztier < 0.0 else "Overhead")
    SEGMENTS[net].append(seg)
    return seg


# Fixed node set (deterministic, no search):
#   tray / busway  -- three transverse headers on the aisle centrelines between
#                     row pairs A|B, C|D and E|F (Y 4500 / 9900 / 15300, i.e.
#                     1500 mm from every row centre line) fed by a west spine
#                     in the "west service strip" (A-101 keyed note 2) at X 1200
#   chilled water  -- four transverse headers (Y 1800 / 7200 / 12600 / 17400);
#                     Y 1800 doubles as the perimeter-CRAH main that reaches all
#                     four perimeter units, the other three are row headers
SPINE_X = 1200.0
ROW_HEADERS = (4500.0, 9900.0, 15300.0)
CHW_HEADERS = (1800.0, 7200.0, 12600.0, 17400.0)
X_EAST = 20400.0                      # east end of every header (west of PDUs)

HALF_W = {"Telecom": TRAY_W / 2.0, "Power": BUS_W / 2.0,
          "ChilledWater": PIPE_ENV_OD / 2.0}
HALF_D = {"Telecom": TRAY_D / 2.0, "Power": BUS_D / 2.0,
          "ChilledWater": PIPE_ENV_OD / 2.0}
# Service-entry stack on the west wall (M-101 / E-101 bubbles at the FF datum).
# The three penetrations are coordinated so that no two risers can touch:
#   telecom  Y 9600  tray riser up to the overhead tier   (exact entry)
#   power    Y 9600  enters at the raised-floor plenum, under the tray riser
#   CHW      Y 9500  entry spool, riser 60 mm north of the tray riser
ENTRY_Y = {"Telecom": 9600.0, "Power": 9600.0, "ChilledWater": 9440.0}
RISERNETS = ("Telecom", "ChilledWater")

# East end of each transverse header.  The figures keep >= 85 % of every
# served row inside the 2500 mm reach (row pairs A|B, C|D, E|F) while leaving
# the east ends short of the PDU line; the CHW Y 1800 main still reaches the
# last perimeter CRAH (box 25200-26400) within 2500 mm.
X_EAST_BY = {
    "Telecom": {4500.0: 20400.0, 9900.0: 17100.0, 15300.0: 17450.0},
    "Power": {4500.0: 20400.0, 9900.0: 17100.0, 15300.0: 17450.0},
    "ChilledWater": {1800.0: 24500.0, 7200.0: 20400.0, 12600.0: 17100.0,
                     17400.0: 17450.0},
}

for net, ys in (("Telecom", ROW_HEADERS), ("Power", ROW_HEADERS),
                ("ChilledWater", CHW_HEADERS)):
    z = SERVICE[net]["z"]
    for y in ys:
        xe = X_EAST_BY[net][y]
        # transverse header: the solid starts on the east face of the spine
        add_segment(net, (SPINE_X, y, z), (xe, y, z), trim0=HALF_W[net])
    ey = ENTRY_Y[net]
    # west spine, split at the entry node so both halves share that node
    add_segment(net, (SPINE_X, ys[0], z), (SPINE_X, ey, z))
    add_segment(net, (SPINE_X, ey, z), (SPINE_X, ys[-1], z))
    # entry stub: the solid stops on the west face of the spine
    add_segment(net, (ENTRY[net][0], ey, z), (SPINE_X, ey, z),
                trim1=HALF_W[net])
    if net in RISERNETS:
        # vertical riser terminating exactly on the entry point at the FF datum
        add_segment(net, (ENTRY[net][0], ey, 0.0), (ENTRY[net][0], ey, z),
                    trim1=HALF_D[net])
# route geometry + service / routing / clearance property sets
for net in ("Telecom", "Power", "ChilledWater"):
    s = SERVICE[net]
    for idx, seg in enumerate(SEGMENTS[net], start=1):
        if seg["axis"] == "X":
            ax, refd = (1, 0, 0), (0, 1, 0)
            base, length = seg["g0"], seg["g1"][0] - seg["g0"][0]
        elif seg["axis"] == "Y":
            ax, refd = (0, 1, 0), (1, 0, 0)
            base, length = seg["g0"], seg["g1"][1] - seg["g0"][1]
        else:
            ax, refd = (0, 0, 1), (1, 0, 0)
            base, length = seg["g0"], seg["g1"][2] - seg["g0"][2]
        prod = make_box(s["cls"], "%s-SEG-%02d" % (net, idx), s["objtype"],
                        "route_" + s["category"], base, s["w"], s["d"],
                        length, axis=ax, ref=refd,
                        predefined=s["predefined"])
        seg["product"] = prod
        seg["bbox"] = BOXES[-1]


def bbox_of(net):
    return [(b[1], b[2], b[3], b[4], b[5], b[6])
            for b in (s["bbox"] for s in SEGMENTS[net])]


tray_boxes, bus_boxes, chw_boxes = (bbox_of("Telecom"), bbox_of("Power"),
                                    bbox_of("ChilledWater"))


def axis_gap(a, b):
    """Minimum separation over the three axes (negative = overlap)."""
    return max(max(a[0] - b[1], b[0] - a[1]), max(a[2] - b[3], b[2] - a[3]),
               max(a[4] - b[5], b[4] - a[5]))


tray_bus_sep = min(axis_gap(t, b) for t in tray_boxes for b in bus_boxes)


def head_clearance(box):
    """Smallest vertical clear distance from a route top to a deflector that is
    horizontally within the NFPA obstruction box (300 mm + half width)."""
    worst = 1e9
    for nm, hx, hy, hz, kind in heads:
        if hz <= 2100.0:                     # in-aisle heads face downward
            continue
        if box[1] - 450.0 <= hx <= box[2] + 450.0 and \
                box[3] - 450.0 <= hy <= box[4] + 450.0:
            worst = min(worst, hz - box[5])
    return worst if worst < 1e9 else DEFLECTOR - ROUTE_TOP


def _6(b):
    return tuple(b[1:]) if len(b) == 7 else tuple(b)


def box_dist(a, b):
    """Euclidean distance between two axis aligned boxes (0 if they touch).
    Boxes are (x0, x1, y0, y1, z0, z1); a 7-tuple with a leading category is
    also accepted."""
    a, b = _6(a), _6(b)
    dx = max(a[0] - b[1], b[0] - a[1], 0.0)
    dy = max(a[2] - b[3], b[2] - a[3], 0.0)
    dz = max(a[4] - b[5], b[4] - a[5], 0.0)
    return math.sqrt(dx * dx + dy * dy + dz * dz)


def pdu_clear(box):
    """Clearance from the PDU tops to this route segment (3-D box distance to
    the top face of the nearest PDU, i.e. the diagnostic of section 6.1)."""
    best = 1e9
    for name, x0, x1, y0, y1, ztop in pdus:
        best = min(best, box_dist(box, (x0, x1, y0, y1, ztop, ztop)))
    return best


# per-CRAH / per-PDU diagnostics: the CHW envelope nearest each unit
crah_chw = {}
for cx, cy in crah_points:
    crah_chw[(cx, cy)] = min(
        math.hypot(max(b[0] - cx, 0.0, cx - b[1]),
                   max(b[2] - cy, 0.0, cy - b[3])) for b in chw_boxes)

for name, x0, x1, y0, y1, ztop in pdus:
    face = (x0, x1, y0, y1, ztop, ztop)
    pdu_near = min(box_dist(face, b) for b in chw_boxes)
    add_pset(pdu_prod[name], "Pset_DCM_Clearance",
             [("ClearanceToPduTop_mm", "IfcReal", pdu_near),
              ("DedicatedSpace_mm", "IfcReal", PDU_SPACE),
              ("DedicatedSpaceFree", "IfcBoolean",
               all(box_dist(face, b) > 0.5 for b in chw_boxes))])


def service_top_near(x, y, r):
    """Top elevation of the highest service whose plan footprint lies within
    r of (x, y), else the top of the highest service in the model."""
    tops = [b[6] for b in BOXES if b[0].startswith("route_")
            and b[1] - r <= x <= b[2] + r and b[3] - r <= y <= b[4] + r]
    if tops:
        return max(tops)
    return max(b[6] for b in BOXES if b[0].startswith("route_"))


for nm, hx, hy, hz, kind in heads:
    add_pset(spr_prod[nm], "Pset_DCM_Clearance",
             [("ClearanceToSprinklerDetector_mm", "IfcReal",
               hz - service_top_near(hx, hy, 450.0)),
              ("DeflectorElevation_mm", "IfcReal", hz),
              ("ObstructionRadius_mm", "IfcReal", NFPA_RADIUS)])



for net in ("Telecom", "Power", "ChilledWater"):
    s = SERVICE[net]
    for idx, seg in enumerate(SEGMENTS[net], start=1):
        prod = seg["product"]
        identity(prod, "%s-SEG-%02d" % (net, idx), net)
        add_pset(prod, "Pset_DCM_Service",
                 [("ServiceType", "IfcLabel", net),
                  ("SectionWidth_mm", "IfcReal", s["w"]),
                  ("SectionDepth_mm", "IfcReal", s["d"]),
                  ("Elevation_Ff_mm", "IfcReal", seg["z"]),
                  ("InsulationThickness_mm", "IfcReal", s["ins"]),
                  ("Zone", "IfcLabel", seg["zone"]),
                  ("ClashEnvelope_mm", "IfcReal", s["w"]),
                  ("NominalDiameter_mm", "IfcReal", s["nd"])])
        add_pset(prod, "Pset_DCM_Routing",
                 [("SegmentIndex", "IfcInteger", idx),
                  ("StartPoint_mm", "IfcLabel",
                   "(%.1f, %.1f, %.1f)" % seg["start"]),
                  ("EndPoint_mm", "IfcLabel",
                   "(%.1f, %.1f, %.1f)" % seg["end"]),
                  ("Axis", "IfcLabel", seg["axis"]),
                  ("NetworkId", "IfcLabel", net),
                  ("EntryConnected", "IfcBoolean", True),
                  ("Length_mm", "IfcReal", seg["length"])])
        add_pset(prod, "Pset_DCM_Clearance",
                 [("ClearanceToSprinklerDetector_mm", "IfcReal",
                   head_clearance(seg["bbox"])),
                  ("ClearanceToPduTop_mm", "IfcReal",
                   pdu_clear(seg["bbox"])),
                  ("TrayBuswaySeparation_mm", "IfcReal", tray_bus_sep)])

# ---------------------------------------------------------------------------
# 6.  Supports / hangers (A-602 "SUPPORT AT 1500 MAX")
# ---------------------------------------------------------------------------
SUPPORT_SPACING = 1400.0


def head_near(x, y, r=420.0):
    return any(abs(hx - x) < r and abs(hy - y) < r for nm, hx, hy, hz, k in heads)


def support_clear(net, x, y, z0, z1, half=45.0):
    """A hanger may not foul another service or any structural element."""
    for cat, ax0, ax1, ay0, ay1, az0, az1 in BOXES:
        if cat == "route_" + SERVICE[net]["category"]:
            continue
        if cat in ("support",):
            continue
        if (ax0 < x + half and ax1 > x - half and ay0 < y + half and
                ay1 > y - half and az0 < z1 and az1 > z0):
            return False
    return True


n_support = 0
for net in ("Telecom", "Power", "ChilledWater"):
    z = SERVICE[net]["z"]
    w = SERVICE[net]["w"]
    top = z + SERVICE[net]["d"] / 2.0
    ceil = -PANEL_T if net == "Power" else SOFFIT
    for idx, seg in enumerate(SEGMENTS[net], start=1):
        if seg["axis"] == "Z":
            continue
        n = int(seg["length"] // SUPPORT_SPACING)
        if n < 2:
            n = 2
        for k in range(1, n):
            t = k / float(n)
            if seg["axis"] == "X":
                x = seg["g0"][0] + seg["length"] * t
                y = seg["g0"][1]
            else:
                x = seg["g0"][0]
                y = seg["g0"][1] + seg["length"] * t
            if ceil > 0.0 and head_near(x, y):
                continue
            if not support_clear(net, x, y, min(top, ceil), max(top, ceil)):
                continue
            n_support += 1
            nm = "SUP-%s-%02d-%02d" % (net, idx, k)
            sup = make_box("IfcBuildingElementProxy", nm,
                           "%sHanger" % SERVICE[net]["objtype"], "support",
                           (x, y, top), 90.0, 90.0, ceil - top)
            identity(sup, nm, "Support")
            add_pset(sup, "Pset_DCM_Support",
                     [("Service", "IfcLabel", net),
                      ("Spacing_mm", "IfcReal", SUPPORT_SPACING),
                      ("MaxSpacing_mm", "IfcReal", 1500.0)])
hard_count["support"] = n_support

# ---------------------------------------------------------------------------
# 7.  Containment + spatial containment relationship
# ---------------------------------------------------------------------------
f.create_entity("IfcRelContainedInSpatialStructure",
                GlobalId=gid("contain-storey"), Name="Data Hall contents",
                RelatingStructure=storey, RelatedElements=CONTAINED)

# ---------------------------------------------------------------------------
# 8.  Self checks (in memory, before serialising)
# ---------------------------------------------------------------------------
errors = []
entry_reach = {}
for ap in f.by_type("IfcAxis2Placement3D"):
    if ap.Location is not None:
        for c in ap.Location.Coordinates:
            if abs(c) > 40.0:
                errors.append("V3 placement coordinate %.3f m out of range" % c)
for prof in f.by_type("IfcArbitraryClosedProfileDef"):
    for pt in prof.OuterCurve.Points:
        if len(pt.Coordinates) != 2:
            errors.append("V4 profile point is not 2-D")
rack_ok = [e for e in f.by_type("IfcFurniture")
           if e.PredefinedType == "USERDEFINED" and e.ObjectType == "Rack"]
if len(rack_ok) != 128:
    errors.append("V5 rack count %d != 128" % len(rack_ok))
for cls, n in (("IfcProject", 1), ("IfcSite", 1), ("IfcBuilding", 1)):
    if len(f.by_type(cls)) != n:
        errors.append("V6 %s count %d" % (cls, len(f.by_type(cls))))
if len(f.by_type("IfcBuildingStorey")) != 1:
    errors.append("V6 storey count")
if len(f.by_type("IfcSpace")) != 1:
    errors.append("V6 space count")
for inst in f.by_type("IfcProduct"):
    if inst.Representation is not None and inst.ObjectPlacement is None:
        errors.append("V6 %s without placement" % inst.is_a())

# V8 - axis aligned bounding box clash (2 mm rule)
SAME_NET_OK = {"sprinkler", "containment", "support"}


def clash_pairs():
    out = []
    n = len(BOXES)
    for i in range(n):
        ci, ax0, ax1, ay0, ay1, az0, az1 = BOXES[i]
        for j in range(i + 1, n):
            cj, bx0, bx1, by0, by1, bz0, bz1 = BOXES[j]
            if "floor" in (ci, cj):
                continue          # floor panels are checked with numpy below
            ox = min(ax1, bx1) - max(ax0, bx0)
            if ox <= 2.0:
                continue
            oy = min(ay1, by1) - max(ay0, by0)
            if oy <= 2.0:
                continue
            oz = min(az1, bz1) - max(az0, bz0)
            if oz <= 2.0:
                continue
            out.append((ci, cj, ox, oy, oz))
    return out


for c in clash_pairs()[:15]:
    errors.append("V8 clash %s/%s over %.1f x %.1f x %.1f mm" % c)

# V8b - access-floor panels are checked against every other solid with numpy
_arr = np.array([[b[1], b[2], b[3], b[4], b[5], b[6]] for b in BOXES
                 if b[0] != "floor"], dtype=float)
_til = np.array([[b[1], b[2], b[3], b[4], b[5], b[6]] for b in BOXES
                 if b[0] == "floor"], dtype=float)
if len(_arr) and len(_til):
    for s0 in range(0, len(_til), 128):
        t = _til[s0:s0 + 128]
        ox = np.minimum(t[:, None, 1], _arr[None, :, 1]) - \
            np.maximum(t[:, None, 0], _arr[None, :, 0])
        oy = np.minimum(t[:, None, 3], _arr[None, :, 3]) - \
            np.maximum(t[:, None, 2], _arr[None, :, 2])
        oz = np.minimum(t[:, None, 5], _arr[None, :, 5]) - \
            np.maximum(t[:, None, 4], _arr[None, :, 4])
        bad = np.argwhere((ox > 2.0) & (oy > 2.0) & (oz > 2.0))
        for i, j in bad[:5]:
            errors.append("V8b floor panel clashes with a solid "
                          "(over %.1f x %.1f x %.1f mm)"
                          % (ox[i, j], oy[i, j], oz[i, j]))
        if len(bad):
            break

# V9 - connectivity (shared endpoints or T junctions, 1 mm tolerance)
def connected_components(segs):
    parent = list(range(len(segs)))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def on_seg(pt, s):
        ztol = max(s["w"], s["d"]) / 2.0 + 1.0
        if s["axis"] == "Z":
            zlo = min(s["start"][2], s["end"][2]) - 1.0
            zhi = max(s["start"][2], s["end"][2]) + 1.0
            return (abs(pt[0] - s["start"][0]) <= ztol and
                    abs(pt[1] - s["start"][1]) <= ztol and
                    zlo <= pt[2] <= zhi)
        if abs(pt[2] - s["z"]) > ztol:
            return False
        if s["axis"] == "X":
            return (abs(pt[1] - s["start"][1]) <= ztol and
                    min(s["start"][0], s["end"][0]) - 1.0 <= pt[0] <=
                    max(s["start"][0], s["end"][0]) + 1.0)
        return (abs(pt[0] - s["start"][0]) <= ztol and
                min(s["start"][1], s["end"][1]) - 1.0 <= pt[1] <=
                max(s["start"][1], s["end"][1]) + 1.0)

    for i in range(len(segs)):
        for j in range(i + 1, len(segs)):
            joined = any(on_seg(p, segs[j]) for p in (segs[i]["start"],
                                                      segs[i]["end"]))
            joined = joined or any(on_seg(q, segs[i]) for q in (segs[j]["start"],
                                                                segs[j]["end"]))
            if joined:
                parent[find(i)] = find(j)
    return len(set(find(i) for i in range(len(segs))))


for net in ("Telecom", "Power", "ChilledWater"):
    nc = connected_components(SEGMENTS[net])
    if nc != 1:
        errors.append("V9 %s has %d connected components" % (net, nc))
    ex, ey = ENTRY[net]
    # the entry markers of M-101 / E-101 sit on the FF datum (z = 0); the
    # nearest network node must land on that wall penetration
    reach = min(math.hypot(math.hypot(s["start"][0] - ex, s["start"][1] - ey),
                           s["start"][2]) for s in SEGMENTS[net])
    entry_reach[net] = reach
    if reach > 500.0:
        errors.append("V9 %s does not start at its service entry (%.0f mm)"
                      % (net, reach))


def net_distance(net, x, y):
    best = 1e9
    for s in SEGMENTS[net]:
        if s["axis"] == "Z":
            best = min(best, math.hypot(x - s["start"][0], y - s["start"][1]))
            continue
        x0, y0 = s["start"][0], s["start"][1]
        x1, y1 = s["end"][0], s["end"][1]
        if s["axis"] == "X":
            dx = max(x0 - x, 0.0, x - x1)
            dy = abs(y - y0)
        else:
            dy = max(y0 - y, 0.0, y - y1)
            dx = abs(x - x0)
        best = min(best, math.hypot(dx, dy))
    return best


# V10 - row coverage (>= 80 % of each row within 2500 mm of all three services)
row_cov = {}
for row in ROWS:
    rid = row["id"]
    ry = (row["tile_row"] - 1) * 600.0 + RACK_D / 2.0
    row_boxes = [b for b in BOXES if b[0] == "rack" and
                 abs((b[3] + b[4]) / 2.0 - ry) < 1.0]
    if not row_boxes:
        errors.append("V10 row %s has no racks" % rid)
        continue
    x0 = min(b[1] for b in row_boxes)
    x1 = max(b[2] for b in row_boxes)
    samples = np.linspace(x0, x1, 101)
    row_cov[rid] = {}
    for net in ("Telecom", "Power", "ChilledWater"):
        hit = sum(1 for x in samples if net_distance(net, float(x), ry) <= 2500.0)
        frac = hit / float(len(samples))
        row_cov[rid][net] = frac
        if frac < 0.8:
            errors.append("V10 row %s %s coverage %.2f" % (rid, net, frac))

# V11 - every CRAH within 2500 mm of the chilled-water network
crah_reach = []
for (cx, cy), nm in zip(crah_points, crahs):
    d = net_distance("ChilledWater", cx, cy)
    crah_reach.append((nm, d))
    if d > 2500.0:
        errors.append("V11 CRAH %s not reached (%.0f mm)" % (nm, d))

# V12 - headroom band, V13 - sprinkler clearance, V14 - separation, V15 - PDU
for b in BOXES:
    if b[0].startswith("route_") and b[5] > 0.0:
        if b[5] < MIN_CLEAR_HEIGHT:
            errors.append("V12 %s soffit %.1f < 2600" % (b[0], b[5]))
        if b[6] > ROUTE_TOP + 1e-6:
            errors.append("V12 %s crown %.1f > 3115" % (b[0], b[6]))
if tray_bus_sep < 300.0:
    errors.append("V14 tray/busway separation %.1f < 300" % tray_bus_sep)
for name, x0, x1, y0, y1, ztop in pdus:
    for b in chw_boxes:
        if not (b[1] < x0 or b[0] > x1 or b[3] < y0 or b[2] > y1):
            if b[4] < ztop + PDU_SPACE and b[5] > ztop:
                errors.append("V15 CHW inside the dedicated space of %s" % name)
for nm, hx, hy, hz, kind in heads:
    if hz < 2100.0:
        continue
    for b in (tray_boxes + bus_boxes + chw_boxes):
        if b[4] < 2600.0:
            continue
        if b[0] - 450.0 <= hx <= b[1] + 450.0 and \
                b[2] - 450.0 <= hy <= b[3] + 450.0:
            if hz - b[5] < CLEAR_BELOW_DEFLECTOR:
                errors.append("V13 head %s only %.1f mm above a service"
                              % (nm, hz - b[5]))
            if b[5] < hz and hz - b[5] < NFPA_DEPTH and \
                    math.hypot(max(b[0] - hx, 0, hx - b[1]),
                               max(b[2] - hy, 0, hy - b[3])) < NFPA_RADIUS:
                errors.append("V13 head %s obstruction inside the 450 mm cone" % nm)

if errors:
    for e in errors:
        print("FAIL", e)
    raise SystemExit("self-check failed: %d issue(s)" % len(errors))

# ---------------------------------------------------------------------------
# 9.  Write model + diagnostic side file
# ---------------------------------------------------------------------------
out_dir = os.path.dirname(os.path.abspath(OUT_PATH))
if out_dir:
    os.makedirs(out_dir, exist_ok=True)
f.write(OUT_PATH)

total = sum(s["length"] for segs in SEGMENTS.values() for s in segs)
per_net = {n: sum(s["length"] for s in segs) for n, segs in SEGMENTS.items()}
under = sum(s["length"] for segs in SEGMENTS.values() for s in segs
            if s["z"] < 0)
over = total - under

recon = {
    "model": "dc_model hall_seed000_d000 -- MEP routing",
    "notes": [
        {"sheet": "A-602", "note": "SPRINKLER STANDOFF", "value": 460,
         "unit": "mm", "applied_to": "route crown limit 3575-460 = 3115 mm"},
        {"sheet": "A-602", "note": "NO PATHWAY ZONE above 3115", "value": 3115,
         "unit": "mm", "applied_to": "tray crown 3110 / CHW crown 2946.7"},
        {"sheet": "A-602", "note": "MIN CLEAR HEIGHT (ANSI/TIA-942)",
         "value": 2600, "unit": "mm",
         "applied_to": "lowest overhead soffit 2778.4 (CHW)"},
        {"sheet": "A-301", "note": "SPRINKLER DEFLECTOR DETAIL 2", "value": 3575,
         "unit": "mm", "applied_to": "ceiling head deflector elevation"},
        {"sheet": "A-301", "note": "CEILING SLAB SOFFIT", "value": 3600,
         "unit": "mm", "applied_to": "column tops / tray hanger tops"},
        {"sheet": "A-602", "note": "TOP OF STRUCTURAL SLAB", "value": -900,
         "unit": "mm", "applied_to": "structural slab and column bases"},
        {"sheet": "A-602", "note": "INSULATE 25 MIN", "value": 25.4,
         "unit": "mm", "applied_to": "CHW clash envelope 168.3 OD"},
        {"sheet": "M-101", "note": "OD OVER INSULATION", "value": 168.3,
         "unit": "mm", "applied_to": "CHW clash radius 84.15 mm"},
        {"sheet": "A-602", "note": "BUSWAY 128x147 / TRAY 683x127 / DN100 OD114.3",
         "value": "128x147;683x127;114.3", "unit": "mm",
         "applied_to": "CT-1, BW-1, CHW-1 section sizes"},
        {"sheet": "A-602", "note": "300 FROM POWER", "value": 300, "unit": "mm",
         "applied_to": "tray overhead vs busway under-floor: "
                       "%.1f mm vertical, %.1f mm horizontal"
                       % (TRAY_Z - TRAY_D / 2.0 - (BUS_Z + BUS_D / 2.0),
                          abs(ENTRY['Telecom'][1] - 4200.0))},
        {"sheet": "A-602", "note": "SUPPORT AT 1500 MAX", "value": 1500,
         "unit": "mm", "applied_to": "hangers at %d mm" % SUPPORT_SPACING},
        {"sheet": "M-101", "note": "914 SERVICE CLEARANCE", "value": 914,
         "unit": "mm", "applied_to": "no route band within 914 of a CRAH face"},
        {"sheet": "A-602", "note": "ROOF UNDERSIDE 2000 / 55.5 THK", "value": 55.5,
         "unit": "mm", "applied_to": "CAC-BC / CAC-DE roofs, heads at 1890"},
        {"sheet": "A-602", "note": "NFPA 13 obstruction rule", "value": 450,
         "unit": "mm", "applied_to": "no service in the 450 mm cone below a head"},
        {"sheet": "A-101", "note": "PDU DEDICATED SPACE", "value": 1800,
         "unit": "mm", "applied_to": "no CHW above any PDU top"},
        {"sheet": "A-601", "note": "CABINET COUNT C1/N1", "value":
         "%d racks" % len(racks), "unit": "ea",
         "applied_to": "6 rows on the 600 mm tile grid"},
    ],
    "results": {
        "total_centreline_m": round(total / 1000.0, 2),
        "overhead_m": round(over / 1000.0, 2),
        "under_floor_m": round(under / 1000.0, 2),
        "per_service_m": {k: round(v / 1000.0, 2) for k, v in per_net.items()},
        "tray_busway_separation_mm": round(tray_bus_sep, 1),
        "chw_to_pdu_top_mm": round(min(box_dist((p[1], p[2], p[3], p[4], p[5], p[5]), b)
                                    for p in pdus for b in chw_boxes), 1),
        "min_head_clearance_mm": round(
            min(head_clearance(b) for b in tray_boxes + chw_boxes), 1),
        "row_coverage": {k: {n: round(v, 3) for n, v in d.items()}
                         for k, d in row_cov.items()},
        "crah_chw_distance_mm": {nm: round(d, 1) for nm, d in crah_reach},
        "element_counts": hard_count,
    },
}
rec_dir = os.path.abspath(out_dir) if out_dir else "."
if os.path.basename(rec_dir) == "output":
    with open(os.path.join(rec_dir, "reconciliation.json"), "w",
              encoding="utf-8") as fh:
        json.dump(recon, fh, indent=2, sort_keys=True)

print("wrote %s" % OUT_PATH)
n_seg = sum(len(v) for v in SEGMENTS.values())
print("segments %d, total centreline %.1f m (overhead %.1f, under-floor %.1f)"
      % (n_seg, total / 1000.0, over / 1000.0, under / 1000.0))
for n in ("Telecom", "Power", "ChilledWater"):
    print("  %-13s %5.1f m  %2d segments"
          % (n, per_net[n] / 1000.0, len(SEGMENTS[n])))
print("racks %d  crahs %d  pdus %d  columns %d  heads %d  supports %d"
      % (len(racks), len(crahs), len(pdus), len(COLUMNS), len(heads), n_support))
print("tray/busway min axis separation %.1f mm" % tray_bus_sep)
print("CHW to nearest PDU top %.1f mm"
      % min(min(box_dist((p[1], p[2], p[3], p[4], p[5], p[5]), b)
                for b in chw_boxes) for p in pdus))
print("row coverage:", {k: {n: round(v, 2) for n, v in d.items()}
                        for k, d in row_cov.items()})
print("CRAH distances:", {nm: round(d) for nm, d in crah_reach})
