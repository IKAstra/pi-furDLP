"""Compare full exports to a second source tree, including every decoded pixel.

Example: python scripts/compare-slicers.py ../furdlp-2/src --runs 3
"""
import argparse
import hashlib
import json
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time

from PIL import Image
import trimesh


def trial(src, path, aa):
    sys.path.insert(0, src)
    from furdlp.models import SliceSettings
    from furdlp.slicer import slice_model
    cfg = SliceSettings(antialias=aa, layer_height_mm=.05 if path.stem == "demo" else .5)
    with tempfile.TemporaryDirectory() as temp:
        out = Path(temp) / "job"
        start = time.perf_counter()
        job = slice_model(path, out, cfg)
        duration = time.perf_counter()-start
        hashes = []
        for layer in job.layers:
            with Image.open(out / layer.image) as img:
                hashes.append(hashlib.sha256(img.tobytes()).hexdigest())
        print(json.dumps([duration, hashes]))


def compare(baseline, runs):
    root = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / "ellipsoid.stl"
        sphere = trimesh.creation.icosphere(subdivisions=4, radius=18)
        sphere.apply_scale([1.0, .82, 2/3])
        sphere.export(path)
        paths = [(root / "examples" / "demo.stl", 1), (path, 1), (path, 2)]
        for model, factor in paths:
            data = [[], []]
            hashes = None
            for i in range(runs):
                for idx in (i%2, 1-i%2):
                    src = (baseline, root / "src")[idx]
                    result = subprocess.check_output([sys.executable, __file__, "--trial", str(src),
                                                      str(model), str(factor)], text=True)
                    seconds, frames = json.loads(result)
                    data[idx].append(seconds)
                    if hashes is not None and hashes != frames:
                        raise RuntimeError(f"Pixel mismatch in {model.name}, AA={factor}")
                    hashes = frames
            old, new = map(statistics.median, data)
            print(json.dumps(dict(model=model.name, aa=factor, layers=len(hashes),
                                  seconds=data, median_ratio=old/new, pixels_equal=True)), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path, nargs="?")
    parser.add_argument("--trial", nargs=3)
    parser.add_argument("--runs", type=int, default=3)
    args = parser.parse_args()
    if args.trial:
        trial(args.trial[0], Path(args.trial[1]), int(args.trial[2]))
    elif args.baseline and (args.baseline / "furdlp" / "slicer.py").is_file() and args.runs > 0:
        compare(args.baseline, args.runs)
    else:
        parser.error("Supply the baseline src/ directory and at least one run")
