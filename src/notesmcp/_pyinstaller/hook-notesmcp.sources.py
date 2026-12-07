"""Every provider folder: discovery imports each ``sources/<name>/spec.py`` by scanning."""

from PyInstaller.utils.hooks import collect_submodules

hiddenimports = collect_submodules("notesmcp.sources", on_error="raise")
