# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 Tom Berczeller

"""Where Blend keeps its data, and how it reads and writes it.

Everything lives on the mesh, so it's saved with the .blend and shared by
instances:
- the selected point or corner color attribute, retaining its storage format
- hidden RGB and alpha snapshots for the original colors and flattened edits
- one hidden float vector attribute per layer, (value, coverage, unused)
  per corner. Hidden attributes (dot names) aren't exported
- one hidden boolean attribute per saved selection

In Edit Mode, mesh attributes are stale and writes to them are lost when the
mode ends, so all access goes through bmesh there.

A layer exists while its attribute does. Edit Mode undo restores attributes
but not the layer list, so removing a layer only deletes its attribute and
keeps its settings: undoing the removal brings the attribute, and with it the
layer, back. Undoing an addition removes the attribute and hides the layer.
"""

import uuid
from contextlib import contextmanager

import bmesh
import bpy
import numpy as np

from . import composite

FINAL = "LiveMat Blend"
VIEW = "LiveMat View"  # temporary attribute for viewing one channel in grayscale
PAINT = "LiveMat Paint"  # temporary attribute the brushes paint into while a Paint layer is open
LAYER_PREFIX = ".lm_layer_"
SET_PREFIX = ".lm_set_"
CHANNELS = ("R", "G", "B", "A")


def new_uid():
    return uuid.uuid4().hex[:10]


def layer_attribute(uid):
    return LAYER_PREFIX + uid


def set_attribute(uid):
    return SET_PREFIX + uid


def layers_of(state, channel):
    """Layers of one channel, top first."""
    return getattr(state, f"layers_{channel.lower()}") if state is not None else ()


def all_layers(state):
    for channel in CHANNELS:
        yield from layers_of(state, channel)


def color_names(mesh):
    state = mesh.livemat_blend
    return [a.name for a in mesh.color_attributes if a.name not in (state.view_name, state.paint_name)]


def color_name(mesh):
    """Follow Blender's selection without treating a preview or paint buffer as a source."""
    state = mesh.livemat_blend
    name = mesh.color_attributes.active_color_name
    if state.painting:
        name = state.paint_target
    elif state.view_name and name == state.view_name:
        name = state.view_target
    names = color_names(mesh)
    return name if name in names else next(iter(names), "")


def editor_mode(mesh, fallback):
    """Honor an explicit choice on this mesh before the last scene-wide mode."""
    return mesh.livemat_blend.preferred_mode or ("VERTEX" if color_name(mesh) else fallback)


def stack_for(mesh, *, create=False):
    state = mesh.livemat_blend
    name = color_name(mesh)
    if name == FINAL:
        return state
    stack = state.stacks.get(name)
    if create and name and stack is None:
        stack = state.stacks.add()
        stack.name = name
    return stack


def temporary_name(mesh, label):
    name = label
    while name in mesh.attributes:
        name = f"{label}.{new_uid()}"
    return name


def is_point(mesh):
    attr = mesh.color_attributes.get(color_name(mesh))
    return attr is not None and attr.domain == "POINT"


def spread_points(acc, stored, changed):
    """A point color has one value shared by every incident face."""
    if len(changed) and is_point(acc.mesh):
        vertices = acc.vertices()
        source = np.full(len(acc.mesh.vertices) if not acc.mesh.is_editmode else len(acc.bm.verts), -1, dtype=np.int64)
        source[vertices[changed]] = changed
        indices = source[vertices]
        affected = indices >= 0
        stored[affected] = stored[indices[affected]]


