"""Tactus registration for task and suite discovery in the tactus-verify package.

Tactus discovers tasks and suites through the ``general.plugin_registry.plugins``
config section, which maps an importable package name to the directory containing
that package. Tactus then looks for ``<path>/<name>/tasks`` and
``<path>/<name>/suites`` and imports the corresponding modules.
"""

from pathlib import Path

PACKAGE_PATH = Path(__file__).resolve().parent
PLUGIN_NAME = PACKAGE_PATH.name
PLUGIN_PATH = PACKAGE_PATH.parent
TEMPLATES_PATH = PACKAGE_PATH / "templates"


def plugin_registry_modifs() -> dict:
    """Return config changes for Tactus task and suite discovery.

    Returns:
        dict: Modification for the ``general.plugin_registry`` config section.

    """
    return {
        "general": {
            "plugin_registry": {"plugins": {PLUGIN_NAME: str(PLUGIN_PATH)}}
        }
    }
