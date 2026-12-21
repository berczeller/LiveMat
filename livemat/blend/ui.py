# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 Tom Berczeller

"""The Blend tab: a Vertex Colors / Mask Blend switch, the Blend material, the
mask of the current mode and its export. Secondary options live in popovers."""

import bpy

from .. import icons
from ..style import gap, labeled, split
from . import data, export
from .ops import current_view

LAYER_CHANNELS = ("R", "G", "B")


def _hint(layout, text, icon="INFO"):
    row = layout.row()
    row.enabled = False
    row.label(text=text, icon=icon)


def _chip(layout, channel):
    layout.label(text="", icon_value=icons.get(f"channel_{channel.lower()}"))


def _sub(layout, title, key, icon="NONE", closed=False):
    """A nested dropdown inside a section. None while closed."""
    header, body = layout.panel(f"livemat_blend_{key}", default_closed=closed)
    header.label(text=title, icon=icon)
    return body.column() if body is not None else None


def _blend_material(obj):
    material = obj.active_material
    return material if material is not None and material.get("livemat_is_blend") else None


class LIVEMAT_UL_blend_layers(bpy.types.UIList):
    def filter_items(self, _context, state, property):
        """Hide layers whose data an Edit Mode undo removed (see data.py). Order stays as stored."""
        layers = getattr(state, property)
        names = data.present(state.id_data)
        flags = [self.bitflag_filter_item if data.is_live(layer, names) else 0 for layer in layers]
        return flags, []

    def draw_item(self, _context, layout, _data, item, _icon, _active, _property):
        row = layout.row(align=True)
        row.prop(item, "visible", text="", emboss=False, icon="HIDE_OFF" if item.visible else "HIDE_ON")
        kind_icon = {"FILL": "SNAP_FACE", "PAINT": "BRUSH_DATA", "GENERATOR": "MOD_SMOOTH"}[item.kind]
        row.prop(item, "name", text="", emboss=False, icon=kind_icon)
        sub = row.row(align=True)
        sub.ui_units_x = 3.4
        sub.prop(item, "blend_mode", text="")


class LIVEMAT_UL_blend_sets(bpy.types.UIList):
    def draw_item(self, _context, layout, _data, item, _icon, _active, _property):
        row = layout.row(align=True)
        row.prop(item, "pick", text="")
        icon = {"VERT": "VERTEXSEL", "EDGE": "EDGESEL", "FACE": "FACESEL"}[item.domain]
        row.prop(item, "name", text="", emboss=False, icon=icon)
        count = row.row()
        count.enabled = False
        count.label(text=str(item.count))


# Popovers


class _Popover:
    bl_space_type = "VIEW_3D"
    bl_region_type = "HEADER"  # only shown when a layout opens it
    bl_ui_units_x = 11


class LIVEMAT_PT_blend_height(_Popover, bpy.types.Panel):
    bl_label = "Height Blend"

    def draw(self, context):
        setup = _blend_material(context.object).livemat_blend_material
        layout = self.layout
        layout.prop(setup, "use_height")
        body = layout.column()
        body.active = setup.use_height
        body.row(align=True).prop(setup, "height_curve", expand=True)
        rust = setup.height_curve == "RUST"
        prefix = "rust_" if rust else ""
        col = body.column(align=True)
        for channel in LAYER_CHANNELS:
            row = col.row(align=True)
            _chip(row, channel)
            row.prop(setup, f"{prefix}factor_{channel.lower()}", slider=not rust)
            row.prop(setup, f"{prefix}falloff_{channel.lower()}", slider=not rust)
        if rust:
            body.prop(setup, "rust_height_srgb")


class LIVEMAT_PT_blend_fill_options(_Popover, bpy.types.Panel):
    bl_label = "Polygon Fill"

    def draw(self, context):
        tool = context.scene.livemat_blend_tool
        col = self.layout.column()
        col.row(align=True).prop(tool, "fill_mode", expand=True)
        row = col.row(align=True)
        row.prop(tool, "hit_test", expand=True)
        col.prop(tool, "visible_only")


