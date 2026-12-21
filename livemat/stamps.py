# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 Tom Berczeller

"""File stamps of loaded textures, to tell when the copy in memory is out of date.

Blender never re-reads an image by itself. Remembering each file's
modification time and size when LiveMat loads it lets the panel point out
textures that were exported again since.
"""

import os

import bpy

_loaded = {}  # session ID -> stamp of its file when the image was (re)loaded


def file_stamp(path):
    try:
        info = os.stat(path)
    except OSError:
        return None
    return (info.st_mtime_ns, info.st_size)


def image_stamp(image):
    """Modification time and size of the image's file, or of every tile for UDIMs."""
    path = bpy.path.abspath(image.filepath, library=image.library)
    if image.source == "TILED":
        return tuple(file_stamp(path.replace("<UDIM>", str(t.number))) for t in image.tiles)
    return file_stamp(path)


def remember(image, stamp=None):
    _loaded[image.session_uid] = image_stamp(image) if stamp is None else stamp


def inspect(image, *, baseline=False):
    """Read the file once and distinguish unknown images from unchanged files."""
    if image.is_dirty:
        return "Edited", None
    if image.packed_file:
        return "Packed", None
    if image.source not in {"FILE", "TILED"} or not image.filepath:
        return "Local", None
    stamp = image_stamp(image)
    uid = image.session_uid
    if baseline:
        _loaded.setdefault(uid, stamp)
    if stamp is None or (image.source == "TILED" and (not stamp or None in stamp)):
        return "Missing", stamp
    return ("Current" if _loaded.get(uid) == stamp else "Modified"), stamp


def forget_all():
    _loaded.clear()