class _ObjectAccess:
    """Per-corner data through mesh attributes and numpy (Object Mode)."""

    def __init__(self, mesh):
        self.mesh = mesh
        self.count = len(mesh.loops)

    def has_layer(self, name):
        return name in self.mesh.attributes

    def corners(self, polygons):
        """Corner indices of these polygons, in the order read_layer returns corners."""
        mesh = self.mesh
        result = []
        for index in polygons:
            polygon = mesh.polygons[index]
            result.extend(range(polygon.loop_start, polygon.loop_start + polygon.loop_total))
        return result

    def ensure_layer(self, name):
        if name not in self.mesh.attributes:
            self.mesh.attributes.new(name, "FLOAT_VECTOR", "CORNER")

    def read_layer(self, name):
        values = np.zeros(self.count * 3, dtype=np.float32)
        attribute = self.mesh.attributes.get(name)
        if attribute is not None:
            attribute.data.foreach_get("vector", values)
        return values.reshape(-1, 3)

    def write_layer(self, name, data):
        self.ensure_layer(name)
        self.mesh.attributes[name].data.foreach_set("vector", np.ascontiguousarray(data, dtype=np.float32).ravel())

    def remove_layer(self, name):
        attribute = self.mesh.attributes.get(name)
        if attribute is not None:
            self.mesh.attributes.remove(attribute)

    def vertices(self):
        indices = np.empty(self.count, dtype=np.int32)
        self.mesh.loops.foreach_get("vertex_index", indices)
        return indices

    def read_colors(self, name):
        attr = self.mesh.color_attributes[name]
        rgba = np.empty(len(attr.data) * 4, dtype=np.float32)
        attr.data.foreach_get("color_srgb" if attr.data_type == "BYTE_COLOR" else "color", rgba)
        rgba = rgba.reshape(-1, 4)
        return rgba[self.vertices()] if attr.domain == "POINT" else rgba

    def write_colors(self, name, rgba):
        attr = self.mesh.color_attributes.get(name)
        if attr is None:
            attr = self.mesh.color_attributes.new(name, "BYTE_COLOR", "CORNER")
        prop = "color_srgb" if attr.data_type == "BYTE_COLOR" else "color"
        if attr.domain == "POINT":
            # Keep loose vertices which have no corresponding corner.
            values = np.empty(len(attr.data) * 4, dtype=np.float32)
            attr.data.foreach_get(prop, values)
            values.reshape(-1, 4)[self.vertices()] = rgba
            rgba = values
        attr.data.foreach_set(prop, np.ascontiguousarray(rgba, dtype=np.float32).ravel())

    def finish(self):
        self.mesh.update()


class _EditAccess:
    """Per-corner data through bmesh (Edit Mode). Corners follow face order."""

    def __init__(self, mesh, bm):
        self.mesh = mesh
        self.bm = bm
        self._gather()

    def _gather(self):
        # Adding a layer reallocates corner data, which invalidates loop references, so
        # the list is rebuilt after every new layer.
        self.loops = [loop for face in self.bm.faces for loop in face.loops]
        self.count = len(self.loops)

    def has_layer(self, name):
        return self.bm.loops.layers.float_vector.get(name) is not None

    def corners(self, polygons):
        """Corner indices of these faces, in the order read_layer returns corners."""
        starts, start = [], 0
        for face in self.bm.faces:
            starts.append((start, len(face.loops)))
            start += len(face.loops)
        result = []
        for index in polygons:
            first, count = starts[index]
            result.extend(range(first, first + count))
        return result

    def ensure_layer(self, name):
        layers = self.bm.loops.layers.float_vector
        layer = layers.get(name)
        if layer is None:
            layer = layers.new(name)
            self._gather()
        return layer

    def read_layer(self, name):
        layer = self.bm.loops.layers.float_vector.get(name)
        if layer is None:
            return np.zeros((self.count, 3), dtype=np.float32)
        return np.array([loop[layer] for loop in self.loops], dtype=np.float32).reshape(-1, 3)

    def write_layer(self, name, data):
        layer = self.ensure_layer(name)
        for loop, row in zip(self.loops, data):
            loop[layer] = row

    def remove_layer(self, name):
        layer = self.bm.loops.layers.float_vector.get(name)
        if layer is not None:
            self.bm.loops.layers.float_vector.remove(layer)
            self._gather()

    def vertices(self):
        self.bm.verts.index_update()
        return np.fromiter((loop.vert.index for loop in self.loops), dtype=np.int32)

    def color_layer(self, name):
        attr = self.mesh.color_attributes.get(name)
        point = attr is not None and attr.domain == "POINT"
        layers = (self.bm.verts if point else self.bm.loops).layers
        colors = layers.float_color if attr and attr.data_type == "FLOAT_COLOR" else layers.color
        return colors, point

    def read_colors(self, name):
        colors, point = self.color_layer(name)
        layer = colors[name]
        return np.array([(loop.vert if point else loop)[layer] for loop in self.loops],
                        dtype=np.float32).reshape(-1, 4)

    def write_colors(self, name, rgba):
        colors, point = self.color_layer(name)
        layer = colors.get(name)
        if layer is None:
            layer = colors.new(name)
            self._gather()
        for loop, row in zip(self.loops, rgba):
            (loop.vert if point else loop)[layer] = row

    def finish(self):
        bmesh.update_edit_mesh(self.mesh, loop_triangles=False, destructive=False)