class LIVEMAT_PT_blend_random_options(_Popover, bpy.types.Panel):
    bl_label = "Randomize"

    def draw(self, context):
        tool = context.scene.livemat_blend_tool
        col = self.layout.column()
        col.row(align=True).prop(tool, "random_per", expand=True)
        row = col.row(align=True)
        row.prop(tool, "random_min", slider=True)
        row.prop(tool, "random_max", slider=True)
        row = col.row(align=True)
        row.prop(tool, "use_seed", text="Seed", toggle=True, icon="LOCKED" if tool.use_seed else "UNLOCKED")
        sub = row.row(align=True)
        sub.enabled = tool.use_seed
        sub.prop(tool, "seed", text="")
        col.prop(tool, "smooth")


class LIVEMAT_PT_blend_angle_options(_Popover, bpy.types.Panel):
    bl_label = "Edge Angle"

    def draw(self, context):
        tool = context.scene.livemat_blend_tool
        col = self.layout.column()
        col.row(align=True).prop(tool, "angle_kind", expand=True)
        row = col.row(align=True)
        row.prop(tool, "angle_min")
        row.prop(tool, "angle_max")
        col.prop(tool, "angle_open")


class LIVEMAT_PT_blend_export_options(_Popover, bpy.types.Panel):
    bl_label = "Mask Texture"

    def draw(self, context):
        from .texture import IMPORT_NOTES

        tool = context.scene.livemat_blend_tool
        col = self.layout.column()
        col.prop(tool, "export_preset", text="")
        col.row(align=True).prop(tool, "export_format", expand=True)
        col.prop(tool, "export_folder", text="")
        _hint(col, IMPORT_NOTES[tool.export_preset])


# Sections


def _draw_switch(layout, mode):
    row = layout.row(align=True)
    row.operator("livemat.blend_mode", text="Vertex Colors", icon="VPAINT_HLT", depress=mode == "VERTEX").mode = "VERTEX"
    row.operator("livemat.blend_mode", text="Mask Blend", icon="TPAINT_HLT", depress=mode == "TEXTURE").mode = "TEXTURE"
    gap(layout)


def _draw_materials(layout, material, mesh, section, end_section):
    selected = data.color_name(mesh)
    body = section(layout, "Materials", "blend", closed=material is None and bool(selected))
    if body is None:
        return
    if material is None:
        row = body.row()
        row.active_default = True
        row.operator("livemat.blend_material_create", icon="NODE_MATERIAL")
        end_section(body)
        return
    setup = material.livemat_blend_material
    if setup.mask_source == "VERTEX":
        body.label(text=f"Mask: {setup.vertex_attribute}", icon="VPAINT_HLT")
        if selected and (selected != setup.vertex_attribute or
                         setup.vertex_float != (mesh.color_attributes[selected].data_type == "FLOAT_COLOR")):
            body.operator("livemat.color_bind", text="Use Selected Colors")
    from .. import thumbs

    # Like the Texture Sets list: the Base/R/G/B chip, then the material with its base color thumbnail.
    col = body.column(align=True)
    for key, chip in (("base", "channel_base"), ("layer_r", "channel_r"), ("layer_g", "channel_g"), ("layer_b", "channel_b")):
        row = col.row(align=True)
        row.label(text="", icon_value=icons.get(chip))
        source = getattr(setup, key)
        thumb = thumbs.material_icon(source) if source is not None else 0
        if thumb:
            row.prop(setup, key, text="", icon_value=thumb)
        else:
            row.prop(setup, key, text="")
    gap(body)
    label = ("Rust 4-Way" if setup.height_curve == "RUST" else "Height") if setup.use_height else "Linear"
    labeled(body, "Blend").popover("LIVEMAT_PT_blend_height", text=label, icon="MOD_DISPLACE")
    split(body).prop(setup, "ao_strength", text="AO Strength", slider=True)
    end_section(body)


