"""Generate the concept assembly and drilling templates. Millimetres, Z up.

Run: python mechanics/build.py --out build/mechanics
Requires cadquery 2.8 and ezdxf 1.4. Purchased parts are envelopes, not replicas.
"""
from __future__ import annotations

import argparse
import csv
import itertools
from dataclasses import dataclass
import json
from pathlib import Path
from types import SimpleNamespace

import cadquery as cq
import ezdxf
from ezdxf import units


HERE = Path(__file__).resolve().parent
SILVER, STEEL, CHARCOAL = "#c1ccd2", "#8997a6", "#303943"
ORANGE, COPPER, GREEN, WHITE = "#f57839", "#b88749", "#247561", "#f0f3f4"


def color(hex_code, alpha=1):
    return cq.Color(*(int(hex_code[i:i+2], 16)/255 for i in (1, 3, 5)), alpha)


def box(center, size):
    return cq.Workplane("XY").box(*size).val().translate(center)


def cylinder(center, r, h, axis=(0, 0, 1)):
    start = tuple(v-u*h/2 for v, u in zip(center, axis))
    return cq.Solid.makeCylinder(r, h, start, axis)


def profile(center, length, axis):
    # Nominal 4040 outer size. Recesses and centre bore are illustrative.
    p = cq.Workplane("XY").box(40, 40, length)
    p = p.cut(cq.Workplane("XY").cylinder(length+2, 4))
    for sign in (-1, 1):
        for x, y, w, d in ((0,17*sign,8,8),(17*sign,0,8,8)):
            p = p.cut(cq.Workplane("XY").box(w, d, length+2).translate((x,y,0)))
    s = p.val()
    if axis != "z":
        s = s.rotate((0,0,0), (0,1,0) if axis == "x" else (1,0,0), 90)
    return s.translate(center)


@dataclass
class Blank:
    name: str
    w: float
    h: float
    t: float
    holes: list  # centre-relative x, y, diameter, operation
    qty: int = 1
    note: str = ""
    slots: tuple = ()  # x, y, short width, overall length
    side: tuple = ()   # y coordinates of right-edge M4 pilot holes

    rear: tuple = ()  # x coordinates of M4 pilots drilled from +Y

    def check(self):
        features = [(x,y,d,d) for x,y,d,_ in self.holes]+list(self.slots)
        for x in self.rear:
            assert self.w/2-abs(x)>3 and self.t>6, self.name
            for qx,qy,qw,qh in features:
                assert abs(x-qx)>qw/2+2.65 or self.h/2-qy>qh/2+13, self.name
        for i,(x,y,w,h) in enumerate(features):
            assert self.w/2-abs(x) >= w/2+1 and self.h/2-abs(y) >= h/2+1, (self.name,x,y)
            for qx,qy,qw,qh in features[:i]:
                assert abs(x-qx)>(w+qw)/2+1 or abs(y-qy)>(h+qh)/2+1, (self.name,x,y,qx,qy)

    def solid(self):
        self.check()
        wp = cq.Workplane("XY").box(self.w,self.h,self.t)
        for x,y,d,op in self.holes:
            z,h = 0,self.t+2
            if op=="M4_BLIND_6_BACK":
                h=7
                z=-self.t/2+2.5
            wp = wp.cut(cylinder((x,y,z),d/2,h))
        for x,y,w,h in self.slots:
            wp=wp.cut(cq.Workplane("XY").center(x,y).slot2D(h,w,90).extrude(self.t,both=True))
        for y in self.side:
            wp=wp.cut(cylinder((self.w/2-5.5,y,0),1.65,13,(1,0,0)))
        for x in self.rear:
            wp=wp.cut(cylinder((x,self.h/2-5.5,0),1.65,13,(0,1,0)))
        return wp.val()

    def draw(self, out):
        # Positive coordinates from lower-left, 1:1, separate machinist layers.
        doc=ezdxf.new("R2010")
        doc.units=units.MM
        m=doc.modelspace()
        for layer,col in [("OUTLINE",7),("DRILL",3),("TAP_PILOT",1),("SLOT",5),("REFERENCE",8)]:
            doc.layers.add(layer,color=col)
        m.add_lwpolyline([(0,0),(self.w,0),(self.w,self.h),(0,self.h)],close=True,
                         dxfattribs=dict(layer="OUTLINE"))
        for x,y,d,op in self.holes:
            layer="TAP_PILOT" if op.startswith("M") else "DRILL"
            m.add_circle((x+self.w/2,y+self.h/2),d/2,dxfattribs=dict(layer=layer))
        for x,y,w,h in self.slots:
            x,y=x+self.w/2,y+self.h/2
            a,b=y-(h-w)/2,y+(h-w)/2
            m.add_lwpolyline([(x+w/2,a,0),(x+w/2,b,1),(x-w/2,b,0),(x-w/2,a,1)],
                             format="xyb",close=True,dxfattribs=dict(layer="SLOT"))
        m.add_text(f"{self.name}   {self.w:g} x {self.h:g} x {self.t:g}   CHECK DATUMS",
                   height=2,dxfattribs=dict(layer="REFERENCE")).set_placement((0,-6))
        doc.saveas(out / (self.name+".dxf"))


