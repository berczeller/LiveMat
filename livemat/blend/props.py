# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 Tom Berczeller

import bpy
from bpy.props import (
    BoolProperty,
    CollectionProperty,
    EnumProperty,
    FloatProperty,
    FloatVectorProperty,
    IntProperty,
    PointerProperty,
    StringProperty,
)

from .. import icons
from . import brush, composite, data

BLEND_MODES = [
    ("VERTEX", "Vertex Colors", "Inspect and edit mesh color attributes", "VPAINT_HLT", 0),
    ("TEXTURE", "Mask Blend", "Blend by a packed RGBA mask texture on the UVs: R, G, B pick the layers, A is ambient occlusion", "TPAINT_HLT", 1),
]


_channel_items = []  # kept alive: Blender doesn't copy enum item strings


def _channels(_self, _context):
    tips = dict(R="Red", G="Green", B="Blue", A="Alpha")
    _channel_items[:] = [
        (key, key, tips[key], icons.get(f"channel_{key.lower()}"), number)
        for number, key in enumerate(data.CHANNELS)
    ]
    return _channel_items


_export_items = []


def _export_presets():
    from . import texture

    _export_items[:] = list(texture.EXPORT_PRESETS)
    return _export_items


def _recomposite(self, _context):
    mesh = self.id_data
    if isinstance(mesh, bpy.types.Mesh) and data.color_name(mesh):
        stack = data.stack_for(mesh)
        if stack is not None and (self == stack or any(layer == self for layer in data.all_layers(stack))):
            data.composite_mesh(mesh)


def _channel_changed(self, context):
    if self.view_channel:
        self.view_channel = self.channel
        data.preview(self.id_data)


LAYER_KINDS = (
    ("FILL", "Fill", "Values written on selections with Set, Randomize or the Polygon Fill tool", "SNAP_FACE", 0),
    ("PAINT", "Paint", "Painted with Blender's vertex paint brushes: white applies the layer's value", "BRUSH_DATA", 1),
    ("GENERATOR", "Generator", "Baked from the shape: ambient occlusion, thickness, curvature or edges", "MOD_SMOOTH", 2),
)

GENERATORS = (
    ("AO", "Ambient Occlusion", "Darker where the surface is hidden from the sky, like in crevices", "SHADING_RENDERED", 0),
    ("THICKNESS", "Thickness", "Darker where the object is thin", "MOD_SOLIDIFY", 1),
    ("CURVATURE", "Curvature", "Bright on bumps and edges, dark in dents, from Cycles' pointiness", "SPHERECURVE", 2),
    ("EDGES", "Edge Wear", "Bright on convex edges, from the angle between faces. No Cycles needed", "MOD_BEVEL", 3),
)


class LiveMatBlendLayer(bpy.types.PropertyGroup):
    # `name` comes from PropertyGroup.
    uid: StringProperty()
    kind: EnumProperty(name="Kind", items=LAYER_KINDS, default="FILL")
    visible: BoolProperty(name="Visible", default=True, update=_recomposite)
    opacity: FloatProperty(name="Opacity", default=1.0, min=0.0, max=1.0, subtype="FACTOR", update=_recomposite)
    blend_mode: EnumProperty(name="Blend", items=composite.BLEND_MODES, default="NORMAL", update=_recomposite)
    # Paint layers
    paint_value: FloatProperty(
        name="Value", default=1.0, min=0.0, max=1.0, subtype="FACTOR",
        description="Value the layer applies where you paint white", update=_recomposite,
    )
    # Generator layers
    generator: EnumProperty(name="Generator", items=GENERATORS, default="AO")
    distance: FloatProperty(
        name="Distance", default=0.5, min=0.001, soft_max=10.0, subtype="DISTANCE",
        description="How far occlusion is looked for (AO and Thickness)",
    )
    samples: IntProperty(name="Samples", default=32, min=1, max=1024, description="Cycles samples for the bake")
    only_local: BoolProperty(name="Only This Object", default=False, description="Ignore other objects when baking AO")
    edge_kind: EnumProperty(
        name="Edges",
        items=[("CONVEX", "Convex", "Ridges"), ("CONCAVE", "Concave", "Valleys"), ("BOTH", "Both", "Ridges and valleys")],
        default="CONVEX",
    )
    low: FloatProperty(
        name="Low", default=0.0, min=0.0, max=1.0, subtype="FACTOR",
        description="Baked values at or below this become 0", update=_recomposite,
    )
    high: FloatProperty(
        name="High", default=1.0, min=0.0, max=1.0, subtype="FACTOR",
        description="Baked values at or above this become 1", update=_recomposite,
    )
    invert: BoolProperty(name="Invert", default=False, update=_recomposite)
    baked: BoolProperty()


