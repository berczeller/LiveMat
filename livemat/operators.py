# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 Tom Berczeller

import json
import os
from time import perf_counter
from collections import Counter

import bpy
from bpy.props import EnumProperty, IntProperty, StringProperty

from . import actions, refresh, registry, thumbs, watch
from .build import material as builder
from .build import tangents
from .core import naming, scanner

# Tried in order by Match Authoring View: a neutral tone map, then plain sRGB.
AUTHORING_TRANSFORMS = ("Khronos PBR Neutral", "Standard")
_SAVED_VIEW_KEYS = ("view_transform", "look", "exposure", "gamma", "use_curve_mapping")


def _viewport_shadings(context):
    """3D Viewport shading settings in this window, keyed by area index."""
    found = {}
    for index, area in enumerate(context.window.screen.areas if context.window else ()):
        if area.type == "VIEW_3D":
            found[str(index)] = area.spaces.active.shading
    return found


def plural(count, word):
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


class ScanError(Exception):
    pass


def sources(props):
    """(folder as typed, preset id) of every source: the main one, then the added ones."""
    return [(props.folder, props.preset)] + [(source.folder, source.preset) for source in props.sources]


def _same_folder(a, b):
    return os.path.normcase(os.path.normpath(a)) == os.path.normcase(os.path.normpath(b))


def source_jobs(props):
    """(absolute folder, preset) for each filled-in source, without repeats. Raises ScanError."""
    filled = [(raw, preset_id) for raw, preset_id in sources(props) if raw]
    if not filled:
        raise ScanError("Pick a folder with textures first")
    jobs = []
    for raw, preset_id in filled:
        folder = os.path.normpath(bpy.path.abspath(raw))
        if not os.path.isdir(folder):
            raise ScanError("Pick a folder with textures first" if len(filled) == 1 else f"Can't find the folder {raw}")
        preset = registry.get(preset_id)
        if preset is None:
            raise ScanError("Pick a preset first" if len(filled) == 1 else f"Pick a preset for {os.path.basename(folder) or folder}")
        if not any(_same_folder(folder, f) and preset.id == p.id for f, p in jobs):
            jobs.append((folder, preset))
    return jobs


def source_signature(props):
    """What the set list depends on, to tell when the sources changed since the last scan."""
    signature = []
    for raw, preset_id in sources(props):
        if raw:
            signature.append([os.path.normcase(os.path.normpath(bpy.path.abspath(raw))), preset_id])
    return json.dumps(signature)


def scan(props):
    """Scan every source folder with its preset and refresh the set list.

    Choices made on a previous scan (included, target material) are kept for
    sets found again in the same folder with the same preset, so scanning
    again is safe.
    """
    jobs = source_jobs(props)
    previous = {
        (os.path.normcase(item.folder or props.scanned_folder), item.preset or props.scanned_preset, item.key): (
            item.include,
            item.material,
        )
        for item in props.sets
    }
    by_key = materials_by_key()

    results = []
    props.sets.clear()
    for folder, preset in jobs:
        result = scanner.scan_folder(folder, preset, recursive=props.recursive)
        results.append(result)
        for texture_set in result.sets:
            item = props.sets.add()
            item.name = texture_set.name
            item.key = texture_set.key
            item.folder = folder
            item.preset = preset.id
            for slot_id, path in texture_set.files.items():
                entry = item.files.add()
                entry.slot = slot_id
                entry.path = path
                entry.udim = slot_id in texture_set.udim_slots
            item.duplicates = sum(len(paths) for paths in texture_set.duplicates.values())
            kept = previous.get((os.path.normcase(folder), preset.id, texture_set.key))
            if kept is not None:
                item.include, item.material = kept
            else:
                item.material = by_key.get(texture_set.key)

    bind_built_materials(props)
    props.ignored = sum(len(result.ignored) for result in results)
    props.unmatched = sum(len(result.unmatched) for result in results)
    props.scanned_folder = jobs[0][0]
    props.scanned_preset = jobs[0][1].id
    props.scanned_sources = source_signature(props)
    props.active_set = max(0, min(props.active_set, len(props.sets) - 1))
    return results


