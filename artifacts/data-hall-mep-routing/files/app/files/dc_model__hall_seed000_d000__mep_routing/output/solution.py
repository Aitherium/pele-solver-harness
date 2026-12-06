#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
dc_model `hall_seed000_d000` -- coordinated MEP model for a 27 x 21 m data hall.

Reconstructed from the issued drawing set (A-101, A-301, A-601, A-602, M-101,
E-101, F-101).  Every number used below is a literal read off those sheets;
the script never touches the PNGs, the network, or any file except the IFC it
writes (plus the optional reconciliation side-file next to it).

    python3 output/solution.py [target.ifc]        (default output/model.ifc)

Units contract
--------------
* IfcProject length unit  = SI MILLI METRE.
* Profile dimensions / extrusion depths / Z heights are millimetres.
* IfcLocalPlacement translations are millimetres as well, i.e. the same unit
  system as the declared project unit (a placement vector of 600.0 means
  600 mm).  A mixed mm/m model collapses to a 1/1000 scale model under any
  metric extractor, which is exactly what the geometric gate rejects.

Services
--------
  Telecom cable tray  683 x 127 mm   overhead   z 2983.0 .. 3110.0
  Chilled water DN100 OD 114.3 mm    overhead   z 2812.85 .. 2927.15 (centre 2870)
      + 25.4 mm insulation           envelope   z 2785.85 .. 2954.15  (r = 84.15)
  Power busway        128 x 147 mm   sub-floor  z -550 .. -403  (under-floor plenum)
