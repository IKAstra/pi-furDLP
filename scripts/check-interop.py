"""Cross-check Studio's binary STL and FDP masks against the Python slicer."""
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image
from furdlp.card import CardSource
from furdlp.slicer import slice_model

examples = Path(__file__).resolve().parents[1] / "examples"
for name in ("DEMO", "Helix"):
    source = CardSource(examples / (name+".FDP"))
    with TemporaryDirectory() as folder:
        mesh = examples / ("demo.stl" if name == "DEMO" else "Helix.stl")
        job = slice_model(mesh, folder, source.job.settings)
        assert len(job.layers) == len(source.job.layers)
        bad = []
        for layer in job.layers:
            with Image.open(Path(folder) / layer.image) as image:
                count = int(np.sum(np.asarray(image) != np.asarray(source.frame(layer))))
                if count:
                    bad.append((layer.index, count))
        if bad:
            raise ValueError(f"{name}: {len(bad)} different layers; first 8 {bad[:8]}")
        print(f"{name}: {len(job.layers)} layers, all {len(job.layers)*1920*1080:,} pixels equal")
