"""Plugins: folders in ``data/worker/plugins/`` that add features to plsync.

A plugin is trusted code (it runs inside the worker, with no sandbox). See
``docs/plugins.md`` for how to write one; ``plugins/lyrics/`` is the example.
"""

from plsync.plugins.host import PluginHost
from plsync.plugins.manifest import API_VERSION, Manifest, ManifestError

__all__ = ["API_VERSION", "Manifest", "ManifestError", "PluginHost"]
