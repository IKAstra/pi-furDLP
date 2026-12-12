"""Independent point-in-polygon comparisons, including boundary centres."""
from dataclasses import replace
from pathlib import Path
import numpy as np
import pytest
from PIL import Image
import shapely
from shapely import MultiPolygon, Polygon, box
from shapely.affinity import rotate, translate

from furdlp.models import SliceSettings
from furdlp.slicer import _ActiveFaces, _load_mesh, _rasterize, _section_geometry
from furdlp.profile import load_profile
from furdlp.controller import simulate_job


ROOT=Path(__file__).resolve().parents[1]


def reference(geometry,cfg):
    w,h=cfg.resolution_x*cfg.antialias,cfg.resolution_y*cfg.antialias
    x=(np.arange(w)+.5)*(cfg.build_width_mm/w)-cfg.build_width_mm/2
    y=cfg.build_depth_mm/2-(np.arange(h)+.5)*(cfg.build_depth_mm/h)
    a=shapely.contains_xy(geometry,x[None,:],y[:,None])
    ref=Image.fromarray(a.astype(np.uint8)*255)
    if cfg.antialias>1:
        ref=ref.resize((cfg.resolution_x,cfg.resolution_y),Image.Resampling.BOX)
    if cfg.mirror_x:
        ref=ref.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    if cfg.mirror_y:
        ref=ref.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    return ref.tobytes()


@pytest.mark.parametrize("factor",[1,2,4])
def test_raster_equals_geos(factor):
    cfg=SliceSettings(resolution_x=128,resolution_y=96,antialias=factor,build_width_mm=32,build_depth_mm=24)
    # Half-pixel coordinates force ties at edges and vertices.
    half=.125/factor
    outer=box(-10+half,-8+half,10+half,8+half)
    hollow=outer.difference(box(-5+half,-5+half,5+half,5+half))
    shapes=[
        MultiPolygon([]),
        MultiPolygon([hollow,box(-2,-2,2,2)]),
        MultiPolygon([outer,box(12+half,-7+half,15+half,9+half)]),
        MultiPolygon([Polygon([(half,-10+half),(10+half,half),(half,10+half),(-10+half,half)])]),
    ]
    rng=np.random.default_rng(3439)
    for i in range(12):
        points=rng.uniform([-6,-5],[6,5],(16,2))
        poly=shapely.convex_hull(shapely.MultiPoint(points))
        shapes.append(MultiPolygon([translate(rotate(poly,i*9.1),i/4,-i/7)]))
    for idx,shape in enumerate(shapes):
        s=replace(cfg,mirror_x=bool(idx%2),mirror_y=bool(idx%3))
        assert _rasterize(shape,s,None).tobytes()==reference(shape,s)


def test_face_sweep_matches_whole_mesh():
    mesh=_load_mesh(ROOT/"examples/Helix.stl",SliceSettings())
    sweep=_ActiveFaces(mesh)
    for z in [.01,.23,.787,1.602,3.23,4.777,11.777,14.389]:
        expected=_section_geometry(mesh,z)
        assert expected.equals_exact(_section_geometry(mesh,z,sweep.advance(z)),tolerance=0)


def test_pulse_clock_includes_ramps_and_quantized_steps():
    p=load_profile(ROOT/"profiles/pi5.simulation.json")
    file=ROOT/"examples/DEMO.FDP"
    result=simulate_job(file,profile=p)
    assert result["simulated_seconds"]>simulate_job(file)["simulated_seconds"]
    assert result["motion"]["forward_steps"]==40400
    assert result["motion"]["return_steps"]==40000
    assert result["motion"]["max_z_mm"]==6
    assert result["motion"]["tx_words"]<80400
    other=simulate_job(file,profile=replace(p,steps_per_mm=333))
    assert other["motion"]["forward_steps"]-other["motion"]["return_steps"]==333
    assert 0<other["motion"]["largest_rounding_error_um"]<=round(500/333,6)
    with pytest.raises(ValueError,match="行程"):
        simulate_job(file,profile=replace(p,max_z_mm=5.99))
    with pytest.raises(ValueError,match="标定"):
        p.validate(require_hardware=True)