def blanks(s):
    lo,hi=s.yoke_x
    w,h,t=hi-lo,s.yoke_half_y*2,s.yoke_thickness
    def holes(coords,d,op):
        return [(x-(lo+hi)/2,y,d,op) for x,y in coords]
    parts = [
        Blank("01_fixed",w,h,t,holes(s.adjusters,4.5,"M5x0.5")+
              holes(s.preload,4.5,"CLEAR_M4"),side=(-38,0,38),
              note="Right edge along X, 3x M4 pilot 12 deep, see CSV. Add locknuts."),
        Blank("02_floating",w,h,t,holes(s.preload,3.3,"M4")+holes(s.rod_centers,4.5,"CLEAR_M4"),
              note="Hardened pads at the 3 adjusters; clearance needed for screw heads."),
        Blank("03_tray",*s.tray,[(x,y,4.5,"CLEAR_M4") for x,y in s.plate_mounts+s.rod_centers]),
        Blank("04_face",*s.plate,[(x,y,3.3,"M4_BLIND_6_BACK") for x,y in s.plate_mounts],
              note="Blind from underside only. Leave top surface continuous."),
    ]
    switch_mid=sum(s.switch_bar_span)/2
    slot_x=s.frame_width/2-20-switch_mid
    slots=tuple((slot_x,y,6.6,13) for y in (-9,9))
    parts += [
        Blank("05_switch",s.switch_bar_span[1]-s.switch_bar_span[0],s.switch_z_half*2,s.switch_plate_thickness,
              [(s.switch_x-switch_mid+k*s.switch_pin_separation/2,0,3.4,"CLEAR_M3") for k in (-1,1)],
              qty=2,slots=slots,note="Fit to measured switch roller and mounting centres."),
        Blank("06_spacer",28,s.switch_z_half*2,s.switch_spacer,[],qty=2,
              slots=tuple((0,y,6.6,13) for y in (-9,9)),note="Between post and switch plate."),
        Blank("07_flag",s.flag_size[0],s.flag_size[2],s.flag_size[1],
              [(x,0,3.4,"CLEAR_M3") for x in (-6,6)],
              note="Match to carriage front edge; check actuation travel before drilling."),
        Blank("08_carriage",s.carriage_size[1],s.carriage_size[2],s.carriage_size[0],
              [(y,s.fixed_height-s.carriage_height,4.5,"CLEAR_M4") for y in (-38,0,38)],
              note="GX80 interface and flag taps deliberately omitted until measured. DXF axes Y,Z."),
    ]
    # A separate tip/tilt cradle under the projector. Reference XY to the
    # optical axis, not the centre of a rectangular stock blank.
    def focus(coords,d,op):
        return [(x,y-s.focus_center_y,d,op) for x,y in coords]
    bore=focus([(0,0)],s.focus_bore,"LENS_CLEARANCE")
    t=s.focus_base[2]
    parts.extend([
        Blank("10_focus_base", *s.focus_base, bore+focus(s.focus_adjusters,4.5,"M5x0.5")+
              focus(s.focus_return,4.5,"CLEAR_M4"), rear=tuple(s.focus_taps),
              note="Adjust from below. 4x rear-edge M4 pilot 12 deep, see CSV. Keep heads clear of Z motion."),
        Blank("11_focus_carrier", *s.focus_carrier, bore+focus(s.focus_return,3.3,"M4_BLIND_6_BACK"),
              note="Blind from below. Add load pads and measured projector interface. Check ventilation."),
        Blank("12_focus_back", *s.focus_back,
              [(x,(t-s.focus_back[1])/2,4.5,"CLEAR_M4") for x in s.focus_taps],
              note="View X,Z. Manual stage bolt pattern omitted pending measurement. Check recesses and access.")
    ])
    return parts


