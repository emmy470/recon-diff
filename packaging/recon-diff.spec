# -*- mode: python ; coding: utf-8 -*-

import argparse
import sys
import tomllib
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

spec_dir = Path(SPECPATH).resolve()
project_root = spec_dir.parent
package_dir = project_root / "src" / "recon_diff"
version = tomllib.loads((project_root / "pyproject.toml").read_text(encoding="utf-8"))["project"][
    "version"
]

parser = argparse.ArgumentParser()
parser.add_argument("--gui", action="store_true")
gui = parser.parse_args().gui
entry_name = "recon_diff_gui_entrypoint.py" if gui else "recon_diff_cli_entrypoint.py"
app_name = "recon-diff-gui" if gui else "recon-diff"
bundle_icon = spec_dir / ("recon-diff.ico" if sys.platform == "win32" else "recon-diff.icns")
macos_app = sys.platform == "darwin" and gui

a = Analysis(
    [str(spec_dir / entry_name)],
    pathex=[str(project_root / "src")],
    binaries=[],
    datas=[
        (str(package_dir / "assets"), "recon_diff/assets"),
        (str(package_dir / "templates"), "recon_diff/templates"),
    ],
    hiddenimports=[*collect_submodules("recon_diff"), "tkinter"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

if macos_app:
    exe = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        name=app_name,
        icon=str(bundle_icon),
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        upx_exclude=[],
        console=False,
    )
    collection = COLLECT(
        exe,
        a.binaries,
        a.datas,
        strip=False,
        upx=False,
        upx_exclude=[],
        name="recon-diff",
    )
    app = BUNDLE(
        collection,
        name="recon-diff.app",
        icon=str(bundle_icon),
        bundle_identifier="io.github.emmy470.recon-diff",
        version=version,
        info_plist={
            "CFBundleShortVersionString": version,
            "CFBundleVersion": version,
            "NSHighResolutionCapable": True,
        },
    )
else:
    exe = EXE(
        pyz,
        a.scripts,
        a.binaries,
        a.datas,
        [],
        name=app_name,
        icon=str(bundle_icon) if sys.platform == "win32" else None,
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        upx_exclude=[],
        runtime_tmpdir=None,
        console=not gui,
    )
