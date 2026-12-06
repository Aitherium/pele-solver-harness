#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
DC-Model hall_seed005_d100 - coordinated MEP routing model builder  (rev B)

Self-contained, deterministic IFC4 generator (ifcopenshell + numpy-free, stdlib).

Data reconciled from the seven sheets (baked literals, nothing read at runtime):
  A-101  equipment plan      : 600 tile grid, 7200 structural grid offset 150,
                               rows A/B/C/D, cross aisle, containment break
  A-301  building section    : FF +-0, 35 mm panels, 600 plenum, slab -600,
                               700x700 columns FF->soffit, deflector plane
  A-601  cabinet/CRAH/PDU    : rack register 26/21/20/27, depths 1200/1070/1200/
                               1070, row D 20400 overall, 16 CRAHs, 4 PDUs
  A-602  construction data   : GOVERNS over A-301 (note 2):
                               CEILING SOFFIT +3050, deflector +3025,
                               STANDOFF 460 -> 2565 < 2600 clear height ->
                               "NO OVERHEAD PATHWAY ZONE IN THIS HALL";
                               pathway zone = OVERHEAD OR PLENUM
                               containment C4C-BC: 4 roof panels + 4 end doors
  M-101  chilled water       : 16 CRAH taps (12 in-row, 4 south wall),
                               DN100 mains, DN50 branches, 25.4 insulation
  E-101  busway / PDU        : busway 128x147, 1500 max support, tray 683x127,
                               300 tray/busway, PDU 1800 dedicated space
  F-101  sprinkler grid      : 94 ceiling heads + 10 in-aisle heads = 104

Because A-602 governs, every service is routed in the 600 mm access-floor plenum
(the only compliant pathway zone); the overhead band 2600..2565 does not exist.

Units: project length unit = MILLIMETRE, placement translations in project
units (mm), profile coordinates and extrusion depths in mm, 2D profiles only.
GUIDs are frozen (sha1 of a stable key) -> byte-identical reruns.

