"""
Late-bound access to gcp.copy_folder, the public face of the copier.

Callers and tests replace names (``service``, ``_copy_permissions``, ...) on
gcp.copy_folder. Code in gcp.copier reads those names through ``facade`` at call
time, so a replacement there is still seen. The import is deferred to avoid a
cycle: gcp.copy_folder imports these modules.
"""

import importlib
from typing import Any


class _CopyFolderFacade:
    def __getattr__(self, name: str) -> Any:
        return getattr(importlib.import_module("gcp.copy_folder"), name)


facade = _CopyFolderFacade()
