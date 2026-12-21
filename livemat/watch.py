# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 Tom Berczeller

"""Poll LiveMat textures for changes on disk.

With Auto Reload on, changed textures reload by themselves. With it off,
the panel lists how many are out of date so Refresh can be pressed.
"""

import traceback

import bpy
from bpy.app.handlers import persistent

from . import refresh, stamps, thumbs

INTERVAL = 1.0  # seconds between checks

_pending = {}
_states = {}
_idle = 0


def status(image):
    if image.is_dirty:
        return "Edited"
    if image.packed_file:
        return "Packed"
    return _states.get(image.session_uid, "Checking")


def record(image, result):
    uid = image.session_uid
    _states[uid] = "Current" if result == "Reloaded" else result
    _pending.pop(uid, None)


def stale_count():
    return sum(state in {"Modified", "Failed"} for state in _states.values())


def clear_stale():
    _states.clear()
    _pending.clear()


def busy():
    for job in ("RENDER", "RENDER_PREVIEW", "OBJECT_BAKE", "COMPOSITE"):
        try:
            if bpy.app.is_job_running(job):
                return True
        except (TypeError, ValueError):  # job type not known to this Blender
            continue
    return False


def check(scene):
    """One polling pass. Returns the names of the images it reloaded."""
    if scene is None:
        return []
    states, pending = {}, {}
    ready = []
    auto = scene.livemat.auto_reload
    for image in refresh.livemat_images():
        uid = image.session_uid
        state, stamp = stamps.inspect(image, baseline=True)
        if state == "Modified" and auto:
            pending[uid] = stamp
            if _pending.get(uid) == stamp:
                ready.append(image)
        if state == "Modified" and _states.get(uid) == "Failed":
            state = "Failed"
        states[uid] = state

    # Wait for the whole export to settle before updating the viewport.
    loaded = []
    if ready and len(ready) == len(pending) and not busy():
        for image in ready:
            result = refresh.reload_image(image)
            uid = image.session_uid
            if result == "Reloaded":
                loaded.append(image.name)
                thumbs.forget([bpy.path.abspath(image.filepath)])
                result = "Current"
            states[uid] = result
        pending.clear()
    if states != _states or loaded:
        _states.clear()
        _states.update(states)
        refresh.redraw_all()
    _pending.clear()
    _pending.update(pending)
    return loaded


def _tick():
    global _idle
    try:
        scene = bpy.context.scene
        check(scene)
        _idle = 0 if _pending or (scene and scene.livemat.auto_reload) else min(4, _idle + 1)
    except Exception:
        traceback.print_exc()
    return INTERVAL + _idle


@persistent
def _forget(_dummy=None):
    # A newly opened file loads its images fresh from disk.
    stamps.forget_all()
    clear_stale()


def register():
    bpy.app.timers.register(_tick, first_interval=INTERVAL, persistent=True)
    bpy.app.handlers.load_post.append(_forget)


def unregister():
    if bpy.app.timers.is_registered(_tick):
        bpy.app.timers.unregister(_tick)
    if _forget in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_forget)
    _forget()