@contextmanager
def access(mesh, bm=None):
    """Read and write per-corner data whatever mode the mesh is in."""
    if mesh.is_editmode:
        acc = _EditAccess(mesh, bm or bmesh.from_edit_mesh(mesh))
    else:
        acc = _ObjectAccess(mesh)
    yield acc
    acc.finish()


def snapshot_keys(uid):
    return f".lm_rgb_{uid}", f".lm_alpha_{uid}"


def save_snapshot(acc, uid, rgba):
    rgb, alpha = snapshot_keys(uid)
    acc.write_layer(rgb, rgba[:, :3])
    values = np.zeros((acc.count, 3), dtype=np.float32)
    values[:, 0] = rgba[:, 3]
    acc.write_layer(alpha, values)


def snapshot(acc, uid):
    rgb, alpha = snapshot_keys(uid)
    if not acc.has_layer(rgb) or not acc.has_layer(alpha):
        return None
    return np.column_stack((acc.read_layer(rgb), acc.read_layer(alpha)[:, 0]))


def is_generated(mesh):
    state = mesh.livemat_blend
    if color_name(mesh) != FINAL or state.original:
        return False
    if state.created or state.is_property_set("base"):
        return True
    names = present(mesh)
    return any(is_live(layer, names) for layer in all_layers(state))


def prepare(mesh, bm=None):
    """Snapshot imported colors before the first edit, even for an FBX named LiveMat Blend."""
    if not color_name(mesh):
        composite_mesh(mesh, bm)
    stack = stack_for(mesh, create=True)
    if is_generated(mesh):
        return stack
    with access(mesh, bm) as acc:
        if not stack.original or not all(acc.has_layer(key) for key in snapshot_keys(stack.original)):
            uid = new_uid()
            save_snapshot(acc, uid, acc.read_colors(color_name(mesh)))
            stack.original = uid
    return stack


def reset_stack(mesh, flatten):
    """Collapse the visible result or roll back all edits to the selected color set."""
    stack = stack_for(mesh)
    if stack is None:
        return
    name = color_name(mesh)
    if is_generated(mesh):
        stack.created = True
    with access(mesh) as acc:
        if flatten:
            if not stack.flattened:
                stack.flattened = new_uid()
            save_snapshot(acc, stack.flattened, acc.read_colors(name))
        else:
            if stack.original:
                original = snapshot(acc, stack.original)
                if original is None:
                    raise ValueError("Original colors are missing")
                acc.write_colors(name, original)
            for uid in (stack.flattened, stack.original):
                if uid:
                    for key in snapshot_keys(uid):
                        acc.remove_layer(key)
            stack.flattened = stack.original = ""
        for layer in all_layers(stack):
            acc.remove_layer(layer_attribute(layer.uid))
    for channel in CHANNELS:
        layers_of(stack, channel).clear()
        setattr(stack, f"active_{channel.lower()}", 0)
    if not flatten and is_generated(mesh):
        composite_mesh(mesh)
    elif mesh.livemat_blend.view_channel:
        preview(mesh)


