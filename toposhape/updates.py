# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ANABA MANGA
"""Optional updates through the author's plugin repository (anbmng.com).

Nothing here runs unless the user ticks the box in the About tab. Ticking it adds the repository to the QGIS plugin
manager (Plugins > Manage and Install Plugins > Settings): QGIS itself then reports new versions. The plugin sends
no request of its own. A repository the user already had is never overwritten, and unticking only removes the
repository if the plugin was the one that added it. Same repository name as the author's other plugins, so they all
share a single entry.
"""

from qgis.core import QgsSettings

REPOSITORY_NAME = "ANB MNG"
REPOSITORY_URL = "https://anbmng.com/plugins.xml"
CHECK_KEY = "TopoShape/checkUpdates"
# Remembers that the plugin (not the user) added the repository
ADDED_BY_PLUGIN_KEY = "TopoShape/updateRepositoryAddedByPlugin"


def _group(name):
    return "app/plugin_repositories/{}".format(name)


def is_registered(name=REPOSITORY_NAME):
    return QgsSettings().contains(_group(name) + "/url")


def wants_updates():
    """True when the user ticked the box earlier and the repository is still declared."""
    return bool(QgsSettings().value(CHECK_KEY, False, type=bool)) and is_registered()


def set_wanted(checked):
    QgsSettings().setValue(CHECK_KEY, bool(checked))


def register_repository(name=REPOSITORY_NAME, url=REPOSITORY_URL):
    """Add the repository to QGIS. Returns True if it was added, False if one with that name already existed."""
    settings = QgsSettings()
    if settings.contains(_group(name) + "/url"):
        return False
    settings.setValue(_group(name) + "/url", url)
    settings.setValue(_group(name) + "/enabled", True)
    settings.setValue(_group(name) + "/authcfg", "")
    settings.setValue(ADDED_BY_PLUGIN_KEY + "/" + name, True)
    return True


def unregister_repository(name=REPOSITORY_NAME):
    """Remove the repository, only if the plugin added it. Returns True if it was removed."""
    settings = QgsSettings()
    if not settings.value(ADDED_BY_PLUGIN_KEY + "/" + name, False, type=bool):
        return False
    settings.remove(_group(name))
    settings.remove(ADDED_BY_PLUGIN_KEY + "/" + name)
    return True
