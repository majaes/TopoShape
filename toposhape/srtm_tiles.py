# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ANABA MANGA
"""SRTM 1°×1° tile names and the index of the tiles that exist (no Qt, no network).

A tile is named after its south-west corner: ``N45E006`` covers latitude 45..46 and longitude 6..7."""

import math
import os
import re

INDEX_FILE = os.path.join(os.path.dirname(__file__), "data", "srtm_tiles.txt")
_NAME = re.compile(r"^([NS])(\d{2})([EW])(\d{3})$")
_index = None


def tile_name(lat, lon):
    """Name of the tile containing the point (lat, lon), in degrees."""
    south, west = int(math.floor(lat)), int(math.floor(lon))
    return "%s%02d%s%03d" % ("N" if south >= 0 else "S", abs(south), "E" if west >= 0 else "W", abs(west))


def parse_tile(name):
    """(south, west) integer corner of a tile name, or None when the name is not a tile name."""
    m = _NAME.match(name.strip().upper())
    if not m:
        return None
    south = int(m.group(2)) * (1 if m.group(1) == "N" else -1)
    west = int(m.group(4)) * (1 if m.group(3) == "E" else -1)
    if not -90 <= south < 90 or not -180 <= west < 180:
        return None
    return south, west


def tile_bounds(name):
    """(west, south, east, north) of a tile, in degrees."""
    south, west = parse_tile(name)
    return west, south, west + 1, south + 1


def load_index():
    """frozenset of the names of the tiles that exist (read once)."""
    global _index
    if _index is None:
        try:
            with open(INDEX_FILE, encoding="ascii") as f:
                _index = frozenset(line.strip() for line in f if line.strip() and not line.startswith("#"))
        except OSError:
            _index = frozenset()
    return _index


def exists(name):
    return name in load_index()


def tiles_in_bounds(west, south, east, north, only_existing=True):
    """Names of the tiles intersecting the box (degrees), sorted; tiles that do not exist are left out by default."""
    west, east = sorted((max(-180.0, west), min(180.0 - 1e-9, east)))
    south, north = sorted((max(-90.0, south), min(90.0 - 1e-9, north)))
    index = load_index()
    names = []
    for lat in range(int(math.floor(south)), int(math.floor(north)) + 1):
        for lon in range(int(math.floor(west)), int(math.floor(east)) + 1):
            name = tile_name(lat, lon)
            if not only_existing or name in index:
                names.append(name)
    return sorted(names)


def parse_place(text):
    """Reads what the user typed in the search box: ``lat, lon`` (decimal degrees) or a tile name.
    Returns (lat, lon) or None."""
    text = text.strip()
    tile = parse_tile(text)
    if tile:
        return tile[0] + 0.5, tile[1] + 0.5
    m = re.match(r"^\s*(-?\d+(?:[.,]\d+)?)\s*[,;\s]\s*(-?\d+(?:[.,]\d+)?)\s*$", text)
    if not m:
        return None
    lat, lon = (float(g.replace(",", ".")) for g in m.groups())
    if -90 <= lat <= 90 and -180 <= lon <= 180:
        return lat, lon
    return None
