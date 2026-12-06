"""Every hook and scheduled job: ``hooks.discovery`` imports each module of ``notesmcp.hooks``."""

from PyInstaller.utils.hooks import collect_submodules

hiddenimports = collect_submodules("notesmcp.hooks", on_error="raise")
