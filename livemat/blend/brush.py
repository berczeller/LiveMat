# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 Tom Berczeller

"""The LiveMat brush: Blender's own Vertex Paint and Texture Paint brushes, set up like Painter's.

Both Blend modes paint a grayscale value (white applies, black removes), so
Paint and Erase only swap the brush colors; Ctrl still inverts while painting.
Size, opacity, hardness and the tip live on the Blend tool settings and are
copied onto one LiveMat brush per paint mode, which is a local brush asset so
it can be made active. Hardness shapes the falloff curve; Square and Image tips
are a brush texture whose brightness is the tip shape, like a Painter alpha.
"""

import bpy
import numpy as np

NAMES = {"VERTEX_PAINT": "LiveMat Brush (Vertex)", "TEXTURE_PAINT": "LiveMat Brush (Mask)"}
SETTINGS = {"VERTEX_PAINT": "vertex_paint", "TEXTURE_PAINT": "image_paint"}
CONTEXT_MODES = {"PAINT_VERTEX": "VERTEX_PAINT", "PAINT_TEXTURE": "TEXTURE_PAINT"}
TIP = "LiveMat Brush Tip"
TIP_SIZE = 256


def ensure(mode):
    """The LiveMat brush for a paint mode ("VERTEX_PAINT" or "TEXTURE_PAINT"), created when missing."""
    name = NAMES[mode]
    brush = bpy.data.brushes.get(name)
    if brush is None or brush.library is not None:
        brush = bpy.data.brushes.new(name, mode=mode)
    if brush.asset_data is None:
        brush.asset_mark()  # Blender only activates brushes through the asset system
    return brush


def set_hardness(brush, hardness):
    """Full strength out to `hardness` of the radius, then a smooth falloff to the edge, like Painter.

    The curve runs from the center (x = 0) to the edge (x = 1), measured in a real stroke.
    """
    if hardness >= 0.995:
        brush.curve_distance_falloff_preset = "CONSTANT"
        return
    brush.curve_distance_falloff_preset = "CUSTOM"
    mapping = brush.curve_distance_falloff
    points = mapping.curves[0].points
    while len(points) > 2:
        points.remove(points[len(points) - 1])
    points[0].location = (0.0, 1.0)
    points[1].location = (1.0, 0.0)
    if hardness > 0.005:
        points.new(hardness, 1.0)
    for point in points:
        point.handle_type = "AUTO"
    mapping.update()


def tip_pixels(tip, hardness, image=None, size=TIP_SIZE):
    """The tip texture as a (size, size, 4) array: brightness and alpha both hold the shape."""
    if tip == "IMAGE" and image is not None and image.size[0] and image.size[1]:
        width, height = image.size
        pixels = np.zeros(width * height * 4, dtype=np.float32)
        image.pixels.foreach_get(pixels)
        pixels = pixels.reshape(height, width, 4)
        # Painter alphas are grayscale: brightness times any alpha is the shape. Resampled to the tip size.
        rows = (np.arange(size) * height // size).clip(0, height - 1)
        cols = (np.arange(size) * width // size).clip(0, width - 1)
        picked = pixels[rows][:, cols]
        shape = picked[..., :3].mean(axis=-1) * picked[..., 3]
    else:
        # A square inside the brush circle (corners on it), so the round falloff never cuts it.
        half = 0.5 / np.sqrt(2.0)
        axis = (np.arange(size) + 0.5) / size - 0.5
        edge = np.maximum(np.abs(axis)[None, :], np.abs(axis)[:, None])  # distance to the center, square-wise
        soft = max(1.0 - hardness, 1e-3) * half
        shape = np.clip((half - edge) / soft, 0.0, 1.0)
        shape = shape * shape * (3.0 - 2.0 * shape)  # smoothstep
    shape = shape.astype(np.float32)
    return np.stack([shape, shape, shape, shape], axis=-1)


def _tip_texture(tool):
    image = bpy.data.images.get(TIP)
    if image is None:
        image = bpy.data.images.new(TIP, TIP_SIZE, TIP_SIZE, alpha=True)
        image.colorspace_settings.name = "Non-Color"
    image.pixels.foreach_set(tip_pixels(tool.brush_tip, tool.brush_hardness, tool.brush_alpha).ravel())
    image.update()
    texture = bpy.data.textures.get(TIP)
    if texture is None or texture.type != "IMAGE":
        texture = bpy.data.textures.new(TIP, "IMAGE")
    texture.image = image
    if hasattr(texture, "use_alpha"):
        texture.use_alpha = True
    return texture


def sync(context, mode):
    """Copy the Blend tool's brush settings onto the LiveMat brush of `mode`. Returns the brush."""
    tool = context.scene.livemat_blend_tool
    brush = ensure(mode)
    paint = getattr(context.tool_settings, SETTINGS[mode])
    unified = paint.unified_paint_settings
    erase = tool.brush_mode == "ERASE"
    paint_color = (1.0, 1.0, 1.0)
    obj = context.object
    if mode == "VERTEX_PAINT" and obj is not None and obj.type == "MESH":
        from . import paint

        paint_color = paint.tint(obj.data)  # over the colored Mask view: the channel's color
    color, other = ((0.0, 0.0, 0.0), paint_color) if erase else (paint_color, (0.0, 0.0, 0.0))
    brush.size = tool.brush_size
    brush.strength = tool.brush_opacity
    brush.color, brush.secondary_color = color, other
    brush.blend = "MIX"
    # Blender's toolbar (and painting, when the toggles are on) reads the mode's unified settings:
    # keep them in step whatever the toggles say.
    unified.size = tool.brush_size
    unified.strength = tool.brush_opacity
    unified.color, unified.secondary_color = color, other
    if tool.brush_tip == "ROUND":
        brush.texture = None
        set_hardness(brush, tool.brush_hardness)
    else:
        brush.texture = _tip_texture(tool)
        brush.texture_slot.map_mode = "VIEW_PLANE"
        set_hardness(brush, 1.0)  # the tip carries the softness
    return brush


def activate(context, mode):
    """Make the LiveMat brush the active one of `mode`. Call it once that paint mode is on."""
    brush = sync(context, mode)
    try:
        bpy.ops.brush.asset_activate(asset_library_type="LOCAL", relative_asset_identifier=f"Brush/{brush.name}")
    except RuntimeError:
        return False  # no paint mode here (headless, wrong area): painting still works with the active brush
    paint = getattr(context.tool_settings, SETTINGS[mode])
    return paint.brush == brush


def settings_changed(_tool, context):
    """Panel edits reach the brush right away when its paint mode is on."""
    mode = CONTEXT_MODES.get(context.mode)
    if mode is not None and bpy.data.brushes.get(NAMES[mode]) is not None:
        sync(context, mode)
