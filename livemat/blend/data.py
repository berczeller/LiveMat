# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 Tom Berczeller

"""Where Blend keeps its data, and how it reads and writes it.

Everything lives on the mesh, so it's saved with the .blend and shared by
instances:
- the final mask, a byte color attribute on face corners named FINAL. It's
  the one exported to FBX, written as raw bytes, so 0.5 reaches the engine
  as 128/255 with Blender's default FBX settings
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
TEMPORARY = (VIEW, PAINT)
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
    return getattr(state, f"layers_{channel.lower()}")


def all_layers(state):
    for channel in CHANNELS:
        yield from layers_of(state, channel)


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

    def write_colors(self, name, rgba):
        attribute = self.mesh.color_attributes.get(name)
        if attribute is not None and (attribute.data_type != "BYTE_COLOR" or attribute.domain != "CORNER"):
            self.mesh.color_attributes.remove(attribute)
            attribute = None
        if attribute is None:
            attribute = self.mesh.color_attributes.new(name, "BYTE_COLOR", "CORNER")
        # color_srgb writes the byte as given: 0.5 is stored as 128.
        attribute.data.foreach_set("color_srgb", np.ascontiguousarray(rgba, dtype=np.float32).ravel())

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

    def write_colors(self, name, rgba):
        layers = self.bm.loops.layers.color
        layer = layers.get(name)
        if layer is None:
            layer = layers.new(name)
            self._gather()
        for loop, row in zip(self.loops, rgba):
            loop[layer] = row  # bmesh byte colors take the raw value, like color_srgb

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


def composite_mesh(mesh, bm=None):
    """Blend every channel's layers into FINAL (and VIEW when it's shown)."""
    state = mesh.livemat_blend
    if not mesh.is_editmode:
        prune(mesh)
    with access(mesh, bm) as acc:
        result = composite_rgba(state, acc)
        acc.write_colors(FINAL, result)
        if state.view_channel:
            column = result[:, CHANNELS.index(state.view_channel)]
            gray = np.stack([column, column, column, np.ones_like(column)], axis=1)
            acc.write_colors(VIEW, gray)
    # While painting, the brushes must keep painting into the Paint attribute.
    make_active(mesh, PAINT if state.painting else VIEW if state.view_channel else FINAL)


def composite_rgba(state, acc):
    """Every channel's layers blended, as an (corners, 4) array. `acc` comes from access()."""
    result = np.zeros((acc.count, 4), dtype=np.float32)
    for index, channel in enumerate(CHANNELS):
        stack = []
        for layer in layers_of(state, channel):
            if not layer.visible or not acc.has_layer(layer_attribute(layer.uid)):
                continue
            stored = acc.read_layer(layer_attribute(layer.uid))
            values, coverage = layer_values(layer, stored)
            stack.append((values, coverage, layer.opacity, layer.blend_mode))
        result[:, index] = composite.channel(state.base[index], stack, acc.count)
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
    return [i for i, layer in enumerate(layers_of(mesh.livemat_blend, channel)) if is_live(layer, names)]


def active_layer(mesh, channel=None):
    """The active layer of a channel, or None when it has none (or the active one was undone)."""
    state = mesh.livemat_blend
    channel = channel or state.channel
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
    wanted = {layer_attribute(layer.uid) for layer in all_layers(state)}
    wanted |= {set_attribute(item.uid) for item in state.sets}
    for attribute in [a for a in mesh.attributes if a.name.startswith((LAYER_PREFIX, SET_PREFIX))]:
        if attribute.name not in wanted:
            mesh.attributes.remove(attribute)


def make_active(mesh, name):
    """Show `name` in the viewport, and make it the exported (render) color."""
    colors = mesh.color_attributes
    try:
        attribute = colors.get(name)
        if attribute is None:
            return
        colors.active_color = attribute
        final = colors.get(FINAL)
        if final is not None:
            colors.render_color_index = list(colors).index(final)
    except (AttributeError, RuntimeError, TypeError):
        pass  # a layer bmesh just created isn't visible to the attribute API until Edit Mode ends


def ensure_layer(mesh, channel, name=None):
    """The active layer of `channel`, created when the channel has none."""
    state = mesh.livemat_blend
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
    state = mesh.livemat_blend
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
    state = mesh.livemat_blend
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
    state = mesh.livemat_blend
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