def outputs(parts, out, s):
    folder=out/"plates"
    folder.mkdir(parents=True,exist_ok=True)
    with (out/"holes.csv").open("w",encoding="utf-8",newline="") as fh:
        write=csv.writer(fh).writerow
        write(["part","view","u_from_left_mm","v_from_bottom_mm","pilot_or_clearance_dia_mm","operation"])
        for part in parts:
            part.draw(folder)
            for x,y,d,op in part.holes:
                write([part.name,"face",x+part.w/2,y+part.h/2,d,op])
            for x,y,w,h in part.slots:
                write([part.name,"face",x+part.w/2,y+part.h/2,w,f"vertical slot, overall {h:g}"])
            for y in part.side:
                write([part.name,"right_edge_YZ",y+part.h/2,part.t/2,3.3,"M4 pilot depth 12"])
            for x in part.rear:
                write([part.name,"rear_edge_XZ",x+part.w/2,part.t/2,3.3,"M4 pilot depth 12"])
    with (out/"blanks.csv").open("w",encoding="utf-8",newline="") as fh:
        write=csv.writer(fh).writerow
        write(["part","count","width_mm","height_mm","thickness_mm","check_before_release"])
        for part in parts:
            write([part.name,part.qty,part.w,part.h,part.t,part.note])
        write(["09_rod",2,s.rod_width,s.moving_height-s.yoke_thickness/2+s.plate[2],s.rod_width,
               "M4 pilot both ends centred, depth 10. Match wet materials to resin."])
    assert len(list(folder.glob("*.dxf")))==len(parts)
    for file in folder.glob("*.dxf"):
        doc=ezdxf.readfile(file)
        assert doc.units==units.MM and not doc.audit().errors, file


class Assembly:
    def __init__(self):
        self.fixed={}
        self.moving={}
        self.assy=cq.Assembly(name="FurDLP-05-CONCEPT")
        self.chassis=cq.Assembly(name="Stationary")
        self.stage=cq.Assembly(name="Z-stage")

    def add(self,name,shape,mat=SILVER,moving=False,alpha=1):
        assert shape.isValid() and shape.Volume()>0,name
        (self.stage if moving else self.chassis).add(shape,name=name,color=color(mat,alpha))
        (self.moving if moving else self.fixed)[name]=shape

    def export(self,out,s):
        self.assy.add(self.chassis)
        self.assy.add(self.stage,loc=cq.Location(cq.Vector(0,0,s.surface)))
        path=out/"FurDLP-4040.step"
        self.assy.export(str(path),mode="default")
        check=cq.importers.importStep(str(path))
        assert check.val().isValid()
        return len(check.solids().vals())


