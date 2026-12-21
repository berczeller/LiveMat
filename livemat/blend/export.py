# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 Tom Berczeller

"""Make sure engines read the Blend mask as the mesh's vertex colors.

Unity and Unreal read only the first color set in an FBX. Blender's FBX
exporter writes color attributes in mesh order unless Prioritize Active
Color is on, so the mask has to come first. With the default sRGB option it
writes each byte as stored, which is why masks are kept as raw bytes.
"""

import os
import tempfile

import bpy
import numpy as np

from . import data

_TRACKED = ("objects", "meshes", "materials", "images", "collections", "actions", "armatures", "node_groups")


def issues(mesh):
    target = data.color_name(mesh)
    if not target:
        return ["This mesh has no color attributes"]
    state = mesh.livemat_blend
    found = []
    if state.view_name:
        found.append("Channel view is on. Switch to Material view before export")
    if state.painting:
        found.append("Press Done to finish painting before export")
    first = data.color_names(mesh)[0]
    if first != target:
        found.append(f"{first} exports before {target}")
    return found


def can_move_first(mesh):
    colors = mesh.color_attributes
    target = data.color_name(mesh)
    state = mesh.livemat_blend
    return bool(target and not state.view_name and not state.painting and colors[0].name != target)


def move_first(mesh):
    """Move the selected set to the front while keeping the others in relative order."""
    if not can_move_first(mesh):
        return []
    colors = mesh.color_attributes
    target = data.color_name(mesh)
    default = colors.default_color_name
    order = data.color_names(mesh)
    moved = [name for name in order if name != target]
    for name in moved:
        attr = colors[name]
        kind, domain = attr.data_type, attr.domain
        values = np.empty(len(attr.data) * 4, dtype=np.float32)
        prop = "color_srgb" if kind == "BYTE_COLOR" else "color"
        attr.data.foreach_get(prop, values)
        colors.remove(attr)
        copy = colors.new(name, kind, domain)
        copy.data.foreach_set(prop, values)
    data.make_active(mesh, target)
    if default in colors:
        colors.default_color_name = default
    return moved


def _corners(mesh, attr):
    values = np.empty(len(attr.data) * 4, dtype=np.float32)
    attr.data.foreach_get("color_srgb", values)
    if attr.domain == "POINT":
        vertices = np.empty(len(mesh.loops), dtype=np.int32)
        mesh.loops.foreach_get("vertex_index", vertices)
        values = values.reshape(-1, 4)[vertices].ravel()
    return values


def round_trip(context, obj):
    """Export `obj` with the default FBX settings, import it back and compare the first color set.

    Returns (passed, message). Leaves the scene as it was.
    """
    mesh = obj.data
    target = data.color_name(mesh)
    if not target:
        return False, "This mesh has no Blend mask yet"
    # The export applies modifiers (Triangulate, Mirror, Bevel...), so compare with the evaluated mesh.
    evaluated = obj.evaluated_get(context.evaluated_depsgraph_get()).data
    final = evaluated.color_attributes.get(target)
    if final is None:
        return False, f"A modifier on {obj.name} removes the {target} attribute"
    expected = _corners(evaluated, final)

    view_layer = context.view_layer
    selected = [o for o in view_layer.objects if o.select_get()]
    active = view_layer.objects.active
    before = {name: set(getattr(bpy.data, name)) for name in _TRACKED}
    folder = tempfile.mkdtemp(prefix="livemat_")
    path = os.path.join(folder, "check.fbx")
    try:
        for other in selected:
            other.select_set(False)
        obj.select_set(True)
        view_layer.objects.active = obj
        bpy.ops.export_scene.fbx(filepath=path, use_selection=True)  # default options, as artists export
        bpy.ops.import_scene.fbx(filepath=path)
        imported = [o for o in bpy.data.objects if o not in before["objects"] and o.type == "MESH"]
        if not imported or not imported[0].data.color_attributes:
            return False, "The exported FBX has no vertex colors"
        first = imported[0].data.color_attributes[0]
        got = _corners(imported[0].data, first)
        name = first.name
    finally:
        for collection in reversed(_TRACKED):
            store = getattr(bpy.data, collection)
            for block in [b for b in store if b not in before[collection]]:
                store.remove(block)
        # Restore from the saved list: the view layer still lists the removed import for a moment.
        obj.select_set(obj in selected)
        for other in selected:
            other.select_set(True)
        view_layer.objects.active = active
        try:
            os.remove(path)
            os.rmdir(folder)
        except OSError:
            pass

    if name != target:
        return False, f"The engine would read {name}, not {target}"
    if not np.isfinite(expected).all() or np.any((expected < 0) | (expected > 1)):
        return False, "Float colors exceed the 0 to 1 range of this FBX check"
    # Compare per channel as byte histograms: the importer may number corners differently.
    for channel in range(4):
        a = np.bincount(np.rint(expected[channel::4] * 255).astype(int), minlength=256)
        b = np.bincount(np.rint(got[channel::4] * 255).astype(int), minlength=256)
        if not np.array_equal(a, b):
            return False, f"Channel {data.CHANNELS[channel]} changes on export"
    return True, f"{target} is first in the FBX and matches at 8-bit precision"
