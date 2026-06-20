"""Auto-discovery of operations, sources, and views.

Walks each subpackage with ``pkgutil.iter_modules`` and imports every submodule.
Decorator side effects populate the registry. Idempotent.

Called once from the bootstrap before ``mount_all``. Also called by the
conformance test so the test sees every entry without manual imports.
"""

from __future__ import annotations

import importlib
import logging
import pkgutil

logger = logging.getLogger(__name__)


_DISCOVERY_PACKAGES: tuple[str, ...] = (
    "notesmcp.operations",
    "notesmcp.sources",
    "notesmcp.views",
)


def discover_all() -> None:
    """Import every submodule under the discovery packages.

    The decorators in ``notesmcp.registry.decorators`` register their target
    as a side effect of being executed. Importing the module is what makes
    the decoration fire.

    Idempotent: a module imported twice yields the same cached object; the
    decorator inside runs only the first time.
    """
    for package_name in _DISCOVERY_PACKAGES:
        try:
            package = importlib.import_module(package_name)
        except ModuleNotFoundError:
            logger.debug("discovery: package %s not present (skipping)", package_name)
            continue
        for module_info in pkgutil.iter_modules(package.__path__, package.__name__ + "."):
            importlib.import_module(module_info.name)