def preview(mesh):
    """Write only a disposable grayscale buffer, never the source."""
    state = mesh.livemat_blend
    target = color_name(mesh)
    if not target or not state.view_channel:
        return
    state.view_target = target
    if not state.view_name:
        state.view_name = temporary_name(mesh, VIEW)
    with access(mesh) as acc:
        column = acc.read_colors(target)[:, CHANNELS.index(state.view_channel)]
        gray = np.stack([column, column, column, np.ones_like(column)], axis=1)
        acc.write_colors(state.view_name, np.clip(gray, 0, 1))
    if not state.painting:
        make_active(mesh, state.view_name)


def composite_mesh(mesh, bm=None):
    state = mesh.livemat_blend
    target = color_name(mesh)
    if not target:
        if FINAL in mesh.attributes:
            raise ValueError("An attribute named LiveMat Blend already exists")
        state.created = True
        target = FINAL
    else:
        stack = stack_for(mesh)
        if stack is None or not (stack.original or stack.flattened or is_generated(mesh)):
            return
        if not mesh.is_editmode:
            prune(mesh)
    with access(mesh, bm) as acc:
        result = composite_rgba(state, acc)
        acc.write_colors(target, result)
    if state.view_channel:
        preview(mesh)
    else:
        make_active(mesh, state.paint_name if state.painting else target)


def composite_rgba(state, acc):
    """Use the imported RGBA values below the editable layers on each channel."""
    mesh = acc.mesh
    stack = stack_for(mesh) or state
    uid = stack.flattened or stack.original
    base = snapshot(acc, uid) if uid else None
    if base is None:
        if uid or stack != state:
            return acc.read_colors(color_name(mesh))
        base = np.broadcast_to(state.base, (acc.count, 4))
    result = np.empty((acc.count, 4), dtype=np.float32)
    for index, channel in enumerate(CHANNELS):
        layers = []
        for layer in layers_of(stack, channel):
            if not layer.visible or not acc.has_layer(layer_attribute(layer.uid)):
                continue
            if layer.kind == "GENERATOR" and not layer.baked:
                continue
            stored = acc.read_layer(layer_attribute(layer.uid))
            values, coverage = layer_values(layer, stored)
            layers.append((values, coverage, layer.opacity, layer.blend_mode))
        result[:, index] = composite.channel(base[:, index], layers, acc.count)
    return result


def layer_values(layer, stored):
    """(values, coverage) a layer contributes, from its stored (x, y, z) per corner.

    Fill: x is the value, y the coverage.
    Paint: x is the painted gray, used as coverage for the layer's value.
    Generator: z is the raw bake, remapped by Low/High and Invert.
    """
    if layer.kind == "PAINT":
        return np.full(len(stored), layer.paint_value, dtype=np.float32), stored[:, 0]
    if layer.kind == "GENERATOR":
        return composite.levels(stored[:, 2], layer.low, layer.high, layer.invert), np.ones(len(stored), dtype=np.float32)
    return stored[:, 0], stored[:, 1]


def present(mesh):
    """Names of the layer attributes the mesh has right now, in either mode."""
    if mesh.is_editmode:
        return {layer.name for layer in bmesh.from_edit_mesh(mesh).loops.layers.float_vector}
    return {a.name for a in mesh.attributes if a.name.startswith(LAYER_PREFIX)}


def is_live(layer, names):
    """True while the layer's data exists. `names` comes from present()."""
    return layer_attribute(layer.uid) in names


def live_indices(mesh, channel):
    """Indices of the channel's layers that exist, top first."""
    names = present(mesh)
    return [i for i, layer in enumerate(layers_of(stack_for(mesh), channel)) if is_live(layer, names)]


def active_layer(mesh, channel=None):
    """The active layer of a channel, or None when it has none (or the active one was undone)."""
    state = stack_for(mesh)
    if state is None:
        return None
    channel = channel or mesh.livemat_blend.channel
    layers = layers_of(state, channel)
    index = getattr(state, f"active_{channel.lower()}")
    if 0 <= index < len(layers) and is_live(layers[index], present(mesh)):
        return layers[index]
    return None