def materials_by_key():
    """Editable materials by matching key, preferring ones something uses.

    A LiveMat material matches by the key it was built from, so it's found even
    when it was renamed or built by a script; other materials match by name.
    """
    found = {}
    candidates = [m for m in bpy.data.materials if not m.is_grease_pencil and m.library is None]
    ordered = sorted(candidates, key=lambda m: (m.users == 0, m.name))
    for material in ordered:
        if material.get("livemat_key"):
            found.setdefault(material["livemat_key"], material)
    for material in ordered:
        found.setdefault(naming.asset_key(material.name), material)
    return found


def _norm(path):
    return os.path.normcase(os.path.normpath(path))


def _copy_set(props, item):
    """Another row for the same texture set, so a second material built from it can be listed."""
    new = props.sets.add()
    new.name, new.key, new.folder, new.preset = item.name, item.key, item.folder, item.preset
    new.duplicates = item.duplicates
    for entry in item.files:
        copy = new.files.add()
        copy.slot, copy.path, copy.udim = entry.slot, entry.path, entry.udim
    return new


def bind_built_materials(props):
    """Link LiveMat materials no row shows to the set whose texture files they use.

    Scripts may build materials under any name or key, and several from one set
    (with different tints, say). The files are the reliable link: each material
    goes to the set it shares the most files with, on a row of its own when that
    set already shows another material.
    """
    by_path = {}
    for index, item in enumerate(props.sets):
        for entry in item.files:
            by_path.setdefault(_norm(entry.path), []).append(index)
    listed = {item.material for item in props.sets if item.material is not None}
    for material in livemat_materials():
        if material in listed:
            continue
        files = [_norm(path) for path in builder.texture_set_from_material(material).files.values()]
        counts = Counter(index for path in files for index in by_path.get(path, ()))
        if not counts:
            continue
        item = props.sets[counts.most_common(1)[0][0]]
        if item.material is not None:
            item = _copy_set(props, item)
        item.material = material
        item.include = False  # already built, maybe from more than this set: Build All leaves it alone
        listed.add(material)


def foreign_textures(item):
    """How many of the row's material's textures aren't files of its set (a script mixed sets)."""
    if item.material is None:
        return 0
    own = {_norm(entry.path) for entry in item.files}
    paths = builder.texture_set_from_material(item.material).files.values()
    return sum(1 for path in paths if _norm(path) not in own)


# LiveMat materials already in the file


def livemat_materials():
    """Editable materials LiveMat built, Blend materials aside."""
    return [
        m
        for m in bpy.data.materials
        if m.library is None and not m.is_grease_pencil and not m.get("livemat_is_blend") and registry.get(m.get("livemat_preset", ""))
    ]


def material_source(material):
    """(folder, preset id) a LiveMat material came from, or None. Falls back to its textures' folder."""
    folder = builder.material_folder(material)
    if not folder:
        folders = [os.path.dirname(path) for path in builder.texture_set_from_material(material).files.values()]
        if not folders:
            return None
        try:
            folder = os.path.commonpath(folders)
        except ValueError:  # textures on different drives
            folder = folders[0]
    return os.path.normpath(folder), material["livemat_preset"]


def unlisted_materials(props):
    """LiveMat materials the Texture Sets list doesn't show."""
    listed = {item.material for item in props.sets if item.material is not None}
    return [m for m in livemat_materials() if m not in listed]


def add_material_sources(props):
    """Add the source folders of unlisted LiveMat materials. Returns how many sources were added."""
    known = [(os.path.normpath(bpy.path.abspath(folder)), preset) for folder, preset in sources(props) if folder]
    added = 0
    for material in unlisted_materials(props):
        source = material_source(material)
        if source is None or not os.path.isdir(source[0]):
            continue
        folder, preset_id = source
        if any(_same_folder(folder, f) and preset_id == p for f, p in known):
            continue
        if not props.folder:
            props.folder, props.preset = folder, preset_id
        else:
            new = props.sources.add()
            new.folder, new.preset = folder, preset_id
        known.append((folder, preset_id))
        added += 1
    return added