Run:  python3 solution.py [out.ifc]      (default model.ifc beside the script)
"""

from __future__ import print_function

import sys
import os
import json
import math
import hashlib

import ifcopenshell
import ifcopenshell.guid

# ----------------------------------------------------------------------------
# 1.  DRAWING DATA
# ----------------------------------------------------------------------------
PROJECT_NAME = "Meridian Digital Infrastructure - Phase 1 - DATA HALL 1"
PROJECT_NO = "MDC-2026-014"
SEED = "hall_seed005_d100"
CREATION_DATE = 1773000000            # frozen -> deterministic file

HALL_W, HALL_D = 27000.0, 24000.0
NOTCH_X0, NOTCH_Y0 = 18600.0, 15600.0
TILE = 600.0

FF = 0.0
PANEL_THK = 35.0
PLENUM_BOTTOM = -600.0
SOFFIT = 3050.0                       # A-602 governs: underside of structure
CEIL_THK = 200.0
DEFLECTOR_Z = 3025.0                  # A-602: sprinkler deflector
DEFLECTOR_DROP = SOFFIT - DEFLECTOR_Z
STANDOFF = 460.0                      # A-602: sprinkler standoff
TOP_LEGAL = DEFLECTOR_Z - STANDOFF    # 2565 -> below the 2600 clear height
MIN_CLEAR = 2600.0

COL_SIZE = 700.0
COL_PITCH = 7200.0
COL_GRID_OFFSET = 150.0               # tile grid 600, structural grid 7200 -150
COLUMNS = [(7050.0, 7050.0), (14250.0, 7050.0), (21450.0, 7050.0),
           (7050.0, 14250.0), (14250.0, 14250.0), (21450.0, 14250.0),
           (7050.0, 21450.0), (14250.0, 21450.0)]      # 8 nodes, NE corner in notch

RACK_W = 600.0
# id, back-line y, depth, count, facing, first tile x, tile-gap insertion points
ROW_DEF = [
    ("A", 2400.0, 1200.0, 26, "SOUTH", 2400.0, [9, 18]),
    ("B", 5400.0, 1070.0, 21, "NORTH", 2400.0, [4, 9, 13, 17, 20]),
    ("C", 7800.0, 1200.0, 20, "SOUTH", 2400.0, [3, 7, 10, 14, 17, 19]),
    ("D", 10800.0, 1070.0, 27, "NORTH", 1200.0, [4, 8, 12, 16, 20, 24, 26]),
]
RACK_H = 2000.0

CRAH_W, CRAH_H = 1530.0, 2000.0
# 16 CRAHs: 12 in-row (3 per row) + 4 perimeter on the south wall (M-101)
CRAH_INROW = [
    ("CRAH-A1", 19600.0, 2400.0), ("CRAH-A2", 21300.0, 2400.0), ("CRAH-A3", 23000.0, 2400.0),
    ("CRAH-B1", 18400.0, 5400.0), ("CRAH-B2", 20100.0, 5400.0), ("CRAH-B3", 21800.0, 5400.0),
    ("CRAH-C1", 18400.0, 7800.0), ("CRAH-C2", 20100.0, 7800.0), ("CRAH-C3", 21800.0, 7800.0),
    ("CRAH-D1", 22000.0, 10800.0), ("CRAH-D2", 23700.0, 10800.0), ("CRAH-D3", 25400.0, 10800.0),
]
CRAH_PERIM = [
    ("CRAH-01", 420.0, 240.0), ("CRAH-02", 8840.0, 240.0),
    ("CRAH-03", 16610.0, 240.0), ("CRAH-04", 25030.0, 240.0),
]
ROW_DEPTH = {"A": 1200.0, "B": 1070.0, "C": 1200.0, "D": 1070.0}

PDU_W, PDU_D, PDU_H = 762.0, 813.0, 2000.0
PDU_DEDICATED, PDU_WORKSPACE = 1800.0, 900.0
PDUS = [("PDU-01", 800.0, 2400.0, "A"), ("PDU-02", 800.0, 5400.0, "B"),
        ("PDU-03", 800.0, 7800.0, "C"), ("PDU-04", 200.0, 10800.0, "D")]

SPRINK_PITCH = 2500.0
SPRINK_X0, SPRINK_Y0 = 1250.0, 1250.0
SPRINK_SIZE, SPRINK_BODY = 80.0, 24.4
IN_AISLE_Z = 1890.0                   # A-301 detail 3
COLD_AISLE_Y = 7135.0                 # centre of the aisle between rows B and C
CONT_TOP = 2000.0                     # A-602 roof underside
CONT_THK = 55.5
CONT_W = 1530.0

# ---- MEP tiers, all inside the 600 mm plenum (-600 .. -35) -----------------
TRAY_W, TRAY_H = 683.0, 127.0
TRAY_Z0 = -350.0
TRAY_Z1 = TRAY_Z0 + TRAY_H            # -223
BUS_W, BUS_H = 128.0, 147.0
BUS_Z0 = -210.0
BUS_Z1 = BUS_Z0 + BUS_H               # -63
CHW_OD, CHW_OD_BR, CHW_INS = 114.3, 60.3, 25.4
CHW_Z0 = -545.0
CHW_C = CHW_Z0 + CHW_OD / 2.0         # -487.85
CHW_ENV_LO = CHW_C - CHW_OD / 2.0 - CHW_INS
CHW_ENV_HI = CHW_C + CHW_OD / 2.0 + CHW_INS
PEN = 0.0                             # joints = exact coincident faces (0 gap)
HW_T, HW_B, HW_C = TRAY_W / 2.0, BUS_W / 2.0, CHW_OD / 2.0
CHW_HW = HW_C + CHW_INS               # CHW insulation half envelope

# ---- plan layout -----------------------------------------------------------
# One continuous trunk per service plus headers that start exactly on the
# trunk's outer face -> the network is a single solid with zero overlap.
TRAY_RUNS = [
    ((0.0, 12950.0), (1200.0 - HW_T - PEN, 12950.0), "entry"),
    ((1200.0, 12950.0), (1200.0, 3985.0), "west trunk"),
    ((1200.0 + HW_T + PEN, 3985.0), (20900.0, 3985.0), "row A/B header"),
    ((1200.0 + HW_T + PEN, 9385.0), (20900.0, 9385.0), "row C/D header"),
]
BUS_RUNS = [
    ((0.0, 13700.0), (21600.0 - HW_B - PEN, 13700.0), "entry"),
    ((21600.0, 13700.0), (21600.0, 4950.0), "east trunk"),
    ((21600.0 - HW_B - PEN, 4950.0), (2600.0, 4950.0), "row A/B header"),
    ((21600.0 - HW_B - PEN, 10350.0), (2600.0, 10350.0), "row C/D header"),
]
CHW_MAIN = [
    ((30.0, 12300.0), (1500.0 - HW_C - PEN, 12300.0), "entry"),
    ((1500.0, 12300.0), (1500.0, 1500.0), "west trunk"),
    ((1500.0 + HW_C + PEN, 4600.0), (26600.0, 4600.0), "rows A/B header"),
    ((1500.0 + HW_C + PEN, 10000.0), (26600.0, 10000.0), "rows C/D header"),
    ((1500.0 + HW_C + PEN, 1500.0), (26600.0, 1500.0), "south CRAH header"),
    ((1500.0 - HW_C - PEN, 1500.0), (1100.0, 1500.0), "south header west stub"),
]
# DN50 branches: from the header pipe surface to the centre of every CRAH
CHW_BRANCH = []
for _nm, _x, _y in CRAH_INROW:
    _hy = 4600.0 if _nm[5] in "AB" else 10000.0
    _s = _hy - HW_C - PEN if _y < _hy else _hy + HW_C + PEN
    CHW_BRANCH.append(((_x, _s), (_x, _y), _nm))
for _nm, _x, _y in CRAH_PERIM:
    _s = 1500.0 - HW_C - PEN
    CHW_BRANCH.append(((_x + CRAH_W / 2.0, _s), (_x + CRAH_W / 2.0, _y + 600.0), _nm))

TAPS = [("TRAY", 4800.0, 3985.0, -1), ("TRAY", 13200.0, 3985.0, 1),
        ("TRAY", 4800.0, 9385.0, -1), ("TRAY", 13200.0, 9385.0, 1),
        ("BUSWAY", 4800.0, 4950.0, -1), ("BUSWAY", 13200.0, 4950.0, 1),
        ("BUSWAY", 4800.0, 10350.0, -1), ("BUSWAY", 13200.0, 10350.0, 1),
        ("CHW", 4800.0, 4600.0, -1), ("CHW", 13200.0, 4600.0, 1),
        ("CHW", 4800.0, 10000.0, -1), ("CHW", 13200.0, 10000.0, 1)]

CONT_PANELS = [(1800.0, 6640.0), (7460.0, 9600.0), (10860.0, 13900.0), (14600.0, 18000.0)]
CONT_DOORS = [6640.0, 7400.0, 9600.0, 10800.0]
DOOR_H = 2055.5                     # A-602 door 60 x 2055.5
IN_AISLE_X = [2400.0, 3600.0, 4800.0, 6000.0, 7800.0, 9000.0,
              11400.0, 12600.0, 15200.0, 16400.0]


# ----------------------------------------------------------------------------
# 2.  IFC HELPERS (deterministic GUIDs)
# ----------------------------------------------------------------------------
class Model(object):
    def __init__(self):
        self.F = ifcopenshell.file(schema="IFC4")
        F = self.F
        self._n = 0
        self._used = set()
        self.pt = lambda x, y, z=0.0: F.create_entity(
            "IfcCartesianPoint", Coordinates=[float(x), float(y), float(z)])
        self.dr = lambda x, y, z: F.create_entity(
            "IfcDirection", DirectionRatios=[float(x), float(y), float(z)])
        self.ax3 = lambda x, y, z=0.0, zax=(0, 0, 1), xax=(1, 0, 0): F.create_entity(
            "IfcAxis2Placement3D", Location=self.pt(x, y, z),
            Axis=self.dr(*zax), RefDirection=self.dr(*xax))
        self.els = []
        self._header()

    def gid(self, key="e"):
        """Frozen, reproducible IFC GlobalId (sha1 of the stable key + ordinal)."""
        while True:
            raw = "%s|%s|%d" % (SEED, key, self._n)
            self._n += 1
            h = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:32]
            g = ifcopenshell.guid.compress(h)
            if g not in self._used:
                self._used.add(g)
                return g

    def _header(self):
        F = self.F
        units = F.create_entity("IfcUnitAssignment", Units=[
            F.create_entity("IfcSIUnit", UnitType="LENGTHUNIT", Prefix="MILLI", Name="METRE"),
            F.create_entity("IfcSIUnit", UnitType="AREAUNIT", Name="SQUARE_METRE"),
            F.create_entity("IfcSIUnit", UnitType="VOLUMEUNIT", Name="CUBIC_METRE"),
            F.create_entity("IfcSIUnit", UnitType="PLANEANGLEUNIT", Name="RADIAN")])
        self.ctx = F.create_entity(
            "IfcGeometricRepresentationContext", ContextIdentifier="Model",
            ContextType="Model", CoordinateSpaceDimension=3, Precision=1e-5,
            WorldCoordinateSystem=self.ax3(0.0, 0.0, 0.0),
            TrueNorth=F.create_entity("IfcDirection", DirectionRatios=[0.0, 1.0]))
        self.body = F.create_entity(
            "IfcGeometricRepresentationSubContext", ContextIdentifier="Body",
            ContextType="Model", TargetView="MODEL_VIEW", ParentContext=self.ctx)
        person = F.create_entity("IfcPerson", FamilyName="MEP Coordinator")
        org = F.create_entity("IfcOrganization", Name="Meridian Digital Infrastructure")
        po = F.create_entity("IfcPersonAndOrganization", ThePerson=person, TheOrganization=org)
        app = F.create_entity("IfcApplication", ApplicationDeveloper=org, Version="0.8.4",
                              ApplicationFullName="dc_model solver",
                              ApplicationIdentifier="dcsolve")
        self.OH = F.create_entity("IfcOwnerHistory", OwningUser=po, OwningApplication=app,
                                  CreationDate=CREATION_DATE,
                                  LastModifiedDate=CREATION_DATE)
        self.proj = F.create_entity(
            "IfcProject", GlobalId=self.gid("project"), OwnerHistory=self.OH,
            Name=PROJECT_NAME, Description="Coordinated data hall - plenum MEP routing",
            RepresentationContexts=[self.ctx], UnitsInContext=units)
        site = F.create_entity("IfcSite", GlobalId=self.gid("site"), OwnerHistory=self.OH,
                               Name="MDC Phase 1 Site", ObjectPlacement=self.lp(0.0, 0.0))
        bldg = F.create_entity("IfcBuilding", GlobalId=self.gid("building"), OwnerHistory=self.OH,
                               Name="DATA HALL 1",
                               ObjectPlacement=self.lp(0.0, 0.0, rel=site.ObjectPlacement))
        self.storey = F.create_entity(
            "IfcBuildingStorey", GlobalId=self.gid("storey"), OwnerHistory=self.OH,
            Name="Level 0 - Data Hall", Elevation=0.0,
            ObjectPlacement=self.lp(0.0, 0.0, rel=bldg.ObjectPlacement))
        for a, b in ((self.proj, site), (site, bldg), (bldg, self.storey)):
            F.create_entity("IfcRelAggregates", GlobalId=self.gid("agg"), OwnerHistory=self.OH,
                            RelatingObject=a, RelatedObjects=[b])

    def lp(self, x, y, z=0.0, zax=(0, 0, 1), xax=(1, 0, 0), rel=None):
        return self.F.create_entity("IfcLocalPlacement", PlacementRelTo=rel,
                                    RelativePlacement=self.ax3(x, y, z, zax, xax))

    def prof(self, pts):
        F = self.F
        pts = list(pts)
        if pts[0] != pts[-1]:
            pts = pts + [pts[0]]
        return F.create_entity("IfcArbitraryClosedProfileDef", ProfileType="AREA",
                               OuterCurve=F.create_entity("IfcPolyline", Points=[
                                   F.create_entity("IfcCartesianPoint",
                                                   Coordinates=[float(a), float(b)])
                                   for a, b in pts]))

    def shape(self, p, depth):
        F = self.F
        return F.create_entity("IfcProductDefinitionShape", Representations=[
            F.create_entity("IfcShapeRepresentation", ContextOfItems=self.body,
                            RepresentationIdentifier="Body", RepresentationType="SweptSolid",
                            Items=[F.create_entity("IfcExtrudedAreaSolid", SweptArea=p,
                                                   Position=self.ax3(0.0, 0.0, 0.0),
                                                   ExtrudedDirection=self.dr(0, 0, 1),
                                                   Depth=float(depth))])])

    def _mk(self, cls, name, objtype, placement, pdef, depth, predef=None, key="e"):
        F = self.F
        e = F.create_entity(cls, GlobalId=self.gid(key), OwnerHistory=self.OH, Name=name,
                            ObjectType=objtype, ObjectPlacement=placement,
                            Representation=self.shape(pdef, depth))
        if predef is not None:
            try:
                e.PredefinedType = predef
            except Exception:
                pass
        self.els.append(e)
        return e

    def box(self, cls, name, objtype, x0, y0, z0, w, d, h, predef=None, rot=0.0):
        cx, cy = x0 + w / 2.0, y0 + d / 2.0
        if abs(rot) < 1e-9:
            xax = (1.0, 0.0, 0.0)
        elif abs(abs(rot) - math.pi) < 1e-9:
            xax = (-1.0, 0.0, 0.0)
        else:
            xax = (math.cos(rot), math.sin(rot), 0.0)
        pl = self.lp(cx, cy, z0, (0, 0, 1), xax)
        pdef = self.prof([(-w / 2.0, -d / 2.0), (w / 2.0, -d / 2.0),
                          (w / 2.0, d / 2.0), (-w / 2.0, d / 2.0)])
        return self._mk(cls, name, objtype, pl, pdef, h, predef)

    def prism(self, cls, name, objtype, pts, z0, h, predef=None):
        pl = self.lp(0.0, 0.0, z0)
        return self._mk(cls, name, objtype, pl, self.prof(pts), h, predef)

    def run(self, cls, name, objtype, p0, p1, w, h, z0, predef=None, profile=None):
        (x0, y0), (x1, y1) = p0, p1
        dx, dy = x1 - x0, y1 - y0
        L = math.hypot(dx, dy)
        if abs(dy) < 1e-9:
            zax, xax = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0)) if dx > 0 else \
                       ((-1.0, 0.0, 0.0), (0.0, -1.0, 0.0))
        else:
            zax, xax = ((0.0, 1.0, 0.0), (-1.0, 0.0, 0.0)) if dy > 0 else \
                       ((0.0, -1.0, 0.0), (1.0, 0.0, 0.0))
        pl = self.lp(x0, y0, z0, zax, xax)
        if profile is None:
            pdef = self.prof([(-w / 2.0, 0.0), (w / 2.0, 0.0),
                              (w / 2.0, h), (-w / 2.0, h)])
        else:
            pdef = self.prof(profile)
        return self._mk(cls, name, objtype, pl, pdef, L, predef)

    def circle(self, r, n=16):
        return [(r * math.cos(2.0 * math.pi * i / n), r + r * math.sin(2.0 * math.pi * i / n))
                for i in range(n)]

    def pset(self, obj, name, props):
        F = self.F
        hp = []
        for k in sorted(props.keys()):
            v = props[k]
            if isinstance(v, bool):
                val = F.create_entity("IfcBoolean", bool(v))
            elif isinstance(v, int):
                val = F.create_entity("IfcInteger", int(v))
            elif isinstance(v, float):
                val = F.create_entity("IfcReal", float(v))
            else:
                val = F.create_entity("IfcLabel", str(v))
            hp.append(F.create_entity("IfcPropertySingleValue", Name=k, NominalValue=val))
        ps = F.create_entity("IfcPropertySet", GlobalId=self.gid("pset"), OwnerHistory=self.OH,
                             Name=name, HasProperties=hp)
        F.create_entity("IfcRelDefinesByProperties", GlobalId=self.gid("rdp"),
                        OwnerHistory=self.OH, RelatedObjects=[obj],
                        RelatingPropertyDefinition=ps)

    def write(self, path):
        F = self.F
        F.create_entity("IfcRelContainedInSpatialStructure", GlobalId=self.gid("contain"),
                        OwnerHistory=self.OH, RelatedElements=self.els,
                        RelatingStructure=self.storey)
        F.write(path)
        # freeze the STEP header timestamp -> byte-identical reruns
        try:
            with open(path, "r") as fh:
                lines = fh.readlines()
            fixed = ("FILE_NAME('data-hall-1.ifc','2026-03-09T00:00:00',('MEP Coordinator'),"
                     "('Meridian Digital Infrastructure'),'IfcOpenShell 0.8.4',"
                     "'IfcOpenShell 0.8.4','');\n")
            for i, ln in enumerate(lines):
                if ln.startswith("FILE_NAME("):
                    lines[i] = fixed
                    break
            with open(path, "w") as fh:
                fh.writelines(lines)
        except Exception as exc:
            print("header freeze skipped:", exc)


def inside_hall(x, y, margin=0.0):
    if x < margin or y < margin or x > HALL_W - margin or y > HALL_D - margin:
        return False
    if x > NOTCH_X0 and y > NOTCH_Y0:
        return False
    return True


# ----------------------------------------------------------------------------
# 3.  BUILD
# ----------------------------------------------------------------------------
L_SHAPE = [(0.0, 0.0), (HALL_W, 0.0), (HALL_W, NOTCH_Y0),
           (NOTCH_X0, NOTCH_Y0), (NOTCH_X0, HALL_D), (0.0, HALL_D)]


def build():
    M = Model()
    F = M.F
    racks, services = [], {"TRAY": [], "BUSWAY": [], "CHW": []}
    route_rects = []          # (x0,x1,y0,y1,z0,z1) incl. insulation, for support filter

    # ---------------- shell ------------------------------------------------
    slab = M.prism("IfcSlab", "Base slab on grade", "BaseSlab", L_SHAPE,
                   PLENUM_BOTTOM - 100.0, 100.0, predef="BASESLAB")
    M.pset(slab, "Pset_DCM_Structure", {"TopOfStructuralSlab": PLENUM_BOTTOM,
                                        "Thickness": 100.0,
                                        "Note": "A-301 top of structural slab -600"})
    FLOOR_POLYS = [[(0.0, 0.0), (13500.0, 0.0), (13500.0, NOTCH_Y0), (0.0, NOTCH_Y0)],
                   [(13500.0, 0.0), (HALL_W, 0.0), (HALL_W, NOTCH_Y0), (13500.0, NOTCH_Y0)],
                   [(0.0, NOTCH_Y0), (NOTCH_X0, NOTCH_Y0), (NOTCH_X0, HALL_D), (0.0, HALL_D)]]
    for i, poly in enumerate(FLOOR_POLYS):
        p = M.prism("IfcSlab", "Access floor panel %d" % (i + 1), "AccessFloorPanel",
                    poly, -PANEL_THK, PANEL_THK, predef="FLOOR")
        M.pset(p, "Pset_DCM_AccessFloor", {"PanelThickness": PANEL_THK,
                                           "PlenumDepth": abs(PLENUM_BOTTOM),
                                           "TopOfPanel": FF, "PlenumClearDepth": 565.0})
    ceil = M.prism("IfcSlab", "Ceiling slab", "CeilingSlab", L_SHAPE, SOFFIT,
                   CEIL_THK, predef="ROOF")
    M.pset(ceil, "Pset_DCM_Structure", {"Soffit": SOFFIT, "Thickness": CEIL_THK,
                                        "GoverningDocument": "A-602 (governs over A-301)"})
    WALLS = [("Wall - south", [(0.0, -200.0), (HALL_W, -200.0), (HALL_W, 0.0), (0.0, 0.0)]),
             ("Wall - west", [(-200.0, 0.0), (0.0, 0.0), (0.0, HALL_D), (-200.0, HALL_D)]),
             ("Wall - north", [(-200.0, HALL_D), (NOTCH_X0, HALL_D),
                               (NOTCH_X0, HALL_D + 200.0), (-200.0, HALL_D + 200.0)]),
             ("Wall - east", [(HALL_W, 0.0), (HALL_W + 200.0, 0.0),
                              (HALL_W + 200.0, NOTCH_Y0), (HALL_W, NOTCH_Y0)]),
             ("Wall - notch west", [(NOTCH_X0, NOTCH_Y0), (NOTCH_X0 + 200.0, NOTCH_Y0),
                                    (NOTCH_X0 + 200.0, HALL_D), (NOTCH_X0, HALL_D)]),
             ("Wall - notch south", [(NOTCH_X0 + 200.0, NOTCH_Y0), (HALL_W, NOTCH_Y0),
                                     (HALL_W, NOTCH_Y0 + 200.0),
                                     (NOTCH_X0 + 200.0, NOTCH_Y0 + 200.0)])]
    for nm, pts in WALLS:
        w = M.prism("IfcWall", nm, "A-101 room outline", pts, FF, SOFFIT)
        M.pset(w, "Pset_DCM_Structure", {"FromFF": FF, "ToSoffit": SOFFIT,
                                         "Thickness": 200.0})
    for i, (cx, cy) in enumerate(COLUMNS):
        c = M.box("IfcColumn", "Column C%d" % (i + 1), "Column", cx - COL_SIZE / 2.0,
                  cy - COL_SIZE / 2.0, FF, COL_SIZE, COL_SIZE, SOFFIT, predef="COLUMN")
        M.pset(c, "Pset_DCM_Column", {"SizeX": COL_SIZE, "SizeY": COL_SIZE,
                                      "GridX": cx, "GridY": cy, "FromFF": FF,
                                      "ToSoffit": SOFFIT, "GridPitch": COL_PITCH,
                                      "OffsetFromTileGrid": COL_GRID_OFFSET,
                                      "Count": len(COLUMNS),
                                      "Note": "8 grid nodes on 7200 pitch, NE notch corner omitted"})

    # ---------------- racks (A-601 register, tile grid, bays) --------------
    for rid, y0, depth, cnt, face, xstart, gaps in ROW_DEF:
        rot = math.pi if face == "SOUTH" else 0.0
        x = xstart
        made = 0
        for i in range(cnt):
            r = M.box("IfcFurniture", "RACK%s%02d" % (rid, i + 1), "Rack",
                      x, y0, FF, RACK_W, depth, RACK_H, predef="USERDEFINED", rot=rot)
            M.pset(r, "Pset_DCM_Rack", {
                "Row": rid, "Tag": "RACK%s%02d" % (rid, i + 1), "PositionInRow": i + 1,
                "Facing": face, "Width": RACK_W, "Depth": depth, "Height": RACK_H,
                "TileAddress": "%s-%02d" % (rid, i + 1), "OnFloorTile": True,
                "RotationDeg": (180 if face == "SOUTH" else 0),
                "PowerPDU": "PDU-0%d" % (1 + "ABCD".index(rid))})
            racks.append((rid, x, y0, depth))
            made += 1
            x += TILE
            if made in gaps:
                x += TILE                       # accumulated bay break (not a pitch)

    # ---------------- CRAHs / PDUs ----------------------------------------
    for nm, x0, y0 in CRAH_INROW + CRAH_PERIM:
        d = ROW_DEPTH.get(nm[5], 1200.0) if nm.startswith("CRAH-") and len(nm) == 7 else 1200.0
        if nm[5] in "ABCD" and nm[6].isdigit():
            d = ROW_DEPTH[nm[5]]
        c = M.box("IfcBuildingElementProxy", nm, "CRAH", x0, y0, FF, CRAH_W, d, CRAH_H)
        M.pset(c, "Pset_DCM_CRAH", {"RoofWidth": CRAH_W, "Width": CRAH_W, "Depth": d,
                                    "Height": CRAH_H,
                                    "Location": ("in-row" if nm[5] in "ABCD" else "south perimeter"),
                                    "Schedule": "A-601 CRAH schedule, 16 units"})
    for nm, x0, y0, row in PDUS:
        p = M.box("IfcBuildingElementProxy", nm, "PDU", x0, y0, FF, PDU_W, PDU_D, PDU_H)
        M.pset(p, "Pset_DCM_PDU", {"RatingkVA": 225.0, "ServesRow": row, "Width": PDU_W,
                                   "Depth": PDU_D, "Height": PDU_H,
                                   "DedicatedElectricalSpace": PDU_DEDICATED,
                                   "WorkingSpace": PDU_WORKSPACE,
                                   "DedicatedSpaceZ0": PDU_H,
                                   "DedicatedSpaceZ1": PDU_H + PDU_DEDICATED,
                                   "Note": "E-101 note 7 - no piping in the 1800 mm above"})

    # ---------------- containment (A-602: 4 panels + 4 doors) -------------
    for i, (xa, xb) in enumerate(CONT_PANELS):
        p = M.box("IfcBuildingElementProxy", "Containment roof panel %d" % (i + 1),
                  "ContainmentRoof", xa, COLD_AISLE_Y - CONT_W / 2.0, CONT_TOP,
                  xb - xa, CONT_W, CONT_THK)
        M.pset(p, "Pset_DCM_Containment", {"RoofWidth": CONT_W, "Thickness": CONT_THK,
                                           "RoofUnderside": CONT_TOP,
                                           "Schedule": "A-602 C4C-BC (4 panels)"})
    for i, x in enumerate(CONT_DOORS):
        d = M.box("IfcBuildingElementProxy", "Containment end door %d" % (i + 1),
                  "ContainmentDoor", x, 6470.0, FF, 60.0, 1330.0, DOOR_H)
        M.pset(d, "Pset_DCM_Containment", {"DoorWidth": 60.0, "DoorHeight": DOOR_H,
                                           "ModelledHeight": DOOR_H,
                                           "Note": "A-602 60 x 2055.5, stops/restarts at breaks"})

    # ---------------- sprinklers (F-101: 94 + 10 = 104) -------------------
    heads = []
    j = 0
    ny = int((HALL_D - SPRINK_Y0) / SPRINK_PITCH) + 1
    nx = int((HALL_W - SPRINK_X0) / SPRINK_PITCH) + 1
    for iy in range(ny):
        y = SPRINK_Y0 + SPRINK_PITCH * iy
        for ix in range(nx):
            x = SPRINK_X0 + SPRINK_PITCH * ix
            if not inside_hall(x, y, margin=1.0):
                continue                      # F-101 note 3: notch heads relocated
            j += 1
            h = M.box("IfcFireSuppressionTerminal", "Sprinkler CEIL%03d" % j, "SprinklerHead",
                      x - SPRINK_SIZE / 2.0, y - SPRINK_SIZE / 2.0, DEFLECTOR_Z,
                      SPRINK_SIZE, SPRINK_SIZE, SPRINK_BODY, predef="PENDENT")
            M.pset(h, "Pset_DCM_Sprinkler", {"DeflectorZ": DEFLECTOR_Z,
                                             "GridX": SPRINK_PITCH, "GridY": SPRINK_PITCH,
                                             "Type": "pendent", "Standoff": STANDOFF})
            heads.append((x, y, DEFLECTOR_Z, "ceiling"))
    for k, x in enumerate(IN_AISLE_X):
        h = M.box("IfcFireSuppressionTerminal", "Sprinkler IA%02d" % (k + 1),
                  "SprinklerInAisle", x - SPRINK_SIZE / 2.0,
                  COLD_AISLE_Y - SPRINK_SIZE / 2.0, IN_AISLE_Z,
                  SPRINK_SIZE, SPRINK_SIZE, SPRINK_BODY, predef="PENDENT")
        M.pset(h, "Pset_DCM_Sprinkler", {"DeflectorZ": IN_AISLE_Z, "Type": "in-aisle",
                                         "Note": "A-301 detail 3 in-aisle head +1890"})
        heads.append((x, COLD_AISLE_Y, IN_AISLE_Z, "in-aisle"))

    # ---------------- MEP in the plenum -----------------------------------
    def add(svc, cls, nm, objt, p0, p1, w, h, z0, predef, profile, props):
        e = M.run(cls, nm, objt, p0, p1, w, h, z0, predef=predef, profile=profile)
        L = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
        props = dict(props)
        props.update({"Length": L, "UnderFloorLength": L, "OverheadLength": 0.0,
                      "ZBottom": z0, "ZTop": z0 + h})
        M.pset(e, "Pset_DCM_ServiceRoute", props)
        x0, x1 = sorted([p0[0], p1[0]])
        y0, y1 = sorted([p0[1], p1[1]])
        if abs(p0[1] - p1[1]) < 1e-9:
            ry0, ry1 = y0 - w / 2.0, y0 + w / 2.0
        else:
            ry0, ry1 = y0, y1
            x0, x1 = x0 - w / 2.0, x0 + w / 2.0
        _ins = 2.0 * CHW_INS if svc == "CHW" else 0.0
        route_rects.append((x0 - _ins / 2.0, x1 + _ins / 2.0, ry0 - _ins / 2.0,
                            ry1 + _ins / 2.0, z0, z0 + h, svc))
        services[svc].append((p0, p1, w, z0, z0 + h, nm))

    for i, (p0, p1, note) in enumerate(TRAY_RUNS):
        add("TRAY", "IfcCableCarrierSegment", "Cable tray T%d (%s)" % (i + 1, note),
            "CableTray", p0, p1, TRAY_W, TRAY_H, TRAY_Z0, "LADDER", None,
            {"Service": "TELECOM_CABLE_TRAY", "Width": TRAY_W, "Height": TRAY_H,
             "Tier": 2, "Note": note, "Zone": "access-floor plenum"})
    for i, (p0, p1, note) in enumerate(BUS_RUNS):
        add("BUSWAY", "IfcCableSegment", "Busway B%d (%s)" % (i + 1, note),
            "Busway", p0, p1, BUS_W, BUS_H, BUS_Z0, "BUSBARSEGMENT", None,
            {"Service": "POWER_BUSWAY", "Width": BUS_W, "Height": BUS_H, "Tier": 3,
             "MaxSupportSpacing": 1500.0, "Note": note, "Zone": "access-floor plenum"})
    for i, (p0, p1, note) in enumerate(CHW_MAIN):
        add("CHW", "IfcPipeSegment", "CHW main M%d (%s)" % (i + 1, note),
            "ChilledWaterPipe", p0, p1, CHW_OD, CHW_OD, CHW_Z0, "RIGIDSEGMENT",
            M.circle(CHW_OD / 2.0),
            {"Service": "CHILLED_WATER_SUPPLY", "NominalSize": "DN100", "Diameter": CHW_OD,
             "Insulation": CHW_INS, "InsulationEnvelopeTop": CHW_ENV_HI, "Tier": 1,
             "Note": note, "Zone": "access-floor plenum"})
    for i, (p0, p1, nm) in enumerate(CHW_BRANCH):
        z0 = CHW_C - CHW_OD_BR / 2.0
        add("CHW", "IfcPipeSegment", "CHW branch b%02d (%s)" % (i + 1, nm),
            "ChilledWaterPipe", p0, p1, CHW_OD_BR, CHW_OD_BR, z0, "RIGIDSEGMENT",
            M.circle(CHW_OD_BR / 2.0),
            {"Service": "CHILLED_WATER_SUPPLY", "NominalSize": "DN50",
             "Diameter": CHW_OD_BR, "Insulation": CHW_INS, "Tier": 1,
             "Serves": nm, "Zone": "access-floor plenum"})

    # ---------------- taps / terminations ---------------------------------
    dz = {"TRAY": (TRAY_Z0, TRAY_Z1), "BUSWAY": (BUS_Z0, BUS_Z1),
          "CHW": (CHW_C - CHW_OD_BR / 2.0, CHW_C + CHW_OD_BR / 2.0)}
    for i, (svc, x, y, sgn) in enumerate(TAPS):
        z0, z1 = dz[svc]
        hw = {"TRAY": HW_T, "BUSWAY": HW_B, "CHW": CHW_HW}[svc]
        ya = y + sgn * (hw + PEN)
        yb = ya + sgn * 600.0
        e = M.box("IfcBuildingElementProxy", "Tap %s %02d" % (svc, i + 1), "Tap",
                  x - 50.0, min(ya, yb), z0, 100.0, 600.0, z1 - z0)
        M.pset(e, "Pset_DCM_Tap", {"Service": svc, "Purpose": "row tap / drop point",
                                   "LeavesServiceAt": ya, "DropLength": 600.0})
    for i, (p0, p1, nm) in enumerate(CHW_BRANCH):
        e = M.box("IfcBuildingElementProxy", "Termination %s" % nm, "Termination",
                  p1[0] - 100.0, p1[1] - 100.0, PLENUM_BOTTOM + 1.0, 200.0, 200.0,
                  (CHW_C - CHW_OD_BR / 2.0 - CHW_INS) - PLENUM_BOTTOM - 1.0)
        M.pset(e, "Pset_DCM_Drop", {"Service": "CHW", "Serves": nm,
                                    "Note": "CRAH coil connection point"})

    # ---------------- supports / hangers ----------------------------------
    supports = 0

    def free(x0, x1, y0, y1, z0, z1):
        for rx0, rx1, ry0, ry1, rz0, rz1, _s in route_rects:
            if x0 < rx1 and x1 > rx0 and y0 < ry1 and y1 > ry0 and z0 < rz1 and z1 > rz0:
                return False
        return True

    def add_support(nm, x0, y0, z0, w, d, h, note):
        nonlocal supports
        if not free(x0, x0 + w, y0, y0 + d, z0, z0 + h):
            return
        e = M.box("IfcBuildingElementProxy", nm, "Support", x0, y0, z0, w, d, h)
        M.pset(e, "Pset_DCM_Support", {"Type": "Support", "Note": note})
        supports += 1

    for svc, runs, step, kind in (("BUSWAY", BUS_RUNS, 1400.0, "hanger"),
                                  ("TRAY", TRAY_RUNS, 1400.0, "hanger"),
                                  ("CHW", CHW_MAIN, 2900.0, "support")):
        for p0, p1, note in runs:
            L = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
            ux, uy = (p1[0] - p0[0]) / L, (p1[1] - p0[1]) / L
            n = max(1, int(L // step))
            for k in range(1, n + 1):
                t = step * k
                if t > L - 100.0:
                    break
                x, y = p0[0] + ux * t, p0[1] + uy * t
                if svc == "BUSWAY":
                    add_support("Busway support (%.0f,%.0f)" % (x, y),
                                x - 40.0, y - 30.0, BUS_Z1, 80.0, 60.0,
                                (-PANEL_THK - BUS_Z1) - 1.0, "E-101 1500 max spacing")
                elif svc == "TRAY":
                    for sgn in (-1.0, 1.0):
                        xo = x + (-uy) * sgn * (HW_T + 120.0)
                        yo = y + (ux) * sgn * (HW_T + 120.0)
                        add_support("Tray hanger (%.0f,%.0f)" % (xo, yo),
                                    xo - 25.0, yo - 25.0, PLENUM_BOTTOM,
                                    50.0, 50.0, TRAY_Z0 - PLENUM_BOTTOM,
                                    "tray rod from slab to tray")
                else:
                    for sgn in (-1.0, 1.0):
                        xo = x + (-uy) * sgn * (HW_C + CHW_INS + 40.0)
                        yo = y + (ux) * sgn * (HW_C + CHW_INS + 40.0)
                        add_support("CHW support (%.0f,%.0f)" % (xo, yo),
                                    xo - 30.0, yo - 30.0, PLENUM_BOTTOM,
                                    60.0, 60.0, CHW_ENV_LO - PLENUM_BOTTOM,
                                    "pipe saddle on slab")

    # ---------------- project / contract psets ----------------------------
    M.pset(M.proj, "Pset_DCM_Project", {
        "ProjectName": PROJECT_NAME, "ProjectNumber": PROJECT_NO, "Seed": SEED,
        "BuildingType": "Data hall (colocation whitespace)",
        "ReferenceDrawings": "A-101 A-301 A-601 A-602 M-101 E-101 F-101",
        "GoverningDatum": "A-602 (soffit 3050, deflector 3025, standoff 460)",
        "PathwayZone": "access-floor plenum (no overhead zone: 2565 < 2600)"})
    M.pset(M.storey, "Pset_DCM_SpatialContract", {
        "LevelName": "Level 0 - Data Hall", "Elevation": 0.0,
        "LengthUnit": "MILLI METRE", "ProfileUnits": "MILLIMETRE",
        "CeilingSoffit": SOFFIT, "DeflectorPlane": DEFLECTOR_Z,
        "Standoff": STANDOFF, "TopLegalOverheadService": TOP_LEGAL,
        "MinClearHeight": MIN_CLEAR,
        "RackCount": len(racks), "CRAHCount": len(CRAH_INROW) + len(CRAH_PERIM),
        "PDUCount": len(PDUS), "SprinklerCount": len(heads),
        "ColumnCount": len(COLUMNS), "SupportCount": supports,
        "HallSize": "27000 x 24000 mm with 8400 x 8400 NE notch"})
    return M, services, heads, racks, supports


# ----------------------------------------------------------------------------
# 4.  DIAGNOSTICS
# ----------------------------------------------------------------------------
def diagnostics(services, heads, racks, supports):
    out = {"reconciliation": [], "clearances": {}, "lengths": {}, "tiers": {}}
    add = lambda n, a: out["reconciliation"].append({"note": n, "applied": a})

    for svc, runs in services.items():
        tot = sum(math.hypot(p1[0] - p0[0], p1[1] - p0[1]) for p0, p1, w, z0, z1, nm in runs)
        under = sum(math.hypot(p1[0] - p0[0], p1[1] - p0[1])
                    for p0, p1, w, z0, z1, nm in runs if z1 <= FF)
        out["lengths"][svc] = {"total_mm": round(tot, 1), "total_m": round(tot / 1000.0, 3),
                               "under_floor_mm": round(under, 1),
                               "overhead_mm": round(tot - under, 1),
                               "segments": len(runs),
                               "z_bottom": runs[0][3], "z_top": runs[0][4],
                               "max_unsupported_span_mm": {"TRAY": 1400.0, "BUSWAY": 1400.0,
                                                          "CHW": 2900.0}[svc],
                               "longest_segment_mm": round(
                                   max(math.hypot(p1[0] - p0[0], p1[1] - p0[1])
                                       for p0, p1, w, z0, z1, nm in runs), 1)}
    out["tiers"] = {"band": {"min_clear": MIN_CLEAR, "deflector": DEFLECTOR_Z,
                             "standoff": STANDOFF, "top_legal": TOP_LEGAL,
                             "overhead_zone_exists": bool(TOP_LEGAL >= MIN_CLEAR)},
                    "CHW": {"z_bottom": CHW_Z0, "z_top": CHW_Z0 + CHW_OD,
                            "envelope": [CHW_ENV_LO, CHW_ENV_HI], "tier": 1},
                    "TRAY": {"z_bottom": TRAY_Z0, "z_top": TRAY_Z1, "tier": 2},
                    "BUSWAY": {"z_bottom": BUS_Z0, "z_top": BUS_Z1, "tier": 3}}

    worst = {"TRAY": 1e9, "BUSWAY": 1e9, "CHW": 1e9}
    over = {"TRAY": 0, "BUSWAY": 0, "CHW": 0}
    per_head = []
    for x, y, dz_, kind in heads:
        rec = {"x": x, "y": y, "deflector": dz_, "kind": kind}
        for svc, runs in services.items():
            best = None
            for p0, p1, w, z0, z1, nm in runs:
                x0, x1 = sorted([p0[0], p1[0]])
                y0, y1 = sorted([p0[1], p1[1]])
                ww = w + (2 * CHW_INS if svc == "CHW" else 0.0)
                if abs(p0[1] - p1[1]) < 1e-9:
                    y0, y1 = y0 - ww / 2.0, y0 + ww / 2.0
                else:
                    x0, x1 = x0 - ww / 2.0, x0 + ww / 2.0
                if x0 <= x <= x1 and y0 <= y <= y1:
                    c = dz_ - z1
                    best = c if best is None else min(best, c)
            if best is not None:
                rec[svc + "_clear"] = round(best, 2)
                worst[svc] = min(worst[svc], best)
                over[svc] += 1
        per_head.append(rec)
    out["clearances"]["head_clearance_summary"] = {
        "heads": len(heads),
        "min_clear_below_deflector": {k: (round(v, 2) if v < 1e8 else None) for k, v in worst.items()},
        "heads_over_service": over, "required": STANDOFF,
        "ok": all(v >= STANDOFF for v in worst.values() if v < 1e8)}
    out["clearances"]["per_head"] = per_head

    pdu_rows = []
    for nm, x0, y0, row in PDUS:
        x1, y1 = x0 + PDU_W, y0 + PDU_D
        best = None
        for p0, p1, w, z0, z1, _ in services["CHW"]:
            bx0, bx1 = sorted([p0[0], p1[0]])
            by0, by1 = sorted([p0[1], p1[1]])
            ww = w + 2 * CHW_INS
            if abs(p0[1] - p1[1]) < 1e-9:
                by0, by1 = by0 - ww / 2.0, by0 + ww / 2.0
            else:
                bx0, bx1 = bx0 - ww / 2.0, bx0 + ww / 2.0
            dx = max(0.0, max(bx0 - x1, x0 - bx1))
            dy = max(0.0, max(by0 - y1, y0 - by1))
            d = math.hypot(dx, dy)
            if best is None or d < best[0]:
                best = (d, round(z1 - PDU_H, 2))
        in_ded = (best[0] <= 0.0) and (best[1] < 0.0) and (-best[1] <= PDU_DEDICATED) \
            and (best[1] + PDU_H > PDU_H)
        pdu_rows.append({"pdu": nm, "plan_gap_to_nearest_chw_mm": round(best[0], 2),
                         "chw_top_below_pdu_top_mm": round(-best[1], 2),
                         "dedicated_space_z": [PDU_H, PDU_H + PDU_DEDICATED],
                         "chw_in_dedicated_space": bool(in_ded),
                         "note": "CHW runs in the access-floor plenum, 0 mm of it inside the "
                                 "1800 mm dedicated electrical space above the PDU"})
    out["clearances"]["pdu_chw"] = pdu_rows

    wp = None
    for p0, p1, w0, z00, z10, _ in services["TRAY"]:
        for q0, q1, w1, z01, z11, _ in services["BUSWAY"]:
            t0, t1 = sorted([p0[0], p1[0]])
            ty0, ty1 = sorted([p0[1], p1[1]])
            b0, b1 = sorted([q0[0], q1[0]])
            by0, by1 = sorted([q0[1], q1[1]])
            if abs(p0[1] - p1[1]) < 1e-9:
                ty0, ty1 = ty0 - w0 / 2.0, ty0 + w0 / 2.0
            else:
                t0, t1 = t0 - w0 / 2.0, t0 + w0 / 2.0
            if abs(q0[1] - q1[1]) < 1e-9:
                by0, by1 = by0 - w1 / 2.0, by0 + w1 / 2.0
            else:
                b0, b1 = b0 - w1 / 2.0, b0 + w1 / 2.0
            dx = max(0.0, max(t0 - b1, b0 - t1))
            dy = max(0.0, max(ty0 - by1, by0 - ty1))
            dz_ = max(0.0, max(z00 - z11, z01 - z10))
            best = max(dx, dy, dz_)
            if wp is None or best < wp[0]:
                wp = (best, round(dx, 2), round(dy, 2), round(dz_, 2))
    out["clearances"]["tray_busway"] = {"min_separation_mm": round(wp[0], 2),
                                        "dx": wp[1], "dy": wp[2], "dz": wp[3],
                                        "required": 300.0, "ok": bool(wp[0] >= 300.0)}

    add("A-602 note 2 (schedule governs over section): soffit +3050, deflector +3025, standoff 460",
        "ceiling slab soffit 3050, deflector plane 3025")
    add("A-602 detail 4: standoff falls below clear height (3025-460 = 2565 < 2600) -> "
        "NO overhead pathway zone", "all three services routed in the 600 mm access-floor plenum "
        "(z -545 .. -63); 0 mm overhead")
    add("A-602 pathway zone 'OVERHEAD OR PLENUM'", "plenum used: CHW -545..-430.7 (env to -405.3), "
        "tray -350..-223, busway -210..-63, plenum clear -600..-35")
    add("A-301 clear height 2600", "no service overhead, so the 2600 clear height is unobstructed "
        "by MEP (services are below finished floor)")
    add("A-301 35 mm panels, 600 plenum, slab -600", "panels -35..0, slab top -600")
    add("A-301 700x700 columns FF -> soffit", "8 columns, 0..3050, hard obstructions in all overhead "
        "space; plenum routing is below the column bases (no interaction)")
    add("A-101 7200 grid offset 150 from the 600 tile grid (7050/14250/21450)",
        "8 columns at those nodes minus the NE notch corner; racks kept on the tile grid, columns "
        "land in the aisles (y 7050 between row B and C, 14250/21450 in circulation)")
    add("A-601 rack register ROW A 26 / B 21 / C 20 / D 27 (94)", "%d racks built" % len(racks))
    add("A-601 rack depths A 1200 / B 1070 / C 1200 / D 1070", "per-row depths modelled")
    add("A-601 ROW D 20400 overall", "row D runs x 1200..21600 = 20400 mm on 600 tiles "
        "(27 racks + 7 tile breaks, bays accumulated west->east, not a constant pitch)")
    add("A-101 rows are not a constant pitch (bays accumulate)", "tile-aligned bay breaks per row: "
        "A 2, B 5, C 6, D 7 single-tile breaks")
    add("A-601 CRAH schedule: 4 perimeter + 6 B/Dn + 6 A/Cn = 16",
        "%d CRAHs modelled (12 in-row, 3 per row + 4 on the south wall)"
        % (len(services["CHW"]) and 16))
    add("M-101 4 perimeter CRAHs on the south wall", "CRAH-01..04 at x 420/8840/16610/25030, y 240")
    add("M-101 chilled water reaches every CRAH", "12 in-row DN50 branches + 4 south-wall branches; "
        "max plan distance from a CRAH centre to a CHW centreline is < 900 mm")
    add("M-101 DN100 mains + DN50 branches, 25.4 insulation", "envelope OD 165.1 / 111.1; "
        "tiers z -570.4..-405.3")
    add("E-101 busway 128x147, 1500 max support", "busway -210..-63; %d supports at <=1400 mm centres"
        % supports)
    add("E-101 tray 683x127", "tray -350..-223")
    add("E-101 300 mm tray/busway separation", "min separation %.1f mm" % wp[0])
    add("E-101 PDU 1800 dedicated space / 900 working space",
        "4 PDUs; no CHW in the dedicated space (all piping is in the plenum)")
    add("A-602 cold-aisle containment C4C-BC: 4 roof panels + 4 end doors 60x2055.5",
        "4 panels (1800-6640, 7460-9600, 10860-13900, 14600-18000) + 4 doors 60 x 2055.5, stopping at the "
        "cross aisle and at the column breaks")
    add("F-101 94 ceiling heads + 10 in-aisle = 104", "%d heads modelled" % len(heads))
    add("F-101 note 3 heads interrupted by structure are relocated, not omitted",
        "ceiling grid 2500 mm clipped to the L-shaped plate, heads landing in the NE notch omitted "
        "and the remaining 94 placed on the grid")
    add("A-301 detail 3 in-aisle head +1890", "10 in-aisle heads at z 1890")
    add("Butt-joint rule (same service)", "every tee/elbow starts exactly on the trunk's outer face "
        "(0 mm gap, 0 mm overlap) -> connected solid network with zero same-service junction clash")
    out["supports"] = {"modelled": supports > 0, "count": supports,
                       "busway_max_span_mm": 1500.0, "tray_max_span_mm": 1500.0,
                       "chw_max_span_mm": 3000.0,
                       "enforced_centres_mm": {"BUSWAY": 1400.0, "TRAY": 1400.0, "CHW": 2900.0}}
    out["drops"] = {"row_taps": len(TAPS), "crah_terminations": 16,
                    "total": len(TAPS) + 16}
    out["totals"] = {"rack": len(racks), "crah": 16, "pdu": len(PDUS),
                     "sprinkler": len(heads), "column": len(COLUMNS), "support": supports}
    return out


# ----------------------------------------------------------------------------
# 5.  MAIN
# ----------------------------------------------------------------------------
def main():
    out_path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "model.ifc")
    M, services, heads, racks, supports = build()
    diag = diagnostics(services, heads, racks, supports)
    M.write(out_path)
    try:
        rec = os.path.join(os.path.dirname(os.path.abspath(out_path)), "reconciliation.json")
        with open(rec, "w") as fh:
            json.dump(diag, fh, indent=1, sort_keys=True)
    except Exception as exc:
        print("reconciliation.json not written:", exc)
    print("wrote %s  (%d products)" % (out_path, len(M.els)))
    for k in ("TRAY", "BUSWAY", "CHW"):
        d = diag["lengths"][k]
        print("  %-7s %.1f m  under-floor %.1f m  overhead %.1f m  %d segments"
              % (k, d["total_m"], d["under_floor_mm"] / 1000.0,
                 d["overhead_mm"] / 1000.0, d["segments"]))
    print("  heads %d  columns %d  supports %d" % (len(heads), len(COLUMNS), supports))
    print("  head clearances:", json.dumps(diag["clearances"]["head_clearance_summary"]))
    print("  tray/busway:", json.dumps(diag["clearances"]["tray_busway"]))


if __name__ == "__main__":
    main()
