# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ANABA MANGA
"""Logging helper: writes to the QGIS message log (View > Panels > Log Messages > TopoShape).

Used instead of silent ``except: pass`` blocks, so that expected-but-useful failures (a locked temporary file, an
unreadable raster...) leave a trace without disturbing the user."""

import logging

from qgis.core import Qgis, QgsMessageLog

TAG = "TopoShape"
_LOG = logging.getLogger("toposhape")


def _level(name):
    try:
        return getattr(Qgis.MessageLevel, name)
    except AttributeError:
        return getattr(Qgis, name)


def info(message):
    _LOG.info(message)
    QgsMessageLog.logMessage(str(message), TAG, _level("Info"))


def warning(message):
    _LOG.warning(message)
    QgsMessageLog.logMessage(str(message), TAG, _level("Warning"))