class LiveMatSelectionSet(bpy.types.PropertyGroup):
    uid: StringProperty()
    domain: EnumProperty(
        items=[("VERT", "Vertices", "", "VERTEXSEL", 0), ("EDGE", "Edges", "", "EDGESEL", 1), ("FACE", "Faces", "", "FACESEL", 2)]
    )
    count: IntProperty()
    pick: BoolProperty(name="Combine", description="Include this set when combining sets")


def _set_clicked(self, context):
    # Clicking a saved selection selects it again, as asked: no extra button needed.
    if self.id_data.is_editmode and 0 <= self.active_set < len(self.sets):
        from . import selection

        selection.restore(self.id_data, self.sets[self.active_set], extend=False)


class LiveMatColorStack(bpy.types.PropertyGroup):
    original: StringProperty()
    flattened: StringProperty()
    layers_r: CollectionProperty(type=LiveMatBlendLayer)
    layers_g: CollectionProperty(type=LiveMatBlendLayer)
    layers_b: CollectionProperty(type=LiveMatBlendLayer)
    layers_a: CollectionProperty(type=LiveMatBlendLayer)
    active_r: IntProperty()
    active_g: IntProperty()
    active_b: IntProperty()
    active_a: IntProperty()


class LiveMatBlendMesh(bpy.types.PropertyGroup):
    # Keep the original fields for LiveMat Blend stacks saved by earlier versions.
    stacks: CollectionProperty(type=LiveMatColorStack)
    original: StringProperty()
    flattened: StringProperty()
    created: BoolProperty()
    preferred_mode: StringProperty()
    view_name: StringProperty()
    paint_name: StringProperty()
    view_target: StringProperty()
    paint_target: StringProperty()
    channel: EnumProperty(name="Channel", items=_channels, default=0, update=_channel_changed)
    painting: StringProperty()  # uid of the Paint layer being painted, empty otherwise
    view_channel: StringProperty()  # the channel shown in grayscale, empty when not isolating
    base: FloatVectorProperty(
        name="Base",
        size=4,
        min=0.0,
        max=1.0,
        default=(0.0, 0.0, 0.0, 1.0),  # A is AO: unoccluded until a layer says otherwise
        description="Value of each channel where no layer covers it",
        update=_recomposite,
    )
    layers_r: CollectionProperty(type=LiveMatBlendLayer)
    layers_g: CollectionProperty(type=LiveMatBlendLayer)
    layers_b: CollectionProperty(type=LiveMatBlendLayer)
    layers_a: CollectionProperty(type=LiveMatBlendLayer)
    active_r: IntProperty()
    active_g: IntProperty()
    active_b: IntProperty()
    active_a: IntProperty()
    sets: CollectionProperty(type=LiveMatSelectionSet)
    active_set: IntProperty(update=_set_clicked)


