# -*- coding: utf-8 -*-
def classFactory(iface):
    from .plugin import TopoShapePlugin
    return TopoShapePlugin(iface)
