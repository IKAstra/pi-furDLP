"""Generate a tiny, closed square tube without CAD or boolean dependencies.

Usage after installing FurDLP:
    python examples/generate_demo.py
    python examples/generate_demo.py examples/demo.stl --job-output examples/demo-job

The 20 x 20 x 1 mm model has a 10 x 10 mm through-hole. Its theoretical
cross-sectional area is 300 mm². These are demo settings, not a resin profile.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import trimesh


def make_square_tube(outer_mm=20.0, inner_mm=10.0, height_mm=1.0):
    """Build a consistently oriented square tube from eight quadrilateral sides."""
    if not (0 < inner_mm < outer_mm and height_mm > 0):
        raise ValueError("Require 0 < inner_mm < outer_mm and height_mm > 0")
    corners = np.array([[-1, -1], [1, -1], [1, 1], [-1, 1]])
    ring = np.vstack((corners * outer_mm / 2, corners * inner_mm / 2))
    vertices = np.vstack((np.column_stack((ring, np.zeros(8))),
                          np.column_stack((ring, np.full(8, height_mm)))))
    faces = []
    for i in range(4):
        j = (i + 1) % 4
        faces.extend([
            [i, j, j + 8], [i, j + 8, i + 8],
            [i + 4, i + 12, j + 12], [i + 4, j + 12, j + 4],
            [i + 8, j + 8, j + 12], [i + 8, j + 12, i + 12],
            [i, j + 4, j], [i, i + 4, j + 4],
        ])
    return trimesh.Trimesh(vertices=vertices, faces=faces, process=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", nargs="?", type=Path, default=Path("examples/demo.stl"))
    parser.add_argument("--job-output", type=Path, help="Also create a complete demonstration job")
    args = parser.parse_args()
    if args.output.exists():
        parser.error(f"Output already exists: {args.output}")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    mesh = make_square_tube()
    mesh.export(args.output)
    print(f"Created {args.output.resolve()} (20 x 20 x 1 mm, 10 mm square hole)")
    if args.job_output:
        from furdlp.models import SliceSettings
        from furdlp.slicer import slice_model

        job = slice_model(args.output, args.job_output, SliceSettings())
        print(f"Created {args.job_output.resolve()} ({len(job.layers)} layers)")


if __name__ == "__main__":
    main()