def _draw_layer_settings(layout, mesh, layer):
    """Settings of the active layer, depending on its kind."""
    col = split(layout)
    col.prop(layer, "opacity", slider=True)
    if layer.kind == "PAINT":
        col.prop(layer, "paint_value", slider=True)  # painted with the Brush section
    elif layer.kind == "GENERATOR":
        col = layout.column(align=True)
        col.prop(layer, "generator", text="")
        if layer.generator in {"AO", "THICKNESS"}:
            col.prop(layer, "distance")
            col.prop(layer, "samples")
            if layer.generator == "AO":
                col.prop(layer, "only_local")
        elif layer.generator == "CURVATURE":
            col.prop(layer, "samples")
        else:
            col.row(align=True).prop(layer, "edge_kind", expand=True)
        row = layout.row(align=True)
        row.prop(layer, "low", slider=True)
        row.prop(layer, "high", slider=True)
        row.prop(layer, "invert", text="", icon="ARROW_LEFTRIGHT", toggle=True)
        row = layout.row(align=True)
        if not layer.baked:
            row.active_default = True
        row.operator("livemat.blend_bake", text="Rebake" if layer.baked else "Bake", icon="RENDER_STILL")


def _draw_vertex(layout, context, mesh, section, end_section):
    state = mesh.livemat_blend
    tool = context.scene.livemat_blend_tool
    editing = context.mode == "EDIT_MESH"

    name = data.color_name(mesh)
    if not name:
        body = section(layout, "Vertex Colors", "layers", key="vertex_mask")
        if body is None:
            return
        row = body.row()
        row.active_default = True
        row.operator("livemat.blend_start", icon="ADD")
        end_section(body)
        return

    # Channel and its layers
    body = section(layout, "Vertex Colors", "layers", key="vertex_mask")
    if body is not None:
        attr = mesh.color_attributes[name]
        row = labeled(body, "Attribute")
        row.enabled = not state.painting
        row.menu("LIVEMAT_MT_colors", text=name, icon="GROUP_VCOL")
        kind = "Byte" if attr.data_type == "BYTE_COLOR" else "Float"
        domain = "Point" if attr.domain == "POINT" else "Corner"
        _hint(body, f"{kind} Color  /  {domain}")
        if mesh.users > 1:
            _hint(body, "Edits affect all users of this mesh", "LINKED")
        _draw_layers(body, context, mesh)
        end_section(body)

    # Painting values onto polygons
    body = section(layout, "Fill", "fill")
    if body is not None:
        _draw_fill(body, tool, editing)
        end_section(body)

    body = section(layout, "Brush", "BRUSH_DATA", key="blend_brush")
    if body is not None:
        painting = bool(state.painting)
        row = body.row()
        row.active_default = True  # the section's one main action
        if painting:
            row.operator("livemat.blend_paint_done", icon="CHECKMARK")
        else:
            row.operator("livemat.blend_brush", icon="BRUSH_DATA")
        _draw_brush(body, tool)
        end_section(body)

    if editing:
        body = section(layout, "Selections", "selection", closed=True)
        if body is not None:
            _draw_selections(body, state, tool)
            end_section(body)


def _draw_brush(layout, tool):
    """Size, opacity, hardness and tip of the LiveMat brush, shared by both Blend modes."""
    labeled(layout, "Mode").prop(tool, "brush_mode", expand=True)
    col = split(layout)
    col.prop(tool, "brush_size")
    col.prop(tool, "brush_opacity", slider=True)
    col.prop(tool, "brush_hardness", slider=True)
    labeled(layout, "Tip").prop(tool, "brush_tip", expand=True)
    if tool.brush_tip == "IMAGE":
        labeled(layout, "Alpha").template_ID(tool, "brush_alpha", open="image.open")