class LiveMatBlendTool(bpy.types.PropertyGroup):
    """Tool settings, shared by every mesh in the scene."""

    value: FloatProperty(name="Value", default=1.0, min=0.0, max=1.0, subtype="FACTOR", description="Value written by Set")
    random_min: FloatProperty(name="Min", default=0.0, min=0.0, max=1.0)
    random_max: FloatProperty(name="Max", default=1.0, min=0.0, max=1.0)
    random_per: EnumProperty(
        name="Per",
        items=[
            ("VERTEX", "Vertex", "One random value per vertex", "VERTEXSEL", 0),
            ("POLYGON", "Polygon", "One random value per polygon", "FACESEL", 1),
            ("ELEMENT", "Element", "One random value per connected piece", "MESH_CUBE", 2),
            ("EDGE", "Edge", "One random value per selected edge, averaged where edges meet (Edge select mode)", "EDGESEL", 3),
        ],
        default="VERTEX",
    )
    use_seed: BoolProperty(name="Fixed Seed", description="Give the same random values every time")
    seed: IntProperty(name="Seed", default=12345, min=0)
    smooth: BoolProperty(
        name="Smooth Polygons",
        default=True,
        description=(
            "On: polygon selections color their whole vertices, so values fade into neighbors, and per "
            "Polygon values are averaged at shared vertices. Off: hard border and flat value per polygon"
        ),
    )
    angle_kind: EnumProperty(
        name="Edges",
        items=[
            ("CONVEX", "Convex", "Ridges: edges that stick out, like the outside of a box"),
            ("CONCAVE", "Concave", "Valleys: inside corners, like where a wall meets the floor"),
            ("BOTH", "Both", "Convex and concave edges"),
        ],
        default="CONVEX",
    )
    angle_min: FloatProperty(name="Min", default=0.523599, min=0.0, max=3.141593, subtype="ANGLE", description="Smallest bend angle (0 = flat)")
    angle_max: FloatProperty(name="Max", default=3.141593, min=0.0, max=3.141593, subtype="ANGLE", description="Largest bend angle")
    angle_open: BoolProperty(name="Open Edges", description="Also select border edges, which have one face and no angle")
    fill_mode: EnumProperty(
        name="Fill By",
        items=[
            ("POLYGON", "Polygon", "Fill the polygons you click or drag over", "FACESEL", 0),
            ("MESH", "Mesh", "Fill every polygon connected to them", "MESH_CUBE", 1),
            ("UV_ISLAND", "UV Island", "Fill their whole UV islands", "UV", 2),
        ],
        default="POLYGON",
    )
    hit_test: EnumProperty(
        name="Hit Test",
        items=[
            ("INTERSECT", "Intersect", "A rectangle fills polygons it touches"),
            ("CENTER", "Center", "A rectangle fills polygons whose center is inside it"),
        ],
        default="INTERSECT",
    )
    visible_only: BoolProperty(name="Visible Only", default=True, description="A rectangle skips polygons hidden behind others")
    mode: EnumProperty(name="Blend Mode", items=BLEND_MODES, default="VERTEX", description="Blend mode for new Blend materials")
    brush_mode: EnumProperty(
        name="Brush",
        items=[
            ("PAINT", "Paint", "Paint the channel in: white", "BRUSH_DATA", 0),
            ("ERASE", "Erase", "Paint the channel out: black. Ctrl swaps while painting", "X", 1),
        ],
        default="PAINT",
        update=brush.settings_changed,
    )
    brush_size: IntProperty(
        name="Size", default=60, min=1, max=2000, subtype="PIXEL", update=brush.settings_changed,
        description="Brush radius on screen",
    )
    brush_opacity: FloatProperty(
        name="Opacity", default=1.0, min=0.0, max=1.0, subtype="FACTOR", update=brush.settings_changed,
        description="Most a stroke can add, however often it passes over the same spot",
    )
    brush_hardness: FloatProperty(
        name="Hardness", default=0.8, min=0.0, max=1.0, subtype="FACTOR", update=brush.settings_changed,
        description="How much of the tip paints at full strength before it softens toward the edge",
    )
    brush_tip: EnumProperty(
        name="Tip",
        items=[
            ("ROUND", "Round", "A round tip, like Painter's default brush", "MESH_CIRCLE", 0),
            ("SQUARE", "Square", "A square tip", "MESH_PLANE", 1),
            ("IMAGE", "Image", "Your own alpha: an image whose brightness is the tip shape", "IMAGE_DATA", 2),
        ],
        default="ROUND",
        update=brush.settings_changed,
    )
    brush_alpha: PointerProperty(
        type=bpy.types.Image, name="Alpha", update=brush.settings_changed,
        description="Image used as the tip: white paints, black doesn't, like a Painter alpha",
    )
    export_preset: EnumProperty(name="Layout", items=lambda self, context: _export_presets(), default=0)
    export_format: EnumProperty(
        name="Format", items=[("PNG", "PNG", "8-bit PNG"), ("TARGA", "TGA", "8-bit TGA")], default="PNG"
    )
    export_folder: StringProperty(name="Folder", subtype="DIR_PATH", description="Where mask textures are saved")
    combine: EnumProperty(
        name="Combine",
        items=[
            ("UNION", "Union", "Everything in any picked set"),
            ("INTERSECT", "Intersect", "Only what every picked set shares"),
            ("DIFFERENCE", "Subtract", "The first picked set minus the others"),
        ],
        default="UNION",
    )


def _rebuild_material(self, _context):
    from . import material

    if self.id_data.get(material.TAG):
        material.build(self.id_data)


def _source_poll(_self, candidate):
    from . import material

    return material.is_source(candidate)


def _source(name, description):
    return PointerProperty(type=bpy.types.Material, name=name, description=description, poll=_source_poll, update=_rebuild_material)




def _factor(channel):
    return FloatProperty(
        name="Factor", default=0.5, min=0.0, max=1.0, subtype="FACTOR", update=_rebuild_material,
        description=f"How much the {channel} layer's height map moves its edge (0: the mask alone decides)",
    )


def _falloff(channel):
    return FloatProperty(
        name="Falloff", default=0.2, min=0.01, max=1.0, subtype="FACTOR", update=_rebuild_material,
        description=f"How soft the edge of the {channel} layer is",
    )