def list_scene_materials(props):
    """Add the sources of unlisted LiveMat materials and scan. Returns how many were listed.

    Sets found in the added folders that no material uses start unticked, so
    listing never queues new materials for Build All.
    """
    before = len(unlisted_materials(props))
    known = {(_norm(bpy.path.abspath(folder)), preset) for folder, preset in sources(props) if folder}
    add_material_sources(props)
    added = {(_norm(bpy.path.abspath(folder)), preset) for folder, preset in sources(props) if folder} - known
    scan(props)
    for item in props.sets:
        if item.material is None and (_norm(item.folder), item.preset) in added:
            item.include = False
    return before - len(unlisted_materials(props))


def rescan_for(props, index):
    """Scan again so files exported since the last scan are used, and return the set
    that was at `index` (found by name, since new sets can shift the list), or None."""
    if not 0 <= index < len(props.sets):
        scan(props)
        return None
    old = props.sets[index]
    wanted = (old.key, os.path.normcase(old.folder), old.preset)
    material = old.material
    scan(props)
    same = [item for item in props.sets if (item.key, os.path.normcase(item.folder), item.preset) == wanted]
    # Several rows can share a set (one per material built from it): keep the one picked.
    return next((item for item in same if item.material == material), same[0] if same else None)


def build_item(props, item, *, create, images=None):
    """Build one scanned set into its material. Returns the material, or None when skipped."""
    material = item.material
    if material is None:
        if not create:
            return None
        material = bpy.data.materials.new(item.name)
        item.material = material
    preset = registry.get(item.preset or props.scanned_preset)
    refresh.set_cleared(material, ())
    builder.build_material(
        material, item.texture_set(), preset, rebuild=props.rebuild, folder=item.folder or props.scanned_folder, images=images
    )
    material["livemat_recursive"] = props.recursive
    if tangents.per_vertex(material):
        tangents.update_users(material)
    return material


_livemat_material = actions.livemat_material


class LIVEMAT_OT_scan(bpy.types.Operator):
    bl_idname = "livemat.scan"
    bl_label = "Scan Folder"
    bl_description = "Find texture sets in the folder and match them to materials by name"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        props = context.scene.livemat
        try:
            scan(props)
        except ScanError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        matched = sum(1 for item in props.sets if item.material)
        self.report({"INFO"}, f"Found {plural(len(props.sets), 'texture set')}, {matched} match a material")
        return {"FINISHED"}


class _Batch:
    """Keep scripted calls synchronous. Large interactive jobs yield between items."""
    def invoke(self, context, event):
        self._interactive = True
        return self.execute(context)

    def start(self, context, items, work):
        self._wm = context.window_manager
        self._total = max(1, len(items))
        self._wm.progress_begin(0, self._total)
        self._items = iter(items)
        self._work = work
        self._done = 0
        self._timer = None
        if getattr(self, "_interactive", False) and len(items) >= 10 and context.window:
            self._timer = self._wm.event_timer_add(0.02, window=context.window)
            self._wm.modal_handler_add(self)
            context.workspace.status_text_set("LiveMat: Esc to stop after the current item")
            return {"RUNNING_MODAL"}
        try:
            for item in self._items:
                self.step(item)
        finally:
            self.cleanup(context)
        return self.finish()

    def step(self, item):
        self._work(item)
        self._done += 1
        self._wm.progress_update(self._done)
        if self._timer:
            bpy.context.workspace.status_text_set(f"LiveMat {self._done}/{self._total}   Esc to stop")

    def cleanup(self, context):
        if self._timer:
            self._wm.event_timer_remove(self._timer)
            self._timer = None
            context.workspace.status_text_set(None)
        self._wm.progress_end()
        self._work = None

    def cancel(self, context):
        self.cleanup(context)

    def modal(self, context, event):
        if event.type == "ESC":
            self.cleanup(context)
            self.report({"WARNING"}, f"Stopped after {self._done} items. Undo to revert completed work")
            return self.finish()
        if event.type == "TIMER":
            deadline = perf_counter() + 0.012
            try:
                while self._done < self._total:
                    self.step(next(self._items))
                    if perf_counter() >= deadline:
                        break
            except Exception:
                self.cleanup(context)
                raise
            if self._done == self._total:
                self.cleanup(context)
                return self.finish()
        return {"RUNNING_MODAL"}

    def begin_batch(self, props):
        self._started = perf_counter()
        self._diagnostics = props.diagnostics
        self._images = builder.ImageIndex() if getattr(self, "scope", "") not in {"FORCE", "MODIFIED"} else None

    def timing(self, extra=""):
        if self._diagnostics:
            elapsed = (perf_counter() - self._started) * 1000
            images = (f", {self._images.loaded} images loaded, {self._images.reused} reused"
                      if self._images else "")
            print(f"LiveMat {self.bl_label}: {elapsed:.1f} ms, {self._done} items{images}{extra}")