def _draw_layers(body, context, mesh):
    state = mesh.livemat_blend
    row = body.row(align=True)
    row.enabled = not state.painting
    row.prop(state, "channel", expand=True, icon_only=True)  # the chips carry the letters
    row.separator()
    view = current_view(context, mesh)
    for mode, icon, tip in (("MATERIAL", "MATERIAL", "Material"), ("COLORS", "COLOR", "Mask"), ("CHANNEL", "IMAGE_ALPHA", "Channel")):
        row.operator("livemat.blend_view", text="", icon=icon, depress=view == mode).mode = mode

    channel = state.channel
    stack = data.stack_for(mesh)
    row = body.row()
    if stack is not None and data.live_indices(mesh, channel):
        row.template_list(
            "LIVEMAT_UL_blend_layers", channel, stack, f"layers_{channel.lower()}", stack,
            f"active_{channel.lower()}", rows=3
        )
        side = row.column(align=True)
        side.enabled = not state.painting
        side.menu("LIVEMAT_MT_blend_add_layer", text="", icon="ADD")
        side.operator("livemat.blend_layer_remove", text="", icon="REMOVE")
        side.separator()
        side.operator("livemat.blend_layer_move", text="", icon="TRIA_UP").direction = "UP"
        side.operator("livemat.blend_layer_move", text="", icon="TRIA_DOWN").direction = "DOWN"
    else:
        row.enabled = not state.painting
        row.menu("LIVEMAT_MT_blend_add_layer", text="Add Layer", icon="ADD")
    if stack and stack.flattened:
        body.label(text="Flattened Colors", icon="LOCKED")
    elif not data.is_generated(mesh):
        body.label(text="Original Colors", icon="LOCKED")
    active = data.active_layer(mesh, channel)
    if active is not None:
        settings = _sub(body, f"{active.name} Settings", "layer_settings", "PROPERTIES")
        if settings is not None:
            _draw_layer_settings(settings, mesh, active)
    if stack and not stack.flattened and data.is_generated(mesh):
        split(body).prop(state, "base", index=data.CHANNELS.index(channel), text="Empty Value", slider=True)
    if stack and (stack.original or stack.flattened or any(data.all_layers(stack))):
        row = body.row(align=True)
        row.operator_context = "INVOKE_DEFAULT"
        row.operator("livemat.color_reset", text="Restore Original", icon="LOOP_BACK").flatten = False
        row.operator("livemat.color_reset", text="Flatten", icon="NLA").flatten = True


def _draw_fill(body, tool, editing):
    row = labeled(body, "Value")
    row.prop(tool, "value", text="", slider=True)
    byte = row.row(align=True)
    byte.ui_units_x = 2.2
    byte.alignment = "RIGHT"
    byte.label(text=f"{round(tool.value * 255)}")  # the byte the engine reads
    gap(body)
    row = body.row(align=True)
    if editing:
        row.active_default = True
        row.operator("livemat.blend_polygon_fill", icon="RESTRICT_SELECT_OFF")
        row.popover("LIVEMAT_PT_blend_fill_options", text="", icon="PREFERENCES")
        row = body.row(align=True)
        row.active_default = False
        row.operator("livemat.blend_fill", text="Set", icon="CHECKMARK").action = "SET"
        row.operator("livemat.blend_fill", text="Erase", icon="X").action = "ERASE"
        row.operator("livemat.blend_fill", text="Clear", icon="TRASH").action = "CLEAR"
        row = body.row(align=True)
        row.operator("livemat.blend_fill", text="Randomize", icon="RNDCURVE").action = "RANDOMIZE"
        row.popover("LIVEMAT_PT_blend_random_options", text="", icon="PREFERENCES")
    else:
        row.active_default = True
        row.operator("object.mode_set", text="Fill in Edit Mode", icon="EDITMODE_HLT").mode = "EDIT"


def _draw_selections(body, state, tool):
    row = body.row(align=True)
    for target, icon in (("EDGE", "EDGESEL"), ("VERT", "VERTEXSEL"), ("FACE", "FACESEL")):
        row.operator("livemat.blend_select_angle", text="", icon=icon).target = target
    row.label(text="By Edge Angle")
    row.popover("LIVEMAT_PT_blend_angle_options", text="", icon="PREFERENCES")
    row = body.row()
    row.template_list("LIVEMAT_UL_blend_sets", "", state, "sets", state, "active_set", rows=3)
    side = row.column(align=True)
    side.operator("livemat.blend_set_add", text="", icon="ADD")
    side.operator("livemat.blend_set_remove", text="", icon="REMOVE")
    if len(state.sets):
        row = body.row(align=True)
        row.prop(tool, "combine", text="")
        row.operator("livemat.blend_set_combine", text="Combine Ticked", icon="SELECT_EXTEND")