# Rust's Standard Blend 4-Way ranges and defaults, so values copied from a Unity inspector fit.
def _rust_factor(channel):
    return FloatProperty(
        name="Factor", default=8.0, min=0.0, max=16.0, update=_rebuild_material,
        description=f"Rust's Blend Factor for the {channel} layer: higher lets lower mask and height values show it",
    )


def _rust_falloff(channel):
    return FloatProperty(
        name="Falloff", default=1.0, min=0.001, max=128.0, update=_rebuild_material,
        description=f"Rust's Blend Falloff for the {channel} layer: higher gives a harder edge",
    )


HEIGHT_CURVES = [
    ("LIVEMAT", "LiveMat", "Mask and height add up: where the mask is 1 the layer always shows", 0),
    (
        "RUST", "Rust 4-Way",
        "Rust's Standard Blend 4-Way: saturate(pow(mask × height × (1 + Factor), Falloff)). "
        "A fully painted layer still only shows where its height map is bright enough",
        1,
    ),
]


class LiveMatBlendMaterial(bpy.types.PropertyGroup):
    """A Blend material: Base, then R, G and B layers on top, with A as ambient occlusion."""

    base: _source("Base", "Always on, underneath the layers")
    layer_r: _source("R", "Shown where the red channel is high")
    layer_g: _source("G", "Shown where the green channel is high, over R")
    layer_b: _source("B", "Shown where the blue channel is high, over R and G")
    factor_r: _factor("R")
    factor_g: _factor("G")
    factor_b: _factor("B")
    falloff_r: _falloff("R")
    falloff_g: _falloff("G")
    falloff_b: _falloff("B")
    use_height: BoolProperty(
        name="Height Blend", default=True, update=_rebuild_material,
        description="Use each layer's height map to shape where it comes in. Off: plain linear blend by the mask",
    )
    height_curve: EnumProperty(name="Curve", items=HEIGHT_CURVES, default="LIVEMAT", update=_rebuild_material)
    rust_factor_r: _rust_factor("R")
    rust_factor_g: _rust_factor("G")
    rust_factor_b: _rust_factor("B")
    rust_falloff_r: _rust_falloff("R")
    rust_falloff_g: _rust_falloff("G")
    rust_falloff_b: _rust_falloff("B")
    rust_height_srgb: BoolProperty(
        name="Height Is sRGB", default=True, update=_rebuild_material,
        description=(
            "Decode the height maps from sRGB first, as Unity does for masks imported with sRGB on, "
            "which is how Rust's blend masks usually are"
        ),
    )
    ao_strength: FloatProperty(
        name="AO", default=1.0, min=0.0, max=1.0, subtype="FACTOR", update=_rebuild_material,
        description="How much the alpha channel's ambient occlusion darkens the result",
    )
    vertex_attribute: StringProperty(name="Color Attribute", default=data.FINAL, update=_rebuild_material)
    vertex_float: BoolProperty(name="Linear Float", update=_rebuild_material)
    mask_source: EnumProperty(name="Blend Mode", items=BLEND_MODES, default="VERTEX", update=_rebuild_material)
    mask_image: PointerProperty(
        type=bpy.types.Image, name="Packed Mask", update=_rebuild_material,
        description="RGBA mask texture: R, G, B layer masks, A ambient occlusion. Import with sRGB off",
    )
    macro_normal: PointerProperty(
        type=bpy.types.Image, name="Macro Normal", update=_rebuild_material,
        description="Baked normal map on the same UVs as the mask, combined with the layers' tiling normals",
    )
    uv_map: StringProperty(name="UV Map", update=_rebuild_material, description="UV map of the mask and macro normal. Empty: the render UV map")
    resolution: EnumProperty(
        name="Resolution",
        items=[(str(s), f"{s} px", f"{s} by {s} pixels") for s in (512, 1024, 2048, 4096)],
        default="2048",
        description="Size of a new packed mask",
    )
    painting: StringProperty()  # channel being painted in Texture Paint, empty otherwise


_classes = (LiveMatBlendLayer, LiveMatSelectionSet, LiveMatColorStack, LiveMatBlendMesh, LiveMatBlendTool, LiveMatBlendMaterial)


def register():
    for cls in _classes:
        bpy.utils.register_class(cls)
    bpy.types.Mesh.livemat_blend = PointerProperty(type=LiveMatBlendMesh)
    bpy.types.Scene.livemat_blend_tool = PointerProperty(type=LiveMatBlendTool)
    bpy.types.Material.livemat_blend_material = PointerProperty(type=LiveMatBlendMaterial)


def unregister():
    del bpy.types.Material.livemat_blend_material
    del bpy.types.Scene.livemat_blend_tool
    del bpy.types.Mesh.livemat_blend
    for cls in reversed(_classes):
        bpy.utils.unregister_class(cls)
