"""Dynamic PEP 549/562 one-class-per-file loader for mxy.qs.streams.dmarc."""

import pkgutil
from typing import List

from mxy.core import workspace  # PackageExports

__path__ = pkgutil.extend_path(__path__, __name__)
__all__: List[str] = []

__all__, __getattr__, __dir__ = workspace.PackageExports.bindPackage(
    __name__, __path__, globals(), eager=False
)