class LIVEMAT_OT_build(_Batch, bpy.types.Operator):
    bl_idname = "livemat.build"
    bl_label = "Build Materials"
    bl_description = "Build materials from the scanned texture sets"
    bl_options = {"REGISTER", "UNDO"}

    index: IntProperty(default=-1, options={"HIDDEN", "SKIP_SAVE"})

    def execute(self, context):
        props = context.scene.livemat
        self.begin_batch(props)
        # Always scan first: building from an old scan would drop maps exported since.
        try:
            item = rescan_for(props, self.index)
        except ScanError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}

        if self.index >= 0:
            if item is None:
                self.report({"ERROR"}, "That texture set is no longer in the folder")
                return {"CANCELLED"}
            items, create = [item], True
        else:
            items, create = [i for i in props.sets if i.include], props.create_missing

        self._built, self._failed = 0, []

        def work(item):
            try:
                if build_item(props, item, create=create, images=self._images):
                    self._built += 1
            except (RuntimeError, TypeError) as error:
                self._failed.append(f"{item.name}: {error}")

        return self.start(context, items, work)

    def finish(self):
        for message in self._failed:
            self.report({"WARNING"}, message)
        self.timing()
        self.report({"INFO"}, f"Built {plural(self._built, 'material')}")
        return {"FINISHED"} if self._built or not self._failed else {"CANCELLED"}


class LIVEMAT_OT_assign(bpy.types.Operator):
    bl_idname = "livemat.assign"
    bl_label = "Assign to Selected"
    bl_description = "Build this set's material and assign it to the selected objects"
    bl_options = {"REGISTER", "UNDO"}

    index: IntProperty(options={"HIDDEN", "SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        return any(hasattr(o.data, "materials") for o in context.selected_objects)

    def execute(self, context):
        props = context.scene.livemat
        try:
            item = rescan_for(props, self.index)
        except ScanError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        if item is None:
            self.report({"ERROR"}, "That texture set is no longer in the folder")
            return {"CANCELLED"}
        try:
            material = build_item(props, item, create=True)
        except (RuntimeError, TypeError) as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}

        count = 0
        for obj in context.selected_objects:
            if not hasattr(obj.data, "materials"):
                continue
            if obj.material_slots:
                obj.active_material = material
            else:
                obj.data.materials.append(material)
            count += 1
        self.report({"INFO"}, f"Assigned {material.name} to {plural(count, 'object')}")
        return {"FINISHED"}


class LIVEMAT_OT_load_slot(bpy.types.Operator):
    bl_idname = "livemat.load_slot"
    bl_label = "Load Texture"
    bl_description = "Pick the texture file for this slot"
    bl_options = {"REGISTER", "UNDO"}

    material: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    slot: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    filepath: StringProperty(subtype="FILE_PATH", options={"SKIP_SAVE"})
    filter_image: bpy.props.BoolProperty(default=True, options={"HIDDEN", "SKIP_SAVE"})
    filter_folder: bpy.props.BoolProperty(default=True, options={"HIDDEN", "SKIP_SAVE"})

    def invoke(self, context, _event):
        material, _preset = _livemat_material(self.material)
        if material is None:
            return {"CANCELLED"}
        current = builder.texture_set_from_material(material).files.get(self.slot)
        start = current or builder.material_folder(material) or ""
        if start:
            self.filepath = start if current else os.path.join(start, "")
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, _context):
        material, preset = _livemat_material(self.material)
        if material is None or preset is None or preset.slot(self.slot) is None:
            return {"CANCELLED"}
        path = bpy.path.abspath(self.filepath)
        if not os.path.isfile(path):
            self.report({"ERROR"}, "Pick an image file")
            return {"CANCELLED"}
        try:
            actions.assign_file(material, preset, self.slot, path)
        except (RuntimeError, TypeError) as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        return {"FINISHED"}


