"""Package the checked Windows folder and a small independent source archive."""
from pathlib import Path
import hashlib
import json
import shutil
import zipfile

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
APP = DIST / "FurDLP-Studio"


def add_tree(archive, path, prefix):
    for file in sorted(path.rglob("*")):
        if (file.is_file() and "__pycache__" not in file.parts
                and not any(part.endswith(".egg-info") for part in file.parts)
                and file.suffix != ".pyc"):
            archive.write(file, (prefix / file.relative_to(path)).as_posix())


def main():
    result = json.loads((ROOT / "output/frozen-smoke.json").read_text(encoding="utf-8"))
    if not result.get("passed") or not (APP / "FurDLP-Studio.exe").is_file():
        raise RuntimeError("Build and validate the packaged runtime first")
    shutil.copy2(ROOT / "docs/windows-quickstart.md", APP / "使用说明.md")
    shutil.copy2(ROOT / "AUTHORS.md", APP / "AUTHORS.md")
    shutil.copytree(ROOT / "examples", APP / "examples", dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    windows = DIST / "FurDLP-Studio-2.0.0-Windows.zip"
    with zipfile.ZipFile(windows, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        add_tree(archive, APP, Path("FurDLP-Studio"))
    source = DIST / "FurDLP-2.0.0-source.zip"
    with zipfile.ZipFile(source, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        prefix = Path("FurDLP-2.0.0")
        for directory in ("src", "tests", "docs", "profiles", "examples", "scripts"):
            add_tree(archive, ROOT / directory, prefix / directory)
        for name in ("README.md", "AUTHORS.md", "pyproject.toml", ".gitignore", "setup-windows.cmd", "launch-studio.cmd", "requirements-tested.txt"):
            archive.write(ROOT / name, (prefix / name).as_posix())
    data = []
    for file in (windows, source):
        with zipfile.ZipFile(file) as archive:
            if archive.testzip() is not None:
                raise RuntimeError("Archive verification failed")
        data.append({"file": file.name, "bytes": file.stat().st_size, "sha256": hashlib.sha256(file.read_bytes()).hexdigest()})
    (DIST / "release-checksums.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    print(json.dumps(data, indent=2))


if __name__ == "__main__":
    main()
