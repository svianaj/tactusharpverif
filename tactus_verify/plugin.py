"""Tactus plug-in registration for the tactus-verify package.

tactus discovers tasks and suites through the
``general.plugin_registry.plugins`` config section, which maps a plug-in name
to the directory *containing* the plug-in package: tactus then looks for
``<path>/<name>/tasks`` and ``<path>/<name>/suites`` and imports modules as
``<name>.tasks.*`` / ``<name>.suites.*``. The plug-in name therefore has to be
the importable package name.
"""

from pathlib import Path

PACKAGE_PATH = Path(__file__).resolve().parent
PLUGIN_NAME = PACKAGE_PATH.name
PLUGIN_PATH = PACKAGE_PATH.parent
TEMPLATES_PATH = PACKAGE_PATH / "templates"


def plugin_registry_modifs() -> dict:
    """Return the config modifs registering this package as a tactus plug-in.

    Returns:
        dict: Modification for the ``general.plugin_registry`` config section.

    """
    return {
        "general": {
            "plugin_registry": {"plugins": {PLUGIN_NAME: str(PLUGIN_PATH)}}
        }
    }
