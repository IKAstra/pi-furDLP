"""Package tracked sources, a Pi kit, mechanical drawings and a tested Windows build."""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import re
import subprocess
import sys
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
APP = DIST / "FurDLP-Studio-3"
VERSION = json.loads((ROOT / "simulator/package.json").read_text("utf-8"))["version"]
KIT = f"FurDLP-{VERSION}"
ROOT_FILES = {".gitignore", ".gitattributes", "README.md", "AUTHORS.md", "FurDLP-Studio.html",
              "requirements-tested.txt", "pyproject.toml", "launch-panel-demo.cmd",
              "launch-axis-demo.cmd", "launch-classic.cmd", "launch-studio.cmd", "setup-windows.cmd"}
DIRS = {"src", "docs", "profiles", "examples", "tests", "mechanics", "scripts", "native", "simulator"}
FORBIDDEN = {".git", "node_modules", "__pycache__", ".pytest_cache", ".venv", "output", "dist"}
REQUIRED = {"src/furdlp/axis.py", "native/step.c", "mechanics/reference/FurDLP-4040.step",
            "simulator/package-lock.json", "examples/demo-job/job.json", "examples/DEMO.FDP",
            "examples/Helix.FDP", "docs/pi5.md", "profiles/pi5.example.json", "profiles/pi5.simulation.json",
            "scripts/launch-pi5.sh", "scripts/setup-pi5.sh", "scripts/build-rp1.sh", "scripts/check-pi5.py"}


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def safe(name):
    parts = Path(name).parts
    return (bool(parts) and not Path(name).is_absolute() and ".." not in parts and ":" not in name
            and not FORBIDDEN.intersection(parts) and not any(p.endswith(".egg-info") for p in parts)
            and not name.lower().endswith((".pyc", ".jsonl", ".local.json", ".env", ".key", ".pem")))


def sources():
    if (ROOT / ".git").exists():
        listing = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).decode().split("\0")
    else:
        # An exported source archive can be rebuilt without .git. Do not glob the build tree.
        listing = [*ROOT_FILES, *(p.relative_to(ROOT).as_posix() for folder in DIRS
                                 for p in (ROOT / folder).rglob("*") if p.is_file())]
    result = {name: ROOT / name for name in listing
              if safe(name) and (name in ROOT_FILES or name.split("/")[0] in DIRS)}
    missing = (ROOT_FILES | REQUIRED) - result.keys()
    if missing or sum(p.endswith(".dxf") for p in result) != 11:
        raise RuntimeError(f"Check the tracked release files and 11 DXFs: {sorted(missing)}")
    for name, path in result.items():
        if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(ROOT):
            raise ValueError(name)
    return result


def cached_pio(required=False):
    script = (ROOT / "scripts/build-rp1.sh").read_text("utf-8")
    rev = re.search(r"(?m)^rev=([0-9a-f]{40})$", script)[1]
    digest = re.search(r"(?m)^sha=([0-9a-f]{64})$", script)[1]
    name = f"build/pi5/utils-{rev}.tar.gz"
    archive = ROOT / name
    if not archive.is_file() and not required:
        print("Pi kit will fetch SHA-pinned piolib at setup. Use --require-pio for a prefilled kit.")
        return {}
    if not archive.is_file() or sha(archive) != digest:
        raise RuntimeError("Missing or mismatched upstream utils archive")
    return {name: archive}


def notices():
    base = Path(sys.base_prefix)
    for name in ("LICENSE.txt", "tcl/tk8.6/license.terms", "tcl/tcl8.6/license.terms"):
        if (base / name).is_file():
            yield f"licenses/Python/{name}", base / name
    for package in ("numpy", "Pillow", "trimesh", "shapely", "pygame", "pyinstaller",
                    "smbus2", "pigpio", "pyserial", "packaging"):
        try:
            dist = importlib.metadata.distribution(package)
        except importlib.metadata.PackageNotFoundError:
            continue
        for entry in dist.files or ():
            if (".dist-info" in entry.parts[0] and
                    ("licenses" in entry.parts or entry.name.lower().startswith(("copying", "license")))):
                yield "licenses/" + entry.as_posix(), Path(dist.locate_file(entry))


