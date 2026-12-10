# PyInstaller spec for the desktop app: one folder (--onedir) with NotesMCP[.exe], and on Windows a
# console twin notesmcp-cli.exe for flags that print (--doctor, --mint-key, --setup).
# Built by `scripts/release.py build`, which writes the icons to build/icons first.
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).parent
ICONS = ROOT / "build" / "icons"
WINDOWS = sys.platform == "win32"

datas = []
for package in ("notesmcp", "veloce", "dateparser", "webview", "segno", "tzdata"):
    datas += collect_data_files(package)

a = Analysis(
    [str(ROOT / "packaging" / "notesmcp_app.py")],
    pathex=[str(ROOT / "src")],
    datas=datas,
    hiddenimports=collect_submodules("notesmcp") + collect_submodules("uvicorn"),
    excludes=["pytest", "mypy", "ruff", "playwright", "testcontainers", "tkinter"],
)
pyz = PYZ(a.pure)
icon = str(ICONS / ("notesmcp.ico" if WINDOWS else "notesmcp.png"))
app = EXE(
    pyz,
    a.scripts,
    exclude_binaries=True,
    name="NotesMCP",
    console=not WINDOWS,
    icon=icon,
)
programs = [app]
if WINDOWS:
    programs.append(
        EXE(pyz, a.scripts, exclude_binaries=True, name="notesmcp-cli", console=True, icon=icon)
    )
COLLECT(*programs, a.binaries, a.datas, name="NotesMCP")
