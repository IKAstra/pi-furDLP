"""Create user menu launchers for the slicer, commissioning and local printing.

Run on the Pi after setup. Optional --login selects *only* a waiting panel
for the current desktop user. No command generated here contains a print job
for the physical machine.
"""
import argparse
import os
from pathlib import Path
import stat
import sys
import tempfile


def quote(text):
    s=str(text)
    if "\n" in s or "\r" in s:
        raise ValueError("Path contains a line break")
    # Desktop Entry escaping followed by Exec field quoting.
    for char in ('\\','"','\x60','$'):
        s=s.replace(char,'\\'+char)
    return '"'+s.replace('\\','\\\\').replace('%','%%')+'"'


def entry(name,cmd,root):
    wd=str(root).replace('\\','\\\\')
    return (f"[Desktop Entry]\nType=Application\nVersion=1.0\nName={name}\n"
            f"Exec={cmd}\nPath={wd}\nTerminal=false\nIcon=applications-engineering\n"
            "Categories=Graphics;Engineering;\nStartupNotify=false\nX-FurDLP-Launcher=true\n")


def install(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    if path.is_symlink() or (path.exists() and "X-FurDLP-Launcher=true" not in path.read_text(encoding="utf8")):
        raise FileExistsError(f"Keeping existing entry: {path}")
    with tempfile.NamedTemporaryFile("w",encoding="utf8",dir=path.parent,delete=False) as stream:
        stream.write(data)
    try:
        os.chmod(stream.name,stat.S_IRUSR|stat.S_IWUSR|stat.S_IXUSR)
        os.replace(stream.name,path)
    finally:
        Path(stream.name).unlink(missing_ok=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--login",choices=["demo","panel","off"])
    args=parser.parse_args()
    if sys.platform!="linux" or os.geteuid()==0:
        parser.error("Run as the Linux desktop user")
    root=Path(__file__).resolve().parents[1]
    menu=Path(os.getenv("XDG_DATA_HOME",Path.home()/".local/share"))/"applications"
    login=Path(os.getenv("XDG_CONFIG_HOME",Path.home()/".config"))/"autostart/furdlp.desktop"
    shell="bash "+quote(root/"scripts/launch-pi5.sh")
    html=(root/"FurDLP-Studio.html").as_uri()+"#slice"
    entries={
        "studio":entry("FurDLP · 离线切片","xdg-open "+quote(html),root),
        "demo":entry("FurDLP · 面板演示",shell,root),
        "axis":entry("FurDLP · Z 轴校准",shell+" --axis",root),
        "panel":entry("FurDLP · 本机打印",shell+" --execute",root),
    }
    for key,data in entries.items():
        install(menu/f"furdlp-{key}.desktop",data)
    if args.login=="off":
        if login.exists() and not login.is_symlink() and "X-FurDLP-Launcher=true" in login.read_text():
            login.unlink()
    elif args.login:
        install(login,entries[args.login])


if __name__=="__main__":
    main()