def windows(source):
    smoke = json.loads((ROOT / "output/frozen-smoke.json").read_text("utf-8"))
    if not (smoke.get("passed") and smoke["panel_layers"] == 20 and smoke["axis_demo"] == "homed"
            and smoke["hardware_accessed"] is False and (APP / "FurDLP-Studio.exe").is_file()):
        raise RuntimeError("Build and validate the Windows app first")
    result = {p.relative_to(APP).as_posix(): p for p in (APP / "_internal").rglob("*")
              if p.is_file() and p.name != "direct_url.json"}
    if "_internal/base_library.zip" not in result:
        raise RuntimeError("Incomplete Windows runtime")
    for name in ("FurDLP-Studio.html", "AUTHORS.md", "launch-panel-demo.cmd", "launch-classic.cmd",
                 "launch-axis-demo.cmd", *(n for n in source if n.startswith("examples/")
                                            and not n.endswith(".py"))):
        if sha(source[name]) != sha(APP / name):
            raise ValueError(f"Stale application content: {name}")
        result[name] = APP / name
    result["FurDLP-Studio.exe"] = APP / "FurDLP-Studio.exe"
    result["使用说明.md"] = ROOT / "docs/windows-quickstart.md"
    result.update(notices())
    return result


def package(filename, prefix, entries):
    target = DIST / (filename + ".zip")
    temp = target.with_suffix(".zip.part")
    try:
        with zipfile.ZipFile(temp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            for name, path in sorted(entries.items()):
                if not safe(name) or path.is_symlink():
                    raise ValueError(name)
                data = path.read_bytes()
                if name.endswith((".cmd", ".ps1")):
                    data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
                if name.endswith((".sh", ".py", ".mjs", ".html", ".txt", ".c", ".gcode", ".md", ".json")):
                    data = data.replace(b"\r\n", b"\n")
                info = zipfile.ZipInfo.from_file(path, f"{prefix}/{name}")
                info.create_system = 3
                info.external_attr = (0o100755 if name.endswith((".sh", ".exe")) else 0o100644) << 16
                archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)
        with zipfile.ZipFile(temp) as archive:
            if archive.testzip() or len(archive.namelist()) != len(entries):
                raise RuntimeError(f"Bad archive {target.name}")
        temp.replace(target)
        return target
    finally:
        temp.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-pio", action="store_true", help="Require the preloaded utils source")
    parser.add_argument("--skip-windows", action="store_true", help="Build only portable packages")
    args = parser.parse_args()
    expected = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]["version"]
    if VERSION.replace("-alpha.", "a") != expected:
        raise ValueError("Version mismatch")
    DIST.mkdir(exist_ok=True)
    source = sources()
    pi = {**source, **cached_pio(args.require_pio)}
    cad = {name: p for name, p in source.items() if name.startswith(("mechanics/", "docs/images/"))
           or name in ("AUTHORS.md", "FurDLP-Studio.html", "docs/pi5.md", "profiles/pi5.example.json")}
    files = [package(f"{KIT}-source", KIT, source), package(f"{KIT}-Pi5", f"{KIT}-Pi5", pi),
             package(f"FurDLP-4040-{VERSION}", "FurDLP-4040", cad)]
    if not args.skip_windows:
        files.append(package(f"FurDLP-Studio-{VERSION}-Windows", APP.name, windows(source)))
    tour = DIST / "FurDLP-05.mp4"
    if tour.is_file():
        files.append(tour)
    report = json.dumps([dict(file=f.name, bytes=f.stat().st_size, sha256=sha(f)) for f in files], indent=2)
    (DIST / "release-checksums-3.json").write_text(report + "\n", encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()