class LIVEMAT_OT_clear_slot(bpy.types.Operator):
    bl_idname = "livemat.clear_slot"
    bl_label = "Clear Texture"
    bl_description = "Remove this slot's texture; the slot falls back to its default value"
    bl_options = {"REGISTER", "UNDO"}

    material: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    slot: StringProperty(options={"HIDDEN", "SKIP_SAVE"})

    def execute(self, _context):
        material, preset = _livemat_material(self.material)
        if material is None or preset is None:
            return {"CANCELLED"}
        try:
            actions.assign_file(material, preset, self.slot, None)
        except (RuntimeError, TypeError) as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        return {"FINISHED"}


class LIVEMAT_OT_switch_preset(bpy.types.Operator):
    bl_idname = "livemat.switch_preset"
    bl_label = "Switch Preset"
    bl_description = "Rebuild this material with another preset, rescanning its folder"
    bl_options = {"REGISTER", "UNDO"}

    material: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    preset: EnumProperty(items=registry.enum_items, options={"SKIP_SAVE"})

    def execute(self, _context):
        material, _old = _livemat_material(self.material)
        preset = registry.get(self.preset)
        if material is None or preset is None:
            return {"CANCELLED"}
        folder = builder.material_folder(material)
        if not folder or not os.path.isdir(folder):
            self.report({"ERROR"}, f"{material.name} doesn't remember its texture folder. Build it from the LiveMat panel")
            return {"CANCELLED"}
        key = material.get("livemat_key") or naming.asset_key(material.name)
        result = scanner.scan_folder(folder, preset, recursive=material.get("livemat_recursive", True))
        texture_set = next((s for s in result.sets if s.key == key), None)
        if texture_set is None:
            self.report({"ERROR"}, f"No textures for {material.get('livemat_set', material.name)} follow {preset.name}")
            return {"CANCELLED"}
        refresh.set_cleared(material, ())
        try:
            actions.rebuild(material, preset, texture_set)
        except (RuntimeError, TypeError) as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        self.report({"INFO"}, f"{material.name} now uses {preset.name}")
        return {"FINISHED"}