def _draw_mask(layout, context, obj, material, section, end_section):
    body = section(layout, "Packed Mask", "layers")
    if body is None:
        return
    if material is None:
        _hint(body, "Create a Blend material to paint its mask")
        end_section(body)
        return
    setup = material.livemat_blend_material
    maps = _sub(body, "Maps", "mask_maps", "IMAGE_DATA")
    if maps is not None:
        col = maps.column()
        col.use_property_split = True
        col.use_property_decorate = False
        row = col.row(align=True)
        row.prop(setup, "mask_image", text="Mask")
        row.operator("livemat.blend_mask_new", text="", icon="ADD")
        col.prop(setup, "macro_normal", text="Normal")
        col.prop_search(setup, "uv_map", obj.data, "uv_layers", text="UV Map")
        col.prop(setup, "resolution", text="Size")

    gap(body)
    row = body.row(align=True)
    for channel in data.CHANNELS:
        row.operator(
            "livemat.blend_mask_paint",
            text="AO" if channel == "A" else channel,
            icon_value=icons.get(f"channel_{channel.lower()}"),
            depress=setup.painting == channel,
        ).channel = channel
    if setup.painting:
        row = body.row()
        row.active_default = True
        row.operator("livemat.blend_mask_done", icon="CHECKMARK")
    else:
        row = body.row()
        row.enabled = bool(data.color_name(obj.data))
        row.operator("livemat.blend_mask_from_vertex", icon="VPAINT_HLT")
    brush_body = _sub(body, "Brush", "mask_brush", "BRUSH_DATA")
    if brush_body is not None:
        _draw_brush(brush_body, context.scene.livemat_blend_tool)
    end_section(body)


def _draw_export(layout, mesh, material, mode, tool, section, end_section):
    body = section(layout, "Export", "export", closed=True)
    if body is None:
        return
    if mode == "VERTEX":
        problems = export.issues(mesh)
        for problem in problems:
            row = body.row()
            row.alert = True
            row.label(text=problem, icon="ERROR")
        if export.can_move_first(mesh):
            body.operator("livemat.blend_move_first", icon="SORT_DESC")
        row = body.row(align=True)
        row.operator("livemat.blend_check", icon="EXPORT")
        if not problems and data.color_name(mesh):
            row.label(text="", icon="CHECKMARK")
    if material is not None:
        row = body.row(align=True)
        row.operator("livemat.blend_mask_export", text="Export Mask Texture", icon="IMAGE_DATA")
        row.popover("LIVEMAT_PT_blend_export_options", text="", icon="PREFERENCES")
    end_section(body)


def draw(layout, context, section, end_section):
    """Draw the Blend tab with the shared section helpers from the main UI."""
    obj = context.object
    tool = context.scene.livemat_blend_tool
    if obj is None or obj.type != "MESH":
        _draw_switch(layout, tool.mode)
        _hint(layout, "Select a mesh")
        return
    material = _blend_material(obj)
    mode = (material.livemat_blend_material.mask_source if material is not None
            else data.editor_mode(obj.data, tool.mode))

    _draw_switch(layout, mode)
    if mode == "VERTEX":
        _draw_vertex(layout, context, obj.data, section, end_section)
    _draw_materials(layout, material, obj.data, section, end_section)
    if mode == "TEXTURE":
        _draw_mask(layout, context, obj, material, section, end_section)
    _draw_export(layout, obj.data, material, mode, tool, section, end_section)


register, unregister = bpy.utils.register_classes_factory(
    (
        LIVEMAT_UL_blend_layers,
        LIVEMAT_UL_blend_sets,
        LIVEMAT_PT_blend_height,
        LIVEMAT_PT_blend_fill_options,
        LIVEMAT_PT_blend_random_options,
        LIVEMAT_PT_blend_angle_options,
        LIVEMAT_PT_blend_export_options,
    )
)
