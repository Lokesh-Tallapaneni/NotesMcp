"""Every sync hook: ``hooks.discovery`` imports each module of ``notesmcp.hooks`` by scanning."""

from PyInstaller.utils.hooks import collect_submodules

hiddenimports = collect_submodules("notesmcp.hooks", on_error="raise")
