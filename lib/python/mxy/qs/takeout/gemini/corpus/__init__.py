"""PEP 549 and PEP 562 lazy package export loader for gemini.corpus (including HcipWaveCache)."""

import pkgutil

from mxy.core import workspace  # PackageExports

__path__ = pkgutil.extend_path(__path__, __name__)

__all__, __getattr__, __dir__ = workspace.PackageExports.bindPackage(
    __name__, __path__, globals(), eager=False
)
