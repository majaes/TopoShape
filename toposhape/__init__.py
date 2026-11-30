# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ANABA MANGA
def classFactory(iface):
    from .plugin import TopoShapePlugin
    return TopoShapePlugin(iface)