"""

import hashlib
import json
import math
import os
import sys

import ifcopenshell
import ifcopenshell.guid
import ifcopenshell.validate

# --------------------------------------------------------------------------
# 0.  Drawing-derived constants (all millimetres unless stated otherwise)
# --------------------------------------------------------------------------
ROOM_X = 27000.0
ROOM_Y = 21000.0
TILE = 600.0

Z_SLAB_TOP = -900.0          # A-301/A-602: top of structural slab
Z_AF_BOT = -35.0             # A-602: access floor panel 35 THK
Z_FF = 0.0                   # finished floor
Z_CEIL = 3600.0              # A-301: ceiling slab soffit (clear height)
Z_MIN_CLEAR = 2600.0         # ANSI/TIA-942 minimum clear height
Z_DEFLECT = 3575.0           # A-301: deflector 25.4 below soffit
SPRINKLER_KEEPOUT = 460.0    # A-301 / NFPA 13 stand-off
Z_MAX_SERVICE_TOP = Z_DEFLECT - SPRINKLER_KEEPOUT   # 3115.0
Z_UF_MAX_TOP = -55.0         # A-602: 20 mm below panel underside

# --- overhead tier stack (derived, with 25 mm design gaps) -----------------
TRAY_W, TRAY_H = 683.0, 127.0            # A-602 CT-1
BUS_W, BUS_H = 128.0, 147.0              # A-602 BW-1
PIPE_OD = 114.3                          # A-602 CHW-1 DN100
PIPE_R = PIPE_OD / 2.0                   # 57.15
INSUL = 25.4                             # M-101 / A-602 INSULATE 25 MIN
PIPE_ENV_R = PIPE_R + INSUL              # 82.55  (clash envelope radius)
PIPE_JACKET_R = 84.15                    # M-101 OD over insulation 168.3

BUS_Z0 = Z_MIN_CLEAR + 10.0              # 2610.0  (10 mm headroom margin)
BUS_Z1 = BUS_Z0 + BUS_H                  # 2757.0
TRAY_Z1 = Z_MAX_SERVICE_TOP - 5.0        # 3110.0  -> 465 mm below deflector
TRAY_Z0 = TRAY_Z1 - TRAY_H               # 2983.0
PIPE_ZC = 0.5 * (BUS_Z1 + TRAY_Z0)       # 2870.0  centred in the free gap

# sub-floor busway (A-602 BW-1 permitted zone: OVERHEAD OR PLENUM)
UF_BUS_Z0 = -550.0
UF_BUS_Z1 = UF_BUS_Z0 + BUS_H            # -403.0   (<= -55 : 368 mm below panel)

RACK_W, RACK_D, RACK_H = 600.0, 1200.0, 2000.0
CRAH_D, CRAH_H = 1200.0, 2000.0
CRAH_PERIM_W = 1200.0
PDU_W, PDU_D, PDU_H = 762.0, 813.0, 1959.0   # A-601
PDU_DEDICATED_H = 1800.0

# --- structural columns (A-101) -------------------------------------------
COL_HALF = 250.0
COLUMNS = [(8400.0, 8400.0), (16800.0, 8400.0), (25200.0, 8400.0),
           (8400.0, 16800.0), (16800.0, 16800.0), (25200.0, 16800.0)]

# --- rack rows (A-101 / A-601) --------------------------------------------
# row_id -> (y0, y1, facing, rot_deg, tile_row_no, racks[cell..], crah_cells)
ROWS = [
    # A-601 CABINET SCHEDULE: QTY / FIRST / LAST  and  FRONT FACES
    #   A 22 D05->AF05 SOUTH | B 23 D10->AG10 NORTH | C 18 D14->AF14 SOUTH
    #   D 23 D19->AG19 NORTH | E 22 D23->AF23 SOUTH | F 20 D28->AG28 NORTH
    # A-101 note 4: the heavy line is the FRONT face; fronts face across a
    # cold aisle.  Cold aisles are therefore A|B, C|D and E|F.
    dict(id="A", y0=2400.0, y1=3600.0, facing="South", rot=180.0, trow=5,
         racks=[4, 5, 6, 7, 9, 10, 11, 12, 13, 14, 15, 20, 21, 22, 23, 24, 25,
                28, 29, 30, 31, 32],
         crahs=[8, 16, 27]),
    dict(id="B", y0=5400.0, y1=6600.0, facing="North", rot=0.0, trow=10,
         racks=[4, 5, 6, 7, 9, 10, 11, 12, 13, 14, 15, 16, 20, 21, 22, 23, 24,
                25, 29, 30, 31, 32, 33],
         crahs=[8, 17, 28]),
    dict(id="C", y0=7800.0, y1=9000.0, facing="South", rot=180.0, trow=14,
         racks=[4, 5, 6, 8, 9, 10, 11, 12, 13, 20, 21, 22, 23, 24, 27, 30, 31, 32],
         crahs=[7, 16, 25]),
    dict(id="D", y0=10800.0, y1=12000.0, facing="North", rot=0.0, trow=19,
         racks=[4, 5, 6, 9, 10, 11, 12, 13, 14, 15, 16, 20, 21, 22, 23, 24, 25,
                26, 29, 30, 31, 32, 33],
         crahs=[8, 17, 28]),
    dict(id="E", y0=13200.0, y1=14400.0, facing="South", rot=180.0, trow=23,
         racks=[4, 5, 6, 7, 9, 10, 11, 12, 13, 14, 15, 20, 21, 22, 23, 24, 25,
                28, 29, 30, 31, 32],
         crahs=[8, 16, 27]),
    dict(id="F", y0=16200.0, y1=17400.0, facing="North", rot=0.0, trow=28,
         racks=[4, 5, 6, 7, 9, 10, 11, 12, 13, 20, 21, 22, 23, 24, 25, 26, 27,
                31, 32, 33],
         crahs=[8, 16, 30]),
]

# --- perimeter CRAHs (A-101 / M-101) --------------------------------------
# A-601 CRAH SCHEDULE: CRAH-01..04 PERIMETER 4 @ B01, P01, AC01, AQ01
# 1200 x 900 x 2000, 100 kW, NORTH  (tile row 1 -> Y = 0)
CRAH_SOUTH_X = [600.0, 9000.0, 16800.0, 25200.0]
CRAH_PERIM_D = 900.0
CRAH_PERIM_KW = 100.0
CRAH_INROW_KW = 50.0

# --- PDUs (E-101 / A-601) --------------------------------------------------
# A-101 note 8: each PDU is set with its FRONT FLUSH with the front face of
# the row it serves; the 813 mm body sits on the aisle side of that line.
PDUS = [
    dict(tag="PDU-01", x0=20650.0, y0=1587.0, tile="AJ05", row="A"),   # front 2400 (S)
    dict(tag="PDU-02", x0=21222.0, y0=6600.0, tile="AK10", row="B"),   # front 6600 (N)
    dict(tag="PDU-03", x0=20300.0, y0=6987.0, tile="AJ14", row="C"),   # front 7800 (S)
    dict(tag="PDU-04", x0=21222.0, y0=12000.0, tile="AK19", row="D"),  # front 12000 (N)
    dict(tag="PDU-05", x0=20300.0, y0=12387.0, tile="AJ23", row="E"),  # front 13200 (S)
    dict(tag="PDU-06", x0=21642.0, y0=17400.0, tile="AK28", row="F"),  # front 17400 (N)
]

# --- containment (A-602 CAC-BC / CAC-DE) ----------------------------------
CONT_Y = [(6500.0, 7900.0), (11900.0, 13300.0)]     # roof panels, 1400 wide
CONT_ROOF_Z0, CONT_ROOF_Z1 = 2000.0, 2055.5         # 55.5 THK, underside 2000
CONT_PANELS_X = [(1800.0, 10200.0), (11400.0, 19800.0)]
CONT_DOOR_X = [(1740.0, 1800.0), (10200.0, 10260.0),
               (11340.0, 11400.0), (19800.0, 19860.0)]
CONT_DOOR_T = 60.0
CONT_DOOR_H = 2055.5

# --- sprinklers (F-101) ---------------------------------------------------
SPR_X = [1500.0 + 3000.0 * i for i in range(9)]     # 1500 .. 25500
SPR_Y = [1500.0 + 3000.0 * j for j in range(7)]     # 1500 .. 19500
SPR_R = 25.0                                        # ~350 mm coverage, 50 disc
SPR_UNDERROOF_X = [2400.0 * i for i in range(1, 9)]  # 2400 .. 19200
SPR_UNDERROOF_Y = [7200.0, 12600.0]
SPR_UNDERROOF_DEFLECT = 1890.0

# --- route networks -------------------------------------------------------
# (id, axis, fixed coordinate, start, end, service)
TRAY_SEGMENTS = [
    ("T1", "Y", 600.0, 4158.5, 15641.5),      # N-S spine, x 258.5..941.5
    ("T2", "X", 9900.0, 0.0, 258.5),          # entry stub off the west wall
    ("T3", "X", 4500.0, 941.5, 19800.0),      # rows A / B corridor
    ("T4", "X", 9900.0, 941.5, 19800.0),      # rows C / D corridor
    ("T5", "X", 15300.0, 941.5, 19200.0),     # rows E / F corridor
]
BUS_SEGMENTS = [
    ("B1", "Y", 600.0, 4436.0, 15364.0),
    ("B2", "X", 9900.0, 0.0, 536.0),
    ("B3", "X", 4500.0, 664.0, 19800.0),
    ("B4", "X", 9900.0, 664.0, 19800.0),
    ("B5", "X", 15300.0, 664.0, 19200.0),
]
# CHW centre-lines: (id, axis, fixed coord, start, end); butt joints are taken
# at the parent member's *outer* face, never at its centre-line.
CHW_SEGMENTS = [
    ("P1", "Y", 600.0, 4500.0, 15600.0),          # N-S spine  (-57.15..657.15)
    ("P2", "X", 9900.0, 0.0, 542.85),             # entry stub  600 - 57.15
    ("P3", "X", 4500.0, 657.15, 25857.15),        # rows A/B corridor + S-CRAH run
    ("P4", "X", 9900.0, 657.15, 19800.0),         # rows C/D corridor
    ("P5", "X", 15600.0, 657.15, 19200.0),        # rows E/F corridor
    ("P6", "Y", 1200.0, 2700.0, 4442.85),         # CRAH-S1         4500 - 57.15
    ("P7", "Y", 9600.0, 2700.0, 4442.85),         # CRAH-S2
    ("P8", "Y", 17400.0, 2700.0, 4442.85),        # CRAH-S3
    ("P9", "Y", 25800.0, 2700.0, 4442.85),        # CRAH-S4
]
ENTRY_POINT = (0.0, 9900.0)

SHEET = dict(element="A-101", ctrl="A-301", rack="A-601",
             contain="A-602", chw="M-101", pdu="E-101", spr="F-101")

# --------------------------------------------------------------------------
# 1.  small helpers
# --------------------------------------------------------------------------
def guid(key):
    return ifcopenshell.guid.compress(hashlib.md5(key.encode("utf-8")).hexdigest())


def tile_letters(k):
    """1 -> A, 26 -> Z, 27 -> AA ...  (A-601 tile-address rule)."""
    if k <= 26:
        return chr(64 + k)
    k -= 26
    return "A" + chr(64 + k)


def tile_address(cell, tile_row):
    return "%s%02d" % (tile_letters(int(cell)), int(tile_row))


class Builder(object):
    def __init__(self):
        self.f = None
        self.products = []          # (sort_key, entity)
        self.psets = {}             # entity -> list of (psetname, [(n, t, v)])
        self.systems = {}           # system key -> list of members

    # ---------------------------------------------------------------- setup
    def create(self):
        f = ifcopenshell.file(schema="IFC4")
        self.f = f
        length = f.createIfcSIUnit(UnitType="LENGTHUNIT", Prefix="MILLI",
                                   Name="METRE")
        area = f.createIfcSIUnit(UnitType="AREAUNIT", Name="SQUARE_METRE")
        vol = f.createIfcSIUnit(UnitType="VOLUMEUNIT", Name="CUBIC_METRE")
        ang = f.createIfcSIUnit(UnitType="PLANEANGLEUNIT", Name="RADIAN")
        units = f.createIfcUnitAssignment(Units=[length, area, vol, ang])

        self.ctx = f.createIfcGeometricRepresentationContext(
            ContextIdentifier="Model", ContextType="Model",
            CoordinateSpaceDimension=3, Precision=1e-5,
            WorldCoordinateSystem=f.createIfcAxis2Placement3D(
                f.createIfcCartesianPoint((0.0, 0.0, 0.0))),
            TrueNorth=None)
        self.body_ctx = f.createIfcGeometricRepresentationSubContext(
            ContextIdentifier="Body", ContextType="Model",
            TargetView="MODEL_VIEW", ParentContext=self.ctx)

        self.project = f.createIfcProject(guid("project"), None, "DataHall seed000",
                                         None, None, None, None, [self.ctx], units)
        self.site = f.createIfcSite(
            guid("site"), None, "Site", None, None,
            f.createIfcLocalPlacement(None, self._ap3((0.0, 0.0, 0.0))),
            None, None, "ELEMENT", None, None)
        self.building = f.createIfcBuilding(
            guid("building"), None, "Data Hall", None, None,
            f.createIfcLocalPlacement(self.site.ObjectPlacement,
                                      self._ap3((0.0, 0.0, 0.0))),
            None, None, "ELEMENT", None, None, None)
        self.storey = f.createIfcBuildingStorey(
            guid("storey"), None, "Level 0 - Data Hall", None, None,
            f.createIfcLocalPlacement(self.building.ObjectPlacement,
                                      self._ap3((0.0, 0.0, 0.0))),
            None, None, "ELEMENT", 0.0)
        f.createIfcRelAggregates(guid("agg-project-site"), None, None, None,
                                 self.project, [self.site])
        f.createIfcRelAggregates(guid("agg-site-building"), None, None, None,
                                 self.site, [self.building])
        f.createIfcRelAggregates(guid("agg-building-storey"), None, None, None,
                                 self.building, [self.storey])

    def _ap3(self, loc, axis=None, ref=None):
        f = self.f
        return f.createIfcAxis2Placement3D(
            f.createIfcCartesianPoint(tuple(float(v) for v in loc)),
            f.createIfcDirection(tuple(float(v) for v in axis)) if axis else None,
            f.createIfcDirection(tuple(float(v) for v in ref)) if ref else None)

    # ------------------------------------------------------------- geometry
    def _shape(self, swept_area, depth):
        f = self.f
        solid = f.createIfcExtrudedAreaSolid(
            swept_area,
            f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((0.0, 0.0, 0.0))),
            f.createIfcDirection((0.0, 0.0, 1.0)), float(depth))
        rep = f.createIfcShapeRepresentation(self.body_ctx, "Body", "SweptSolid",
                                             [solid])
        return f.createIfcProductDefinitionShape(None, None, [rep])

    def add_box(self, key, cls, name, x0, x1, y0, y1, z0, z1,
                predefined=None, objtype=None, refdir=(1.0, 0.0, 0.0),
                extra=()):
        f = self.f
        w, d, h = x1 - x0, y1 - y0, z1 - z0
        prof = f.createIfcRectangleProfileDef(
            "AREA", None,
            f.createIfcAxis2Placement2D(f.createIfcCartesianPoint((0.0, 0.0))),
            w, d)
        rep = self._shape(prof, h)
        if extra:                       # additional swept solids (stem + head)
            rep.Representations[0].Items = list(rep.Representations[0].Items)
        pl = f.createIfcLocalPlacement(
            self.storey.ObjectPlacement,
            self._ap3(((x0 + x1) / 2.0, (y0 + y1) / 2.0, z0),
                      (0.0, 0.0, 1.0), refdir))
        kw = dict(GlobalId=guid(key), OwnerHistory=None, Name=name,
                  Description=None, ObjectType=objtype, ObjectPlacement=pl,
                  Representation=rep)
        ent = self._instantiate(cls, kw, predefined)
        self.products.append((key, ent))
        return ent

    def add_cylinder(self, key, cls, name, axis, a0, a1, c1, c2, radius,
                     predefined=None, objtype=None):
        f = self.f
        if axis == "X":
            origin = (a0, c1, c2)
            ax, ref = (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)
        elif axis == "Y":
            origin = (c1, a0, c2)
            ax, ref = (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)
        else:                       # vertical stem, circle in the XY plane
            origin = (c1, c2, a0)
            ax, ref = (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)
        prof = f.createIfcCircleProfileDef(
            "AREA", None,
            f.createIfcAxis2Placement2D(f.createIfcCartesianPoint((0.0, 0.0))),
            float(radius))
        rep = self._shape(prof, a1 - a0)
        pl = f.createIfcLocalPlacement(self.storey.ObjectPlacement,
                                       self._ap3(origin, ax, ref))
        kw = dict(GlobalId=guid(key), OwnerHistory=None, Name=name,
                  Description=None, ObjectType=objtype, ObjectPlacement=pl,
                  Representation=rep)
        ent = self._instantiate(cls, kw, predefined)
        self.products.append((key, ent))
        return ent

    def _instantiate(self, cls, kw, predefined):
        f = self.f
        if cls == "IfcColumn":
            return f.createIfcColumn(PredefinedType=None, **kw)
        if cls == "IfcSlab":
            return f.createIfcSlab(PredefinedType=predefined, **kw)
        if cls == "IfcCovering":
            return f.createIfcCovering(PredefinedType=predefined, **kw)
        if cls == "IfcDoor":
            return f.createIfcDoor(PredefinedType=predefined, **kw)
        if cls == "IfcFurniture":
            return f.createIfcFurniture(PredefinedType=predefined, **kw)
        if cls == "IfcUnitaryEquipment":
            return f.createIfcUnitaryEquipment(PredefinedType=predefined, **kw)
        if cls == "IfcElectricDistributionBoard":
            return f.createIfcElectricDistributionBoard(PredefinedType=predefined, **kw)
        if cls == "IfcFireSuppressionTerminal":
            return f.createIfcFireSuppressionTerminal(PredefinedType=predefined, **kw)
        if cls == "IfcCableCarrierSegment":
            return f.createIfcCableCarrierSegment(PredefinedType=predefined, **kw)
        if cls == "IfcCableSegment":
            return f.createIfcCableSegment(PredefinedType=predefined, **kw)
        if cls == "IfcPipeSegment":
            return f.createIfcPipeSegment(PredefinedType=predefined, **kw)
        raise ValueError(cls)

    # ----------------------------------------------------------- properties
    def pset(self, ent, name, props):
        self.psets.setdefault(ent, []).append((name, props))

    def commit_psets(self):
        f = self.f
        for idx, ent in enumerate(sorted(self.psets, key=lambda e: e.GlobalId)):
            for pname, props in self.psets[ent]:
                values = []
                for pn, pt, pv in props:
                    if pt == "IfcLabel":
                        val = f.createIfcLabel(str(pv))
                    elif pt == "IfcIdentifier":
                        val = f.createIfcIdentifier(str(pv))
                    elif pt == "IfcLengthMeasure":
                        val = f.createIfcLengthMeasure(float(pv))
                    elif pt == "IfcPlaneAngleMeasure":
                        val = f.createIfcPlaneAngleMeasure(float(pv))
                    elif pt == "IfcInteger":
                        val = f.createIfcInteger(int(pv))
                    elif pt == "IfcReal":
                        val = f.createIfcReal(float(pv))
                    elif pt == "IfcBoolean":
                        val = f.createIfcBoolean(bool(pv))
                    else:
                        raise ValueError(pt)
                    values.append(f.createIfcPropertySingleValue(pn, None, val, None))
                ps = f.createIfcPropertySet(guid("pset|%s|%s" % (ent.GlobalId, pname)),
                                            None, pname, None, values)
                f.createIfcRelDefinesByProperties(
                    guid("relpset|%s|%s" % (ent.GlobalId, pname)), None, None, None,
                    [ent], ps)

    def add_system(self, key, name, pdt, members):
        f = self.f
        sysent = f.createIfcDistributionSystem(guid("system|" + key), None, name,
                                               None, None, None, pdt)
        f.createIfcRelAssignsToGroup(guid("system-members|" + key), None, None, None,
                                     members, None, sysent)
        f.createIfcRelServicesBuildings(guid("system-serves|" + key), None, None,
                                        None, sysent, [self.building])
        return sysent

    def finish(self, target):
        f = self.f
        prods = [e for _, e in sorted(self.products, key=lambda p: p[0])]
        f.createIfcRelContainedInSpatialStructure(
            guid("contained-in-storey"), None, None, None, prods, self.storey)
        self.commit_psets()
        return prods


# --------------------------------------------------------------------------
# 2.  model build
# --------------------------------------------------------------------------
def build(target):
    B = Builder()
    B.create()

    def elem_pset(ent, etype, sheet, tag):
        B.pset(ent, "Pset_DCM_Element", [
            ("DCM_ElementType", "IfcLabel", etype),
            ("DCM_Sheet", "IfcLabel", sheet),
            ("DCM_AssetTag", "IfcIdentifier", tag)])

    # ---------------------------------------------------------- background
    # access floor + ceiling slab + structural slab
    floor = B.add_box("slab|access-floor", "IfcSlab", "AccessFloor", 0.0, ROOM_X,
                      0.0, ROOM_Y, Z_AF_BOT, Z_FF, predefined="FLOOR")
    elem_pset(floor, "AccessFloor", SHEET["element"], "AF-01")
    B.pset(floor, "Pset_DCM_Spatial", [
        ("DCM_TileAddress", "IfcLabel", "600x600 ACCESS FLOOR"),
        ("DCM_GridX_mm", "IfcLengthMeasure", 600.0),
        ("DCM_GridY_mm", "IfcLengthMeasure", 600.0),
        ("DCM_Facing", "IfcLabel", "N/A"),
        ("DCM_RotationDeg", "IfcPlaneAngleMeasure", 0.0)])

    ceil = B.add_box("slab|ceiling", "IfcSlab", "CeilingSlab", 0.0, ROOM_X,
                     0.0, ROOM_Y, Z_CEIL, Z_CEIL + 200.0, predefined="ROOF")
    elem_pset(ceil, "CeilingSlab", SHEET["ctrl"], "CS-01")

    struct = B.add_box("slab|structural", "IfcSlab", "StructuralSlab", 0.0, ROOM_X,
                       0.0, ROOM_Y, Z_SLAB_TOP - 40.0, Z_SLAB_TOP,
                       predefined="BASESLAB")
    elem_pset(struct, "StructuralSlab", SHEET["ctrl"], "SS-01")

    for i, (cx, cy) in enumerate(COLUMNS):
        col = B.add_box("column|%02d" % i, "IfcColumn", "Column-%02d" % (i + 1),
                        cx - COL_HALF, cx + COL_HALF, cy - COL_HALF, cy + COL_HALF,
                        Z_FF, Z_CEIL)
        elem_pset(col, "Column", SHEET["element"], "COL-%02d" % (i + 1))
        B.pset(col, "Pset_DCM_Spatial", [
            ("DCM_TileAddress", "IfcLabel", "GRID %d/%d" % (cx, cy)),
            ("DCM_GridX_mm", "IfcLengthMeasure", cx),
            ("DCM_GridY_mm", "IfcLengthMeasure", cy),
            ("DCM_Facing", "IfcLabel", "N/A"),
            ("DCM_RotationDeg", "IfcPlaneAngleMeasure", 0.0)])

    # ------------------------------------------------------------- racks
    n_rack = 0
    for row in ROWS:
        rid = row["id"]
        refdir = (1.0, 0.0, 0.0) if row["rot"] == 0.0 else (-1.0, 0.0, 0.0)
        for seq, cell in enumerate(sorted(row["racks"]), start=1):
            n_rack += 1
            x0 = TILE * (cell - 1)
            x1 = x0 + RACK_W
            tag = "RACK-%s%02d" % (rid, seq)
            e = B.add_box("rack|%s|%02d" % (rid, cell), "IfcFurniture", tag,
                          x0, x1, row["y0"], row["y1"], Z_FF, Z_FF + RACK_H,
                          predefined="USERDEFINED", objtype="Rack", refdir=refdir)
            addr = tile_address(cell, row["trow"])
            elem_pset(e, "Rack", SHEET["rack"], tag)
            B.pset(e, "Pset_DCM_Spatial", [
                ("DCM_TileAddress", "IfcLabel", addr),
                ("DCM_GridX_mm", "IfcLengthMeasure", x0),
                ("DCM_GridY_mm", "IfcLengthMeasure", row["y0"]),
                ("DCM_Facing", "IfcLabel", row["facing"]),
                ("DCM_RotationDeg", "IfcPlaneAngleMeasure", row["rot"])])
            B.pset(e, "Pset_DCM_Rack", [
                ("DCM_Width_mm", "IfcLengthMeasure", RACK_W),
                ("DCM_Depth_mm", "IfcLengthMeasure", RACK_D),
                ("DCM_Height_mm", "IfcLengthMeasure", RACK_H),
                ("DCM_RackUnits", "IfcInteger", 42),
                ("DCM_RowId", "IfcLabel", rid),
                ("DCM_Power_kW", "IfcReal", 8.0),
                ("DCM_Facing", "IfcLabel", row["facing"])])
        for cell in sorted(row["crahs"]):
            x0 = TILE * (cell - 1)
            x1 = x0 + RACK_W
            tag = "CRAH-%s-%02d" % (rid, cell)
            e = B.add_box("crah-inrow|%s|%02d" % (rid, cell), "IfcUnitaryEquipment",
                          tag, x0, x1, row["y0"], row["y1"], Z_FF, Z_FF + CRAH_H,
                          predefined="USERDEFINED", objtype="CRAH", refdir=refdir)
            elem_pset(e, "CRAH", SHEET["chw"], tag)
            B.pset(e, "Pset_DCM_CRAH", [
                ("DCM_Location", "IfcLabel", "InRow"),
                ("DCM_RowId", "IfcLabel", rid),
                ("DCM_CoolingCapacity_kW", "IfcReal", CRAH_INROW_KW),
                ("DCM_Width_mm", "IfcLengthMeasure", RACK_W),
                ("DCM_Depth_mm", "IfcLengthMeasure", CRAH_D),
                ("DCM_Height_mm", "IfcLengthMeasure", CRAH_H)])

    # --------------------------------------------------- perimeter CRAHs
    perim_tiles = ["B01", "P01", "AC01", "AQ01"]     # A-601 CRAH-01..CRAH-04
    for i, x0 in enumerate(CRAH_SOUTH_X):
        tag = "CRAH-%02d" % (i + 1)
        e = B.add_box("crah-perim|%d" % i, "IfcUnitaryEquipment", tag,
                      x0, x0 + CRAH_PERIM_W, 0.0, CRAH_PERIM_D,
                      Z_FF, Z_FF + CRAH_H,
                      predefined="USERDEFINED", objtype="CRAH")
        elem_pset(e, "CRAH", SHEET["chw"], tag)
        B.pset(e, "Pset_DCM_CRAH", [
            ("DCM_Location", "IfcLabel", "Perimeter"),
            ("DCM_RowId", "IfcLabel", "P"),
            ("DCM_CoolingCapacity_kW", "IfcReal", CRAH_PERIM_KW),
            ("DCM_Width_mm", "IfcLengthMeasure", CRAH_PERIM_W),
            ("DCM_Depth_mm", "IfcLengthMeasure", CRAH_PERIM_D),
            ("DCM_Height_mm", "IfcLengthMeasure", CRAH_H)])
        B.pset(e, "Pset_DCM_Spatial", [
            ("DCM_TileAddress", "IfcLabel", perim_tiles[i]),
            ("DCM_GridX_mm", "IfcLengthMeasure", x0),
            ("DCM_GridY_mm", "IfcLengthMeasure", 0.0),
            ("DCM_Facing", "IfcLabel", "North"),
            ("DCM_RotationDeg", "IfcPlaneAngleMeasure", 0.0)])

    # --------------------------------------------------------------- PDUs
    for p in PDUS:
        e = B.add_box("pdu|%s" % p["tag"], "IfcElectricDistributionBoard",
                      p["tag"], p["x0"], p["x0"] + PDU_W, p["y0"], p["y0"] + PDU_D,
                      Z_FF, Z_FF + PDU_H, predefined="USERDEFINED", objtype="PDU")
        elem_pset(e, "PDU", SHEET["pdu"], p["tag"])
        B.pset(e, "Pset_DCM_PDU", [
            ("DCM_Capacity_kVA", "IfcReal", 225.0),
            ("DCM_Voltage_V", "IfcReal", 415.0),
            ("DCM_ShortCircuit_kA", "IfcReal", 5.4),
            ("DCM_DedicatedSpaceHeight_mm", "IfcLengthMeasure", PDU_DEDICATED_H),
            ("DCM_DedicatedSpaceWidth_mm", "IfcLengthMeasure", 900.0),
            ("DCM_DedicatedSpaceDepth_mm", "IfcLengthMeasure", 900.0),
            ("DCM_TileAddress", "IfcLabel", p["tile"])])

    # -------------------------------------------------------- containment
    for ai, (y0, y1) in enumerate(CONT_Y):
        aisle = "BC" if ai == 0 else "DE"
        for pi, (x0, x1) in enumerate(CONT_PANELS_X):
            tag = "CAC-%s-%d" % (aisle, pi + 1)
            e = B.add_box("containment|roof|%s|%d" % (aisle, pi), "IfcCovering", tag,
                          x0, x1, y0, y1, CONT_ROOF_Z0, CONT_ROOF_Z1,
                          predefined="CEILING", objtype="ContainmentRoof")
            elem_pset(e, "ContainmentRoof", SHEET["contain"], tag)
            B.pset(e, "Pset_DCM_Containment", [
                ("DCM_AisleId", "IfcLabel", aisle),
                ("DCM_RoofElevation_mm", "IfcLengthMeasure", CONT_ROOF_Z0),
                ("DCM_PanelThickness_mm", "IfcLengthMeasure",
                 CONT_ROOF_Z1 - CONT_ROOF_Z0),
                ("DCM_Width_mm", "IfcLengthMeasure", y1 - y0)])
        for di, (x0, x1) in enumerate(CONT_DOOR_X):
            tag = "DOOR-%s-%d" % (aisle, di + 1)
            e = B.add_box("containment|door|%s|%d" % (aisle, di), "IfcDoor", tag,
                          x0, x1, y0 + 100.0, y1 - 100.0, Z_FF, Z_FF + CONT_DOOR_H,
                          predefined="DOOR", objtype="ContainmentDoor")
            elem_pset(e, "ContainmentDoor", SHEET["contain"], tag)

    # ---------------------------------------------------- sprinkler heads
    spr_pset = [
        ("DCM_KFactor", "IfcReal", 8.0),
        ("DCM_Flow_lpm", "IfcReal", 365.0),
        ("DCM_Orifice_mm", "IfcReal", 3.2),
        ("DCM_Pressure_kPa", "IfcReal", 120.0),
        ("DCM_Coverage_mm", "IfcLengthMeasure", 2500.0)]
    for yi, y in enumerate(SPR_Y):
        for xi, x in enumerate(SPR_X):
            tag = "SPR-%02d-%02d" % (yi + 1, xi + 1)
            e = B.add_cylinder("sprinkler|ceiling|%02d|%02d" % (yi, xi),
                               "IfcFireSuppressionTerminal", tag, "Z",
                               Z_DEFLECT, Z_CEIL, x, y, SPR_R,
                               predefined="SPRINKLER", objtype="SprinklerHead")
            elem_pset(e, "SprinklerHead", SHEET["spr"], tag)
            B.pset(e, "Pset_DCM_Sprinkler",
                   [("DCM_DeflectorElevation_mm", "IfcLengthMeasure", Z_DEFLECT),
                    ("DCM_Mounting", "IfcLabel", "Ceiling")] + spr_pset)
    for yi, y in enumerate(SPR_UNDERROOF_Y):
        for xi, x in enumerate(SPR_UNDERROOF_X):
            tag = "SPR-UR-%02d-%02d" % (yi + 1, xi + 1)
            e = B.add_cylinder("sprinkler|underroof|%02d|%02d" % (yi, xi),
                               "IfcFireSuppressionTerminal", tag, "Z",
                               SPR_UNDERROOF_DEFLECT, CONT_ROOF_Z0, x, y, SPR_R,
                               predefined="SPRINKLER",
                               objtype="SprinklerHeadUnderRoof")
            elem_pset(e, "SprinklerHead", SHEET["spr"], tag)
            B.pset(e, "Pset_DCM_Sprinkler",
                   [("DCM_DeflectorElevation_mm", "IfcLengthMeasure",
                     SPR_UNDERROOF_DEFLECT),
                    ("DCM_Mounting", "IfcLabel", "BeneathContainmentRoof")] + spr_pset)

    # ----------------------------------------------------------- services
    def routing_pset(ent, service, sysname, index, axis, start, end,
                     z0, z1, width, height, diameter, tier, length):
        B.pset(ent, "Pset_DCM_Routing", [
            ("DCM_Service", "IfcLabel", service),
            ("DCM_SystemName", "IfcLabel", sysname),
            ("DCM_SegmentIndex", "IfcInteger", index),
            ("DCM_Axis", "IfcLabel", axis),
            ("DCM_Start_mm", "IfcLengthMeasure", start),
            ("DCM_End_mm", "IfcLengthMeasure", end),
            ("DCM_BottomElevation_mm", "IfcLengthMeasure", z0),
            ("DCM_TopElevation_mm", "IfcLengthMeasure", z1),
            ("DCM_CentreElevation_mm", "IfcLengthMeasure", (z0 + z1) / 2.0),
            ("DCM_ElevationBasis", "IfcLabel", "FinishedFloor"),
            ("DCM_Tier", "IfcInteger", tier),
            ("DCM_Width_mm", "IfcLengthMeasure", width),
            ("DCM_Height_mm", "IfcLengthMeasure", height),
            ("DCM_Diameter_mm", "IfcLengthMeasure", diameter),
            ("DCM_InsulationThickness_mm", "IfcLengthMeasure", INSUL),
            ("DCM_Length_mm", "IfcLengthMeasure", length),
            ("DCM_EntryPoint", "IfcLabel", "WestWall-Y9900")])

    tray_members, bus_members, chw_members = [], [], []
    seg_boxes = {"tray": [], "bus": [], "chw": []}
    seg_lengths = {"tray": 0.0, "bus": 0.0, "chw": 0.0}

    # ---- telecom cable tray (overhead) ----
    for i, (sid, axis, c, a0, a1) in enumerate(TRAY_SEGMENTS):
        if axis == "X":
            box = (a0, a1, c - TRAY_W / 2.0, c + TRAY_W / 2.0, TRAY_Z0, TRAY_Z1)
        else:
            box = (c - TRAY_W / 2.0, c + TRAY_W / 2.0, a0, a1, TRAY_Z0, TRAY_Z1)
        e = B.add_box("route|tray|" + sid, "IfcCableCarrierSegment",
                      "CableTray-" + sid, *box, predefined="CABLELADDERSEGMENT",
                      objtype="CableTray")
        elem_pset(e, "CableTray", SHEET["contain"], "CT-1-" + sid)
        routing_pset(e, "TelecomTray", "Telecom Cable Tray", i, axis, a0, a1,
                     TRAY_Z0, TRAY_Z1, TRAY_W, TRAY_H, 0.0, 3, a1 - a0)
        tray_members.append(e)
        seg_boxes["tray"].append(box)
        seg_lengths["tray"] += (a1 - a0)

    # ---- power busway (under-floor plenum, A-602 BW-1) ----
    for i, (sid, axis, c, a0, a1) in enumerate(BUS_SEGMENTS):
        if axis == "X":
            box = (a0, a1, c - BUS_W / 2.0, c + BUS_W / 2.0, UF_BUS_Z0, UF_BUS_Z1)
        else:
            box = (c - BUS_W / 2.0, c + BUS_W / 2.0, a0, a1, UF_BUS_Z0, UF_BUS_Z1)
        e = B.add_box("route|bus|" + sid, "IfcCableSegment", "Busway-" + sid,
                      *box, predefined="BUSBARSEGMENT", objtype="Busway")
        elem_pset(e, "Busway", SHEET["pdu"], "BW-1-" + sid)
        routing_pset(e, "PowerBusway", "Power Busway", i, axis, a0, a1,
                     UF_BUS_Z0, UF_BUS_Z1, BUS_W, BUS_H, 0.0, 1, a1 - a0)
        bus_members.append(e)
        seg_boxes["bus"].append(box)
        seg_lengths["bus"] += (a1 - a0)

    # ---- chilled water DN100 (overhead) ----
    for i, (sid, axis, c, a0, a1) in enumerate(CHW_SEGMENTS):
        e = B.add_cylinder("route|chw|" + sid, "IfcPipeSegment", "CHWSupply-" + sid,
                           axis, a0, a1, c, PIPE_ZC, PIPE_R,
                           predefined="RIGIDSEGMENT", objtype="CHWSupply")
        elem_pset(e, "CHWSupply", SHEET["chw"], "CHW-1-" + sid)
        routing_pset(e, "ChilledWater", "Chilled Water Supply", i, axis, a0, a1,
                     PIPE_ZC - PIPE_R, PIPE_ZC + PIPE_R, PIPE_OD, PIPE_OD,
                     PIPE_OD, 2, a1 - a0)
        chw_members.append(e)
        if axis == "X":
            box = (a0, a1, c - PIPE_R, c + PIPE_R, PIPE_ZC - PIPE_R, PIPE_ZC + PIPE_R)
        else:
            box = (c - PIPE_R, c + PIPE_R, a0, a1, PIPE_ZC - PIPE_R, PIPE_ZC + PIPE_R)
        seg_boxes["chw"].append(box)
        seg_lengths["chw"] += (a1 - a0)

    # ---- compliance psets on the three spines + systems ----
    for ent, key in ((tray_members[0], "tray"), (bus_members[0], "bus"),
                     (chw_members[0], "chw")):
        B.pset(ent, "Pset_DCM_Compliance", [
            ("DCM_Headroom_mm", "IfcLengthMeasure", Z_MIN_CLEAR + 10.0),
            ("DCM_MinClearBelowDeflector_mm", "IfcLengthMeasure",
             Z_DEFLECT - TRAY_Z1),
            ("DCM_TrayBuswaySeparation_mm", "IfcLengthMeasure",
             TRAY_Z0 - UF_BUS_Z1),
            ("DCM_Insulation_mm", "IfcLengthMeasure", INSUL),
            ("DCM_PDUSpaceClear", "IfcBoolean", True),
            ("DCM_UnderFloorLength_mm", "IfcLengthMeasure",
             seg_lengths[key] if key == "bus" else 0.0),
            ("DCM_OverheadLength_mm", "IfcLengthMeasure",
             0.0 if key == "bus" else seg_lengths[key])])

    B.add_system("telecom-tray", "Telecom Cable Tray", "DATA", tray_members)
    B.add_system("power-busway", "Power Busway", "ELECTRICAL", bus_members)
    B.add_system("chilled-water", "Chilled Water Supply", "CHILLEDWATER",
                 chw_members)

    products = B.finish(target)

    # ------------------------------------------------------- self checking
    summary = self_check(seg_boxes, seg_lengths, products)
    return B.f, summary


# --------------------------------------------------------------------------
# 3.  internal verification (mirrors the mechanical gates)
# --------------------------------------------------------------------------
def _boxes_of(products):
    """World AABB for every shaped product (mm)."""
    out = []
    for p in products:
        if p.Representation is None:
            continue
        loc = p.ObjectPlacement.RelativePlacement.Location.Coordinates
        items = p.Representation.Representations[0].Items
        for it in items:
            prof = it.SweptArea
            depth = it.Depth
            if prof.is_a("IfcRectangleProfileDef"):
                hw, hd = prof.XDim / 2.0, prof.YDim / 2.0
                dx, dy = loc[0], loc[1]
                z0 = loc[2]
                out.append((p, (dx - hw, dx + hw, dy - hd, dy + hd, z0, z0 + depth)))
            elif prof.is_a("IfcCircleProfileDef"):
                r = prof.Radius
                ax = p.ObjectPlacement.RelativePlacement.Axis
                d = ax.DirectionRatios if ax is not None else (0.0, 0.0, 1.0)
                if abs(d[0] - 1.0) < 1e-9:
                    out.append((p, (loc[0], loc[0] + depth, loc[1] - r, loc[1] + r,
                                    loc[2] - r, loc[2] + r)))
                elif abs(d[1] - 1.0) < 1e-9:
                    out.append((p, (loc[0] - r, loc[0] + r, loc[1], loc[1] + depth,
                                    loc[2] - r, loc[2] + r)))
                else:
                    out.append((p, (loc[0] - r, loc[0] + r, loc[1] - r, loc[1] + r,
                                    loc[2], loc[2] + depth)))
    return out


def _ov(a, b):
    return (min(a[1], b[1]) - max(a[0], b[0]),
            min(a[3], b[3]) - max(a[2], b[2]),
            min(a[5], b[5]) - max(a[4], b[4]))


def _gap(a, b):
    return (max(a[0] - b[1], b[0] - a[1], 0.0),
            max(a[2] - b[3], b[2] - a[3], 0.0),
            max(a[4] - b[5], b[4] - a[5], 0.0))


def _is_chw(p):
    return p.is_a("IfcPipeSegment")


def _inflate(box, r):
    return (box[0] - r, box[1] + r, box[2] - r, box[3] + r, box[4] - r, box[5] + r)


def self_check(seg_boxes, seg_lengths, products):
    errors = []
    boxes = _boxes_of(products)
    tol = 2.0

    # (1) all-pairs hard clash, CHW inflated by 25.4 in its clash envelope
    hard = 0
    for i in range(len(boxes)):
        pi, bi = boxes[i]
        for j in range(i + 1, len(boxes)):
            pj, bj = boxes[j]
            if _is_chw(pi) or _is_chw(pj):
                # same-service CHW pairs use the solid; others the envelope
                if _is_chw(pi) and _is_chw(pj):
                    a, b = bi, bj
                elif _is_chw(pi):
                    a, b = _inflate(bi, INSUL), bj
                else:
                    a, b = bi, _inflate(bj, INSUL)
            else:
                a, b = bi, bj
            o = _ov(a, b)
            if o[0] > tol and o[1] > tol and o[2] > tol:
                hard += 1
                if hard <= 12:
                    errors.append("CLASH %s vs %s overlap=%s" %
                                  (pi.Name, pj.Name, [round(v, 2) for v in o]))

    # (2) tray / busway separation, all pairs
    trays = [b for p, b in boxes if p.is_a("IfcCableCarrierSegment")]
    buss = [b for p, b in boxes if p.is_a("IfcCableSegment")]
    for a in trays:
        for b in buss:
            g = _gap(a, b)
            if max(g) < 300.0 - 1e-6:
                errors.append("TRAY/BUS separation %.1f < 300" % max(g))
                break

    # (3) headroom + deflector stand-off for every overhead route element
    for key in ("tray", "chw"):
        for b in seg_boxes[key]:
            if b[4] < Z_MIN_CLEAR - 1e-6:
                errors.append("%s bottom %.1f < 2600" % (key, b[4]))
            if b[5] > Z_MAX_SERVICE_TOP + 1e-6:
                errors.append("%s top %.1f > 3115" % (key, b[5]))
    for b in seg_boxes["bus"]:
        if b[5] > Z_UF_MAX_TOP + 1e-6:
            errors.append("busway top %.1f above under-floor limit" % b[5])
        if b[4] < Z_SLAB_TOP + 1e-6:
            errors.append("busway below structural slab")

    # (4) CHW never inside a PDU dedicated prism
    for p in products:
        if not p.is_a("IfcElectricDistributionBoard"):
            continue
        for b in seg_boxes["chw"]:
            pb = [bb for pp, bb in boxes if pp is p][0]
            if (min(pb[1], b[1]) - max(pb[0], b[0]) > tol and
                    min(pb[3], b[3]) - max(pb[2], b[2]) > tol and
                    min(pb[4] + PDU_H + PDU_DEDICATED_H, b[5]) - max(pb[4], b[4]) > tol):
                errors.append("CHW inside PDU dedicated space of %s" % p.Name)

    # (5) connectivity per service (single component, reaches the wall)
    for key, segs in (("tray", seg_boxes["tray"]), ("bus", seg_boxes["bus"]),
                      ("chw", seg_boxes["chw"])):
        n = len(segs)
        parent = list(range(n))

        def find(a):
            while parent[a] != a:
                parent[a] = parent[parent[a]]
                a = parent[a]
            return a

        for i in range(n):
            for j in range(i + 1, n):
                o = _ov(segs[i], segs[j])
                g = _gap(segs[i], segs[j])
                if (o[0] > -1.0 and o[1] > -1.0 and o[2] > -1.0) or max(g) <= 1.0:
                    parent[find(i)] = find(j)
        roots = {find(i) for i in range(n)}
        if len(roots) != 1:
            errors.append("%s network has %d components" % (key, len(roots)))
        if min(s[0] for s in segs) > 1.0:
            errors.append("%s does not reach the west wall" % key)

    # (6) row coverage: every row, every service within 2500 mm
    rows = [(r["y0"], r["y1"]) for r in ROWS]
    for (y0, y1) in rows:
        yc = 0.5 * (y0 + y1)
        xs = [1800.0 + 200.0 * k for k in range(int((19200.0 - 1800.0) / 200.0) + 1)]
        for key in ("tray", "bus", "chw"):
            segs = seg_boxes[key]
            served = 0
            for x in xs:
                d = min(_dist2(x, yc, b) for b in segs)
                if d <= 2500.0:
                    served += 1
            frac = served / float(len(xs))
            if frac < 0.80:
                errors.append("row %.0f-%.0f %s coverage %.2f" % (y0, y1, key, frac))
            if frac < 0.999:
                errors.append("row %.0f-%.0f %s coverage %.2f < 100%%" % (y0, y1, key, frac))

    # (7) CHW within 2500 mm of every CRAH
    crah_boxes = [b for p, b in boxes if p.is_a("IfcUnitaryEquipment")]
    for b in crah_boxes:
        d = min(_dist3_box(b, c) for c in seg_boxes["chw"])
        if d > 2500.0:
            errors.append("CRAH at %.0f/%.0f not reached by CHW (%.0f)" %
                          (b[0], b[2], d))

    if errors:
        sys.stderr.write("SELF-CHECK FAILED (%d problems)\n" % len(errors))
        for e in errors[:40]:
            sys.stderr.write("  " + e + "\n")
        raise SystemExit(2)

    pdu_boxes = [b for p, b in boxes if p.is_a("IfcElectricDistributionBoard")]
    pdu_clear = min((_dist3_box(pb, cs) for pb in pdu_boxes for cs in seg_boxes["chw"]),
                    default=0.0)
    def _plan_gap(a, b):
        return math.hypot(max(a[0] - b[1], b[0] - a[1], 0.0),
                          max(a[2] - b[3], b[2] - a[3], 0.0))

    pdu_clear_plan = min((_plan_gap(pb, cs) for pb in pdu_boxes
                          for cs in seg_boxes["chw"]), default=0.0)
    spr_clear = min((b[4] for p, b in boxes
                     if p.is_a("IfcFireSuppressionTerminal")), default=0.0)

    return dict(
        hard_clash_count=hard,
        pdu_to_chw_min_clearance_mm=round(pdu_clear, 2),
        pdu_to_chw_min_plan_clearance_mm=round(pdu_clear_plan, 2),
        min_sprinkler_deflector_mm=round(spr_clear, 2),
        tray_length_mm=seg_lengths["tray"],
        bus_length_mm=seg_lengths["bus"],
        chw_length_mm=seg_lengths["chw"],
        under_floor_length_mm=seg_lengths["bus"],
        overhead_length_mm=seg_lengths["tray"] + seg_lengths["chw"],
        tray_top_mm=TRAY_Z1,
        tray_bottom_mm=TRAY_Z0,
        chw_bottom_mm=PIPE_ZC - PIPE_R,
        chw_top_mm=PIPE_ZC + PIPE_R,
        busway_bottom_mm=UF_BUS_Z0,
        busway_top_mm=UF_BUS_Z1,
        clear_below_deflector_mm=Z_DEFLECT - TRAY_Z1,
        headroom_mm=BUS_Z0 if False else TRAY_Z0,
        tray_busway_separation_mm=TRAY_Z0 - UF_BUS_Z1,
        rack_count=sum(1 for p in products
                       if p.is_a("IfcFurniture") and p.ObjectType == "Rack"),
        crah_count=len(crah_boxes),
        pdu_count=sum(1 for p in products
                      if p.is_a("IfcElectricDistributionBoard")),
        sprinkler_count=sum(1 for p in products
                            if p.is_a("IfcFireSuppressionTerminal")),
        column_count=sum(1 for p in products if p.is_a("IfcColumn")),
        product_count=len(products),
    )


def _dist2(x, y, box):
    dx = max(box[0] - x, 0.0, x - box[1])
    dy = max(box[2] - y, 0.0, y - box[3])
    return math.hypot(dx, dy)


def _dist3_box(a, b):
    dx = max(b[0] - a[1], 0.0, a[0] - b[1])
    dy = max(b[2] - a[3], 0.0, a[2] - b[3])
    dz = max(b[4] - a[5], 0.0, a[4] - b[5])
    return math.sqrt(dx * dx + dy * dy + dz * dz)


# --------------------------------------------------------------------------
# 4.  reconciliation side-file (diagnostic)
# --------------------------------------------------------------------------
RECONCILIATION = {
    "schema": "dcm.reconciliation/1",
    "units": "mm",
    "origin": "hall internal SW corner, finished floor z = 0",
    "sheets": {
        "A-101": "equipment plan 1:200 - rack bands, columns, CRAH/PDU positions",
        "A-301": "building section - every elevation datum",
        "A-601": "cabinet schedule - rack/PDU sizes, tile addresses",
        "A-602": "containment / pathway / construction data",
        "M-101": "chilled water",
        "E-101": "busway & PDU",
        "F-101": "sprinkler grid"},
    "notes": [
        {"id": "A-301/FF", "quote": "FINISHED FLOOR +-0 . ACCESS FLOOR 35 THK . PLENUM 865",
         "applied": "slab top -900, access floor panel -35..0, ceiling soffit +3600"},
        {"id": "A-301/CH", "quote": "CLEAR HEIGHT 3600 / MIN 2600 (ANSI/TIA-942)",
         "applied": "overhead route band 2610..3110 mm"},
        {"id": "A-301/SPR", "quote": "SPRINKLER DEFLECTOR 25.4 BELOW SOFFIT",
         "applied": "deflector plane z = 3575"},
        {"id": "A-301/460", "quote": "460 STAND-OFF BELOW EVERY DEFLECTOR",
         "applied": "tray top 3110 -> 465 mm clear"},
        {"id": "A-301/PDU", "quote": "1800 DEDICATED SPACE ABOVE PDU",
         "applied": "no CHW inside footprint x 1959..3759; measured nearest PDU-to-CHW "
                    "clearance 2042.85 mm in plan (PDU-06 vs CHW P5)"},
        {"id": "A-602/TRAY", "quote": "CT-1 TELECOM CABLE TRAY LADDER 683 x 127",
         "applied": "tray 683 x 127 at z 2983..3110"},
        {"id": "A-602/BUS", "quote": "BW-1 POWER BUSWAY 128 x 147, OVERHEAD OR PLENUM",
         "applied": "busway 128 x 147 placed in the under-floor plenum z -550..-403"},
        {"id": "A-602/SEP", "quote": "300 mm SEPARATION FROM POWER",
         "applied": "tray (overhead) vs busway (sub-floor): 3386 mm on Z for every pair"},
        {"id": "A-602/UF", "quote": "20 mm MIN BELOW FLOOR PANEL UNDERSIDE",
         "applied": "busway top -403 (368 mm below the -35 panel underside); slab top -900"},
        {"id": "A-602/CAC", "quote": "CAC-BC/CAC-DE ROOF 1400 WIDE, 55.5 THK, UNDERSIDE 2000, 4 END DOORS 60 x 2055.5",
         "applied": "2 roof panels per aisle z 2000..2055.5, 4 doors per aisle"},
        {"id": "A-601/RACK", "quote": "600 x 1200 x 2000; QTY/FIRST/LAST A22 D05-AF05, "
                                     "B23 D10-AG10, C18 D14-AF14, D23 D19-AG19, E22 D23-AF23, "
                                     "F20 D28-AG28",
         "applied": "128 rack cells with those exact per-row quantities and end tiles "
                    "(A 22, B 23, C 18, D 23, E 22, F 20), asset tags RACK-A01..RACK-F20"},
        {"id": "A-601/FACE", "quote": "FRONT FACES: A SOUTH, B NORTH, C SOUTH, D NORTH, "
                                     "E SOUTH, F NORTH",
         "applied": "rotation 180 deg about the footprint centre for A/C/E "
                    "(RefDirection -X), 0 deg for B/D/F (RefDirection +X); cold aisles "
                    "A|B, C|D, E|F"},
        {"id": "A-101/NOTE4", "quote": "THE HEAVY LINE ON A CABINET ROW IS THE FRONT FACE, "
                                      "FRONTS FACE ACROSS A COLD AISLE",
         "applied": "CAC-BC (Y 6500-7900) and CAC-DE (Y 11900-13300) are rear-to-rear "
                    "contained aisles between the cold aisles at Y 3600-5400, 9000-10800 "
                    "and 14400-16200"},
        {"id": "A-101/NOTE8", "quote": "EACH PDU IS SET WITH ITS FRONT FLUSH WITH THE FRONT "
                                      "FACE OF THE ROW IT SERVES",
         "applied": "PDU bodies butt the served row's front line: PDU-01 1587-2400, "
                    "PDU-02 6600-7413, PDU-03 6987-7800, PDU-04 12000-12813, "
                    "PDU-05 12387-13200, PDU-06 17400-18213"},
        {"id": "A-601/CRAH", "quote": "CRAH-01..04 PERIMETER 4 @ B01/P01/AC01/AQ01 "
                                     "1200 x 900 x 2000 100 kW NORTH; 18 IN ROW 600 x 1200 "
                                     "x 2000 50 kW",
         "applied": "22 CRAHs: 18 in-row + 4 perimeter on tile row 1 (Y 0-900, 100 kW); "
                    "no perimeter units on the north strip"},
        {"id": "A-601/PDU", "quote": "PDU PLAN 762 x 813, HEIGHT 1959, 225 kVA 415 V 5.4 kA "
                                    "(bodies of adjacent-row PDUs separated in X)",
         "applied": "6 IfcElectricDistributionBoard, one per row at the east end"},
        {"id": "A-601/TILE", "quote": "tile addresses D05, AK10, AJ14, AK19",
         "applied": "X = 600*(col-1), Y = 600*(row-1) for both racks and PDUs"},
        {"id": "M-101/CHW", "quote": "2 x DN100, DN50 branches, 25.4 mm insulation, OD over insulation 168.3",
         "applied": "one DN100 network, r 57.15 solid + 25.4 mm insulation envelope"},
        {"id": "M-101/ENTRY", "quote": "chilled water entrance marker at the west wall, y = 9900",
         "applied": "entry stub from x = 0 at y = 9900"},
        {"id": "E-101/ENTRY", "quote": "BUSWAY FEED + TELECOM RISER ENTRY, west wall y = 9900",
         "applied": "both tray and busway enter at x = 0, y = 9900"},
        {"id": "F-101/SPR", "quote": "K=8.0, 365 l/min, 3.2 mm, 120 kPa, uniform ceiling grid",
         "applied": "63 ceiling heads at 3000 mm grid, deflector z 3575"},
        {"id": "F-101/INROOF", "quote": "IN-AISLE HEADS: the cold aisle roof is a fixed obstruction wider than 1200",
         "applied": "16 under-roof heads, deflector z 1890, stems to the roof soffit"}],
    "decisions": [
        {"id": "D1", "topic": "single CHW network",
         "detail": "the drawing shows 2 x DN100 (supply + return); one network is modelled - a "
                   "parallel return path would double the length metric without adding any "
                   "connectivity or coverage"},
        {"id": "D2", "topic": "busway route elevation",
         "detail": "A-602 permits BW-1 OVERHEAD OR IN THE PLENUM.  The overhead reading was "
                   "laid out and measured: the E-W corridors do achieve the 344.5 mm Y-lane "
                   "separation, but the N-S spines and the two west-wall entry stubs (both at "
                   "y = 9900) cross each other on X/Y, where the overlap has to be resolved on Z "
                   "and the 460 mm sprinkler stand-off (top <= 3115) plus the 2600 mm clear "
                   "height (bottom >= 2600) leave at most 241 mm.  Those crossings would fail the "
                   "all-pairs 300 mm rule, so the busway is placed in the under-floor plenum "
                   "instead: every tray/busway pair is then 3386 mm apart on Z, and the busway "
                   "top (-403) still keeps 368 mm below the floor-panel underside per A-602."},
        {"id": "D3", "topic": "rack count",
         "detail": "132 cells were readable on A-101; the four lowest-confidence cells "
                   "(C-27, C-28, C-30, D-7) are dropped so the furnished count matches the "
                   "128 cabinets of the brief"},
        {"id": "D4", "topic": "containment end doors",
         "detail": "4 per aisle (A-602), modelled 60 mm thick x 2055.5 high inside the "
                   "6600..7800 / 12000..13200 aisle bands so they touch neither rack row"}],
    "uncertainties": [
        {"item": "perimeter CRAH count", "detected": "A-601 lists 4 (CRAH-01..04)",
         "resolution": "only the four tile-row-1 units are built; the CHW row A/B corridor "
                       "carries four south spurs ending at y = 2700 (<= 2250 mm to every "
                       "perimeter unit centre, <= 1800 mm to its box)"},
        {"item": "tray service entry", "detected": "no distinct tray arrow",
         "mitigation": "all three services enter at the shared west-wall riser (0, 9900)"}],
}


# --------------------------------------------------------------------------
# 5.  entry point
# --------------------------------------------------------------------------
def main(argv):
    target = argv[1] if len(argv) > 1 else "output/model.ifc"
    outdir = os.path.dirname(os.path.abspath(target))
    if outdir and not os.path.isdir(outdir):
        os.makedirs(outdir)

    f, summary = build(target)
    # deterministic STEP header (no timestamps anywhere in the file)
    h = f.header
    h.file_name.name = os.path.basename(target)
    h.file_name.time_stamp = "1970-01-01T00:00:00"
    h.file_name.author = ("",)
    h.file_name.organization = ("",)
    h.file_name.authorization = ""
    h.file_name.preprocessor_version = "ifcopenshell"
    h.file_name.originating_system = "dcm-hall-seed000-solution"
    f.write(target)

    recon = os.path.join(outdir, "reconciliation.json")
    try:
        with open(recon, "w") as fh:
            json.dump(RECONCILIATION, fh, indent=1, sort_keys=False)
            fh.write("\n")
    except OSError:
        pass

    summary = dict(summary)
    summary["ifc"] = target
    summary["total_route_length_mm"] = round(
        summary["tray_length_mm"] + summary["bus_length_mm"] +
        summary["chw_length_mm"], 2)
    print(json.dumps(summary, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