def prune(mesh):
    """Remove hidden layer and selection attributes nothing refers to any more.

    Edit Mode undo restores mesh data but not the layer and selection lists,
    so an undone removal can leave data behind. Only runs in Object Mode.
    Layers without data stay in the list: undo may still bring their data back.
    """
    state = mesh.livemat_blend
    wanted = {layer_attribute(layer.uid) for stack in (state, *state.stacks) for layer in all_layers(stack)}
    wanted |= {set_attribute(item.uid) for item in state.sets}
    for name in list(mesh.attributes.keys()):
        if name in wanted:
            continue
        attr = mesh.attributes[name]
        if ((name.startswith(LAYER_PREFIX) and attr.data_type == "FLOAT_VECTOR" and attr.domain == "CORNER")
                or (name.startswith(SET_PREFIX) and attr.data_type == "BOOLEAN")):
            mesh.attributes.remove(attr)


def make_active(mesh, name):
    """Switch the viewport color without changing export order or render settings."""
    colors = mesh.color_attributes
    try:
        attribute = colors.get(name)
        if attribute is None:
            return
        colors.active_color = attribute
    except (AttributeError, RuntimeError, TypeError):
        pass  # a layer bmesh just created isn't visible to the attribute API until Edit Mode ends


def ensure_layer(mesh, channel, name=None):
    """The active layer of `channel`, created when the channel has none."""
    state = stack_for(mesh)
    if state is None:
        return add_layer(mesh, channel, name)
    layers = layers_of(state, channel)
    index_name = f"active_{channel.lower()}"
    live = live_indices(mesh, channel)
    if not live:
        add_layer(mesh, channel, name or f"Layer {len(layers) + 1}")
        return layers[0]
    index = getattr(state, index_name)
    if index not in live:
        index = live[0]
        setattr(state, index_name, index)
    return layers[index]


def add_layer(mesh, channel, name=None, bm=None):
    """A new layer on top of `channel`. Returns it."""
    state = prepare(mesh, bm)
    layers = layers_of(state, channel)
    count = len(live_indices(mesh, channel))
    layer = layers.add()
    uid = layer.uid = new_uid()
    layer.name = name or f"Layer {count + 1}"
    # After the move `layer` points at another item: use the uid read before it.
    layers.move(len(layers) - 1, 0)  # top of the list is the top of the stack
    setattr(state, f"active_{channel.lower()}", 0)
    with access(mesh, bm) as acc:
        acc.ensure_layer(layer_attribute(uid))
    return layers[0]


def remove_layer(mesh, channel, index, bm=None):
    """Delete a layer's data. Its settings stay so undo can bring it back (see the module notes)."""
    state = stack_for(mesh)
    layers = layers_of(state, channel)
    if not 0 <= index < len(layers):
        return
    with access(mesh, bm) as acc:
        acc.remove_layer(layer_attribute(layers[index].uid))
    live = live_indices(mesh, channel)
    below = [i for i in live if i > index]
    above = [i for i in live if i < index]
    target = below[0] if below else above[-1] if above else 0
    setattr(state, f"active_{channel.lower()}", target)


def move_layer(mesh, channel, direction):
    """Move the active layer past its next live neighbour. Returns False when it's already at the end."""
    state = stack_for(mesh)
    if state is None:
        return False
    layers = layers_of(state, channel)
    key = f"active_{channel.lower()}"
    index = getattr(state, key)
    live = live_indices(mesh, channel)
    if index not in live:
        return False
    position = live.index(index)
    other = position - 1 if direction == "UP" else position + 1
    if not 0 <= other < len(live):
        return False
    target = live[other]
    layers.move(index, target)
    setattr(state, key, target)
    return True


def find_object(mesh):
    """An object using `mesh`, preferring the active one, for operators started from properties."""
    active = bpy.context.object
    if active is not None and active.data == mesh:
        return active
    return next((o for o in bpy.data.objects if o.data == mesh), None)