def assemble(parts,s):
    a=Assembly()
    add=a.add
    right=s.frame_width/2-20
    rear=s.frame_depth/2-20
    for k in (-1,1):
        add(f"cross-{k}",profile((0,k*rear,20),s.frame_width,"x"))
        for i,x in enumerate((right,63)):
            add(f"rail-{k}-{i}",profile((k*x,0,20),s.frame_depth-80,"y"))
        for j in (-1,1):
            add(f"foot-{k}-{j}",cylinder((right*k,j*rear,-6),16,12),CHARCOAL)
    add("rear-post",profile((0,rear,40+s.rear_post_height/2),s.rear_post_height,"z"))
    add("Z-post",profile((right,0,40+s.right_post_height/2),s.right_post_height,"z"))
    add("vat-seat",box((0,0,(40+s.vat_floor-3)/2),(178,152,s.vat_floor-43)),CHARCOAL)
    vat_h=s.rim-s.vat_floor
    wall=box((0,0,s.vat_floor+vat_h/2),(*s.vat_outer,vat_h))
    inner=box((0,0,s.vat_floor+vat_h/2),(*s.vat_inner,vat_h+2))
    add("vat-wall",wall.cut(inner),"#8bc7d6",alpha=.32)
    add("vat-floor",box((0,0,s.vat_floor-1.5),(*s.vat_outer,3)),STEEL)
    sx=s.slide_back_x
    add("GX80",box((sx,0,s.slide_z),(*s.slide_size[:2],s.slide_size[2]-28)),STEEL)
    add("GX80-standoff",box(((right-20+sx+10)/2,0,s.slide_z),(right-20-sx-10,38,s.slide_size[2])),CHARCOAL)
    for k in (-1,1):
        add(f"Z-guide-{k}",box((sx-14,k*26,s.slide_z),(8,11,s.slide_size[2]-28)))
        add(f"Z-end-{k}",box((sx-8.5,0,s.slide_z+k*(s.slide_size[2]/2-7)),(37,82,14)),CHARCOAL)
    add("1204-envelope",cylinder((sx-17,0,s.slide_z),6,s.slide_size[2]-28))
    high=s.slide_z+s.slide_size[2]/2
    add("coupler",cylinder((sx-17,0,high+13),11,26),COPPER)
    add("57-stepper",box((sx-17,0,high+65),(57,57,78)),CHARCOAL)
    add("focus-manual",box((0,120,403),(72,20,222)),STEEL)
    add("focus-post-spacer",box((0,131.5,403),(38,3,222)),CHARCOAL)
    for k in (-1,1):
        add(f"focus-guide-{k}",box((k*24,106,403),(11,8,222)))
    add("manual-screw",cylinder((0,103,413),4,242))
    add("focus-wheel",cylinder((0,103,550),30,9),CHARCOAL)
    add("focus-spindle",cylinder((0,103,539.75),6,11.5),STEEL)
    add("handle",cylinder((23,103,566),5,23),ORANGE)
    base,carrier,back=(p.solid() for p in parts[8:])
    z_low=s.focus_base_z-s.focus_base[2]/2
    z_top=s.focus_carrier_z-s.focus_carrier[2]/2
    back_y=s.focus_center_y+(s.focus_base[1]+s.focus_back[2])/2
    add("10-focus-base",base.translate((0,s.focus_center_y,s.focus_base_z)),STEEL)
    add("11-focus-carrier",carrier.translate((0,s.focus_center_y,s.focus_carrier_z)))
    add("12-focus-back",back.rotate((0,0,0),(1,0,0),90).translate((
        0,back_y,z_low+s.focus_back[1]/2)),CHARCOAL)
    for i,(x,y) in enumerate(s.focus_adjusters):
        add(f"focus-adjust-{i}",cylinder((x,y,(z_low+z_top)/2),2.25,z_top-z_low),COPPER)
        add(f"focus-knob-{i}",cylinder((x,y,z_low-3),5,6),ORANGE)
    for i,(x,y) in enumerate(s.focus_return):
        add(f"focus-return-{i}",cylinder((x,y,z_low-2.5),4,5),CHARCOAL)
    add("projector-envelope",box((0,14,445),(92,119,83)),WHITE)
    add("lens-mount",cylinder((0,0,399),34,9),STEEL)
    add("lens",cylinder((0,0,(394.5+s.lens_at)/2),26,394.5-s.lens_at),CHARCOAL)
    add("control-case",box((-146,-106,100),(106,18,72)),CHARCOAL)
    add("control-bracket",box((-158,-104,52),(48,17,24)),STEEL)
    add("Pi5-envelope",box((-157,20,59),(56,85,24)),GREEN)
    add("TB6600-envelope",box((-147,111,76),(68,74,54)),CHARCOAL)
    fixed,floating,tray,plate,switch,spacer,flag,carriage=(p.solid() for p in parts[:8])
    xc=sum(s.yoke_x)/2
    add("01-fixed-yoke",fixed.translate((xc,0,s.fixed_height)),SILVER,True)
    add("02-tilt-yoke",floating.translate((xc,0,s.moving_height)),STEEL,True)
    add("03-undertray",tray.translate((0,0,-s.plate[2]-s.tray[2]/2)),CHARCOAL,True)
    add("04-print-face",plate.translate((0,0,-s.plate[2]/2)),SILVER,True)
    z0=s.surface+s.carriage_height
    trip=s.flag_size[2]/2+s.roller_radius+s.switch_lever_drop
    for k,z in ((1,z0+s.origin_offset+trip),(-1,z0-s.usable_dip-trip)):
        add(f"05-switch-bar-{k}",switch.rotate((0,0,0),(1,0,0),90).translate((
            sum(s.switch_bar_span)/2,-20-s.switch_spacer-s.switch_plate_thickness/2,z)),STEEL)
        add(f"06-spacer-{k}",spacer.rotate((0,0,0),(1,0,0),90).translate((right,-20-s.switch_spacer/2,z)),STEEL)
        add(f"NC-{k}",box((s.switch_x,-56,z),(26,14,15)),CHARCOAL)
        add(f"roller-{k}",cylinder((s.switch_x-19,-55,z-k*s.switch_lever_drop),
                                      s.roller_radius,6,(0,1,0)),ORANGE)
    add("07-flag",flag.rotate((0,0,0),(1,0,0),90).translate((103,-49.5,s.carriage_height)),ORANGE,True)
    # Rotate plate normal +Z to +X and the plate's horizontal axis to Y.
    add("08-carriage",carriage.rotate((0,0,0),(1,1,1),120).translate((
        s.carriage_x,0,s.carriage_height)),CHARCOAL,True)
    for k in (-1,1):
        add(f"slider-shoe-{k}",box((120,k*26,s.carriage_height),(16,22,57)),STEEL,True)
    rod_top=s.moving_height-s.yoke_thickness/2
    for i,(x,y) in enumerate(s.rod_centers):
        rod=box((x,y,(rod_top-s.plate[2])/2),(s.rod_width,s.rod_width,rod_top+s.plate[2]))
        for end in (-s.plate[2]+4.5,rod_top-4.5):
            rod=rod.cut(cylinder((x,y,end),1.65,11))
        add(f"09-post-{i}",rod,SILVER,True)
    for i,(x,y) in enumerate(s.adjusters):
        z0=s.moving_height+s.yoke_thickness/2
        z1=s.fixed_height+s.yoke_thickness/2+4
        # Nominal thread pilot envelopes; threads and spring stacks are not modelled.
        add(f"trim-{i}",cylinder((x,y,(z0+z1)/2),2.25,z1-z0),COPPER,True)
        add(f"adjust-knob-{i}",cylinder((x,y,z1+3.5),7,7),ORANGE,True)
    for i,(x,y) in enumerate(s.preload):
        add(f"preload-{i}",cylinder((x,y,s.fixed_height+8),4.8,6),CHARCOAL,True)
    return a


