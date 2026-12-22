"""Every runtime folder: discovery imports each ``runtimes/<name>/spec.py`` by scanning."""

from PyInstaller.utils.hooks import collect_submodules

hiddenimports = collect_submodules("notesmcp.agent_sessions.runtimes", on_error="raise")