class LIVEMAT_OT_refresh(_Batch, bpy.types.Operator):
    bl_idname = "livemat.refresh"
    bl_label = "Refresh"
    bl_description = "Update maps and reload changed files. Shared images update for all their users"
    bl_options = {"REGISTER", "UNDO"}

    scope: EnumProperty(items=[
        ("ALL", "Refresh All", "Look for new maps and reload changed files"),
        ("ACTIVE", "Active Material", "Refresh the active material or its Blend sources"),
        ("SELECTED", "Selected Objects", "Refresh materials on selected objects"),
        ("MODIFIED", "Modified Textures", "Reload changed files without scanning folders"),
        ("REBUILD", "Force Rebuild", "Rebuild LiveMat nodes and Blend materials"),
        ("FORCE", "Force Reload All", "Discard unsaved edits to all external LiveMat images"),
    ], options={"SKIP_SAVE"})

    def invoke(self, context, event):
        self._interactive = True
        if self.scope == "FORCE":
            return context.window_manager.invoke_confirm(
                self, event, title="Discard unsaved edits to all external LiveMat images?",
                confirm_text="Discard and Reload", icon="WARNING")
        return self.execute(context)

    def execute(self, context):
        if watch.busy():
            self.report({"WARNING"}, "Wait for rendering or baking to finish")
            return {"CANCELLED"}
        materials = refresh.livemat_materials()
        if self.scope in {"ACTIVE", "SELECTED"}:
            from .blend.live import blends_by_source

            targets = ({getattr(context.object, "active_material", None)} if self.scope == "ACTIVE"
                       else {slot.material for obj in context.selected_objects for slot in obj.material_slots})
            targets.update(source for source, users in blends_by_source().items() if targets.intersection(users))
            materials = [m for m in materials if m in targets]
        if not materials:
            self.report({"INFO"}, "No LiveMat materials in this scope")
            return {"CANCELLED"}
        self.begin_batch(context.scene.livemat)
        self._scans, self._updated, self._seen = {}, [], set()
        self._counts = Counter()
        self._no_tangents = set()
        if self.scope not in {"MODIFIED", "FORCE"}:
            actions.forget_folders()
        return self.start(context, materials, self.refresh_one)

    def refresh_one(self, material):
        if self.scope not in {"MODIFIED", "FORCE"}:
            try:
                rebuilt = refresh.update_material(
                    material, self._scans, self._images, force=self.scope == "REBUILD")
            except (RuntimeError, TypeError, OSError) as error:
                self.report({"WARNING"}, f"{material.name}: {error}")
                return
            if rebuilt:
                self._updated.append(material)
            if tangents.per_vertex(material):
                self._no_tangents.update(tangents.update_users(material))
        for image in refresh.livemat_images([material]):
            if image.session_uid in self._seen:
                continue
            self._seen.add(image.session_uid)
            result = refresh.reload_image(image, force=self.scope == "FORCE")
            watch.record(image, result)
            self._counts[result] += 1
            if result == "Reloaded":
                thumbs.forget([bpy.path.abspath(image.filepath)])

    def finish(self):
        from .blend import live

        if self.scope not in {"MODIFIED", "FORCE"}:
            live.check(self._updated, force=self.scope == "REBUILD" and self._done == self._total)
        refresh.redraw_all()
        self.timing(f", {len(self._scans)} folder scans, {dict(self._counts)}")
        for name in sorted(self._no_tangents):
            self.report({"WARNING"}, f"{name} has no UV map, so per-vertex tangents can't be computed for it")
        message = f"Reloaded {plural(self._counts['Reloaded'], 'texture')}, updated {len(self._updated)} materials"
        for state in ("Edited", "Missing", "Failed"):
            if self._counts[state]:
                message += f", {self._counts[state]} {state.lower()}"
        warning = any(self._counts[key] for key in ("Edited", "Missing", "Failed"))
        self.report({"WARNING" if warning else "INFO"}, message)
        return {"FINISHED"}


class LIVEMAT_OT_authoring_view(bpy.types.Operator):
    bl_idname = "livemat.authoring_view"
    bl_label = "Match Authoring View"
    bl_description = (
        "Use a neutral view transform with no look or exposure, and keep the preview lighting "
        "fixed in the world like a game engine. Click again to restore your settings"
    )
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        props = context.scene.livemat
        view = context.scene.view_settings
        if props.authoring_view:
            saved = json.loads(props.saved_view or "{}")
            for key in _SAVED_VIEW_KEYS:  # transform first: looks depend on it
                if key in saved:
                    try:
                        setattr(view, key, saved[key])
                    except (TypeError, ValueError):
                        pass  # the config no longer has that transform or look
            shadings = _viewport_shadings(context)
            for index, value in saved.get("world_space_lighting", {}).items():
                if index in shadings:
                    shadings[index].use_world_space_lighting = value
            props.authoring_view = False
            self.report({"INFO"}, "View settings restored")
            return {"FINISHED"}

        shadings = _viewport_shadings(context)
        saved = {key: getattr(view, key) for key in _SAVED_VIEW_KEYS}
        saved["world_space_lighting"] = {i: s.use_world_space_lighting for i, s in shadings.items()}
        props.saved_view = json.dumps(saved)
        # Engines light the world, not the camera: keep the preview HDRI still while orbiting.
        for shading in shadings.values():
            shading.use_world_space_lighting = True
        for name in AUTHORING_TRANSFORMS:
            try:
                view.view_transform = name
                break
            except TypeError:
                continue
        view.look = "None"
        view.exposure = 0.0
        view.gamma = 1.0
        view.use_curve_mapping = False
        props.authoring_view = True
        self.report({"INFO"}, f"View transform set to {view.view_transform}")
        return {"FINISHED"}


class LIVEMAT_OT_source_add(bpy.types.Operator):
    bl_idname = "livemat.source_add"
    bl_label = "Add Source"
    bl_description = "Add another folder and preset to scan together with this one"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        props = context.scene.livemat
        source = props.sources.add()
        source.preset = props.preset  # most folders share the first one's preset
        return {"FINISHED"}