def overlap(a,b):
    # End-face contact is permitted. Use an exact solid intersection only
    # for boxes that intersect in all three coordinates.
    p,q=a.BoundingBox(),b.BoundingBox()
    for axis in "xyz":
        lo=max(getattr(p,axis+"min"),getattr(q,axis+"min"))
        hi=min(getattr(p,axis+"max"),getattr(q,axis+"max"))
        if hi-lo<=1e-6:
            return 0
    return max(0,a.intersect(b).Volume())


def audit(a,s,solid_count):
    gaps={
        "vat_side_x_each":(s.vat_inner[0]-s.tray[0])/2,
        "vat_side_y_each":(s.vat_inner[1]-s.tray[1])/2,
        "tray_to_vat_floor_at_lower_switch":s.surface-s.usable_dip-s.plate[2]-s.tray[2]-s.vat_floor,
        "dry_mount_to_rim_at_lower_switch":s.surface-s.usable_dip+s.moving_height-s.yoke_thickness/2-s.rim,
        "beam_to_yoke_conservative_x":s.yoke_x[0]-max(s.image[0]/2,s.lens_radius),
        "rod_to_plate_x":min(x for x,_ in s.rod_centers)-s.rod_width/2-s.plate[0]/2,
        "yoke_gap":s.fixed_height-s.moving_height-s.yoke_thickness,
        "lens_mount_radial":s.focus_bore/2-34,
        "focus_tilt_gap":s.focus_carrier_z-s.focus_base_z-(s.focus_base[2]+s.focus_carrier[2])/2,
        "focus_head_to_yoke_at_home":s.focus_base_z-s.focus_base[2]/2-6-(
             s.surface+s.origin_offset+s.fixed_height+s.yoke_thickness/2+11),
        "Z_shoe_to_top_cap_at_home":s.slide_z+s.slide_size[2]/2-14-(s.surface+s.origin_offset+s.carriage_height+28.5),
    }
    assert min(gaps.values())>0,gaps
    positions=sorted(set([-s.origin_offset,0,s.usable_dip]+[i*s.usable_dip/12 for i in range(1,12)]))
    collisions=[]
    checks=0
    internal_checks=0
    for subset in (a.fixed,a.moving):
        for (n,u),(m,v) in itertools.combinations(subset.items(),2):
            internal_checks+=1
            vol=overlap(u,v)
            if vol>1e-4:
                collisions.append(["assembly",n,m,round(vol,4)])
    for depth in positions:
        for name,part in a.moving.items():
            moved=part.translate((0,0,s.surface-depth))
            for fixed,other in a.fixed.items():
                checks+=1
                vol=overlap(moved,other)
                if vol>1e-4:
                    collisions.append([depth,name,fixed,round(vol,4)])
    if collisions:
        raise ValueError(f"Check interference: {collisions[:12]}")
    return dict(units="mm", status="illustrative geometry only", step_solids=solid_count,
                internal_pairs=internal_checks, moving_to_fixed_pairs=checks, sampled_platform_depths=positions, nominal_gaps=gaps,
                positive_volume_intersections=collisions,
                excluded=["purchased part internals","cables","screw heads not modelled",
                          "tolerances","tilt range","manual focus travel","deflection","switch overtravel","braking distance"])


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--dimensions",type=Path,default=HERE/"dimensions.json")
    p.add_argument("--out",type=Path,default=Path("build/mechanics"))
    args=p.parse_args()
    s=SimpleNamespace(**json.loads(args.dimensions.read_text(encoding="utf-8")))
    assert s.units=="mm" and s.profile==40
    parts=blanks(s)
    outputs(parts,args.out,s)
    machine=assemble(parts,s)
    solids=machine.export(args.out,s)
    result=audit(machine,s,solids)
    (args.out/"checks.json").write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(result,indent=2))


if __name__=="__main__":
    main()
