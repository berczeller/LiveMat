# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 Tom Berczeller

"""Keep Blend materials in step with their sources, as they're edited.

A Blend material copies its sources' nodes when it's built. Sources usually
sit on no mesh, so Blender's dependency graph never reports their changes:
instead a light timer fingerprints each source (textures, links, values) and
rebuilds the Blend materials whose sources changed. Edits from the inspector,
the node editor, scripts or undo all show up within a moment.
"""

import bpy

from .. import watch
from . import material

INTERVAL = 0.3  # seconds between checks

_prints = {}  # source session ID -> fingerprint last seen, session only


def _value(socket):
    value = getattr(socket, "default_value", None)
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    try:
        return tuple(round(v, 5) for v in value)
    except TypeError:
        return getattr(value, "name", None)  # an ID such as an object or image


def fingerprint(source):
    """What a Blend material copies from a source, as something cheap to compare."""
    tree = source.node_tree
    if tree is None:
        return None
    parts = [source.name, source.get("livemat_preset")]
    for node in tree.nodes:
        if node.get("livemat") not in material.SOURCE_TAGS:
            continue
        image = getattr(node, "image", None)
        group = getattr(node, "node_tree", None)
        parts.append((
            node.name,
            node.bl_idname,
            tuple(getattr(node, prop) for prop in material.COPY_PROPERTIES.get(node.bl_idname, ())),
            image.name if image else None,
            image.filepath if image else None,
            image.colorspace_settings.name if image else None,
            group.name if group else None,
            tuple(_value(s) for s in node.inputs),
        ))
    parts.append(tuple((l.from_node.name, l.from_socket.identifier, l.to_node.name, l.to_socket.identifier) for l in tree.links))
    return hash(tuple(parts))


def blends_by_source():
    """Source material -> the Blend materials built from it."""
    found = {}
    for blend in bpy.data.materials:
        if not blend.get(material.TAG) or blend.library is not None:
            continue
        setup = blend.livemat_blend_material
        for key in ("base", "layer_r", "layer_g", "layer_b"):
            source = getattr(setup, key)
            if source is not None:
                found.setdefault(source, []).append(blend)
    return found


def check(changed=(), *, force=False):
    """Update dependent blends once per batch, retrying failures on the next tick."""
    users = blends_by_source()
    changed = set(changed)
    current = {source.session_uid: fingerprint(source) for source in users}
    stale = {}
    for source, blends in users.items():
        uid = source.session_uid
        if force or source in changed or _prints.get(uid, current[uid]) != current[uid]:
            stale.update(dict.fromkeys(blends))
    groups = {}
    for blend in stale:
        material.build(blend, groups)
    _prints.clear()
    _prints.update(current)
    return list(stale)


def _tick():
    if watch.busy():
        return INTERVAL
    try:
        check()
    except Exception:  # a failing timer would stop updating for the rest of the session
        import traceback

        traceback.print_exc()
    return INTERVAL if _prints else 2.0


@bpy.app.handlers.persistent
def _on_load(*_args):
    _prints.clear()  # another file: start over instead of comparing with its namesakes


def register():
    _prints.clear()
    bpy.app.handlers.load_post.append(_on_load)
    if not bpy.app.timers.is_registered(_tick):
        bpy.app.timers.register(_tick, first_interval=INTERVAL, persistent=True)


def unregister():
    if _on_load in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load)
    if bpy.app.timers.is_registered(_tick):
        bpy.app.timers.unregister(_tick)
    _prints.clear()
