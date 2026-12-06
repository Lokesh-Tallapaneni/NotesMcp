"""Every JSON API domain: ``web.api`` mounts each module it finds by scanning."""

from PyInstaller.utils.hooks import collect_submodules

hiddenimports = collect_submodules("notesmcp.web.api", on_error="raise")