class LIVEMAT_OT_source_pick(bpy.types.Operator):
    bl_idname = "livemat.source_pick"
    bl_label = "Pick Folder"
    bl_options = {"REGISTER", "UNDO"}

    index: IntProperty(default=-1, options={"HIDDEN", "SKIP_SAVE"})  # -1: the main source
    directory: StringProperty(subtype="DIR_PATH", options={"HIDDEN", "SKIP_SAVE"})

    @staticmethod
    def _owner(props, index):
        if index < 0:
            return props
        return props.sources[index] if index < len(props.sources) else None

    @classmethod
    def description(cls, context, properties):
        owner = cls._owner(context.scene.livemat, properties.index)
        folder = getattr(owner, "folder", "")
        if not folder:
            return "Pick the folder with the texture files"
        return f"{bpy.path.abspath(folder)}. Click to pick another folder"

    def invoke(self, context, _event):
        owner = self._owner(context.scene.livemat, self.index)
        if owner is not None and owner.folder:
            self.directory = bpy.path.abspath(owner.folder)
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        owner = self._owner(context.scene.livemat, self.index)
        if owner is None or not self.directory:
            return {"CANCELLED"}
        owner.folder = self.directory
        return {"FINISHED"}


class LIVEMAT_OT_source_remove(bpy.types.Operator):
    bl_idname = "livemat.source_remove"
    bl_label = "Remove Source"
    bl_description = "Stop scanning this folder. Its materials stay in the file"
    bl_options = {"REGISTER", "UNDO"}

    index: IntProperty(options={"HIDDEN", "SKIP_SAVE"})

    def execute(self, context):
        props = context.scene.livemat
        if not 0 <= self.index < len(props.sources):
            return {"CANCELLED"}
        props.sources.remove(self.index)
        return {"FINISHED"}


class LIVEMAT_OT_list_scene_materials(bpy.types.Operator):
    bl_idname = "livemat.list_scene_materials"
    bl_label = "List Them"
    bl_description = (
        "Add the folders of LiveMat materials in this file that the list doesn't show, "
        "like ones built by a script, and scan"
    )
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        props = context.scene.livemat
        try:
            listed = list_scene_materials(props)
        except ScanError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        left = len(unlisted_materials(props))
        message = f"Listed {plural(listed, 'material')}"
        if left:
            message += f". No texture set in their folders uses the textures of {plural(left, 'other material')}"
        self.report({"WARNING"} if left else {"INFO"}, message)
        return {"FINISHED"}


def _list_on_open():
    """On opening a file, list its LiveMat materials when nothing has been scanned yet."""
    scene = bpy.context.scene
    props = getattr(scene, "livemat", None) if scene else None
    if props is None or len(props.sets) or not livemat_materials():
        return None
    try:
        list_scene_materials(props)
    except ScanError:
        pass  # folders gone: the panel offers the button
    return None


@bpy.app.handlers.persistent
def _on_load(_filepath=None, *_args):
    if not bpy.app.timers.is_registered(_list_on_open):
        bpy.app.timers.register(_list_on_open, first_interval=0.1)


_classes = (
    LIVEMAT_OT_scan,
    LIVEMAT_OT_build,
    LIVEMAT_OT_assign,
    LIVEMAT_OT_load_slot,
    LIVEMAT_OT_clear_slot,
    LIVEMAT_OT_switch_preset,
    LIVEMAT_OT_refresh,
    LIVEMAT_OT_authoring_view,
    LIVEMAT_OT_source_add,
    LIVEMAT_OT_source_pick,
    LIVEMAT_OT_source_remove,
    LIVEMAT_OT_list_scene_materials,
)


def register():
    for cls in _classes:
        bpy.utils.register_class(cls)
    bpy.app.handlers.load_post.append(_on_load)
    if not bpy.app.background:
        _on_load()  # enabled with a file already open


def unregister():
    if _on_load in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load)
    if bpy.app.timers.is_registered(_list_on_open):
        bpy.app.timers.unregister(_list_on_open)
    for cls in reversed(_classes):
        bpy.utils.unregister_class(cls)
