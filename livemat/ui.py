# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 Tom Berczeller

"""LiveMat panels. One set of draw functions feeds the 3D Viewport sidebar,
the Shader Editor sidebar and Material Properties."""

import os

import bpy

from . import icons, registry, templates, thumbs, watch
from .blend import ui as blend_ui
from .build import material as builder
from .build import nodegroup, tangents
from .operators import foreign_textures, plural, source_signature, unlisted_materials

SEMANTIC_NAMES = {
    "base_color": "Base Color",
    "diffuse": "Diffuse",
    "specular": "Specular",
    "emission": "Emission",
    "normal": "Normal",
    "detail_normal": "Detail Normal",
    "metallic": "Metallic",
    "roughness": "Roughness",
    "gloss": "Smoothness",
    "ao": "Occlusion",
    "alpha": "Alpha",
    "height": "Height",
}

# Sliders shown under the slot that holds each semantic, like Unity's inspector.
SLOT_PARAMETERS = {
    "base_color": ((nodegroup.BASE_TINT, "Tint"),),
    "diffuse": ((nodegroup.BASE_TINT, "Tint"),),
    "metallic": ((nodegroup.METALLIC_STRENGTH, "Metallic"),),
    "gloss": ((nodegroup.SMOOTHNESS_STRENGTH, "Smoothness"),),
    "normal": ((nodegroup.NORMAL_STRENGTH, "Strength"),),
    "detail_normal": ((nodegroup.DETAIL_STRENGTH, "Strength"),),
    "ao": ((nodegroup.AO_STRENGTH, "Strength"),),
    "height": ((nodegroup.HEIGHT_STRENGTH, "Strength"),),
    "emission": ((nodegroup.EMISSION_STRENGTH, "Intensity"),),
}

SECTION_END_GAP = 0.6  # separator factor under each section's last row
THUMB_SCALE = 3.4  # slot thumbnail size, in UI units
PICKER_SCALE = 6.0  # thumbnail size inside the picker grid


def section(layout, title, icon, key=None, closed=False):
    """A collapsible section with a colored icon, like a sub-panel. Blender remembers which are open.

    Returns the column to draw into, or None while the section is closed.
    """
    header, body = layout.panel(f"livemat_{key or title.lower().replace(' ', '_')}", default_closed=closed)
    custom = icons.get(icon)
    if custom:
        header.label(text=title, icon_value=custom)
    else:
        header.label(text=title, icon=icon)  # one of Blender's own icons
    if body is None:
        return None
    return body.column()


def subsection(layout, title, key, icon="NONE", closed=False):
    """A nested dropdown inside a section, with one of Blender's own icons. None while closed."""
    header, body = layout.panel(f"livemat_{key}", default_closed=closed)
    header.label(text=title, icon=icon)
    return body.column() if body is not None else None


def end_section(body):
    if body is not None:
        body.separator(factor=SECTION_END_GAP)


def main_button(layout):
    """A row for the section's main action, in the theme's accent color like Blender's dialogs."""
    row = layout.row(align=True)
    row.scale_y = 1.4
    row.active_default = True
    return row


def active_material(context):
    material = getattr(context, "material", None)
    if material is None and context.object is not None:
        material = context.object.active_material
    return material


# Source and texture sets


def _draw_source_row(layout, owner, button, index=None):
    """A folder with its preset under it. `button` is the icon of the button beside the folder."""
    col = layout.column(align=True)
    row = col.row(align=True)
    row.prop(owner, "folder", text="")
    if index is None:
        row.operator("livemat.source_add", text="", icon=button)
    else:
        row.operator("livemat.source_remove", text="", icon=button).index = index
    row = col.row(align=True)
    # Red until a preset is picked, so the empty choice can't be missed.
    row.alert = owner.preset == registry.NONE
    row.prop(owner, "preset", text="")


def draw_source(layout, props):
    body = section(layout, "Source", "source")
    if body is None:
        return
    _draw_source_row(body, props, "ADD")
    if len(props.sources):
        more = subsection(body, f"More Sources ({len(props.sources)})", "more_sources", "FILE_FOLDER", closed=True)
        if more is not None:
            for index, source in enumerate(props.sources):
                if index:
                    more.separator(factor=0.4)
                _draw_source_row(more, source, "X", index)

    body.separator(factor=0.5)
    main_button(body).operator("livemat.scan", icon="VIEWZOOM")
    stale = watch.stale_count()
    if stale and not props.auto_reload:
        row = body.row(align=True)
        row.alert = True
        row.label(text=f"{plural(stale, 'texture')} changed on disk", icon="ERROR")
        row.operator("livemat.refresh", text="Refresh", icon="FILE_REFRESH")

    options = subsection(body, "Options", "source_options", "PREFERENCES", closed=True)
    if options is not None:
        row = options.row(align=True)
        row.prop(props, "recursive", text="Subfolders", toggle=True, icon="FILE_FOLDER")
        row.prop(props, "create_missing", text="Create", toggle=True, icon="ADD")
        row.prop(props, "rebuild", text="Rebuild", toggle=True, icon="TRASH")
        row = options.row(align=True)
        row.operator("livemat.refresh", icon="FILE_REFRESH")
        row.prop(props, "auto_reload", text="Auto", toggle=True, icon="TIME")
        row.operator("livemat.authoring_view", text="Neutral View", icon="HIDE_OFF", depress=props.authoring_view)
    end_section(body)


def _draw_unlisted(body, props):
    """Offer to list LiveMat materials built elsewhere (scripts, other files) that the list misses."""
    missing = len(unlisted_materials(props))
    if not missing:
        return
    row = body.row(align=True)
    row.label(text=f"{plural(missing, 'LiveMat material')} not listed", icon="MATERIAL")
    row.operator("livemat.list_scene_materials", icon="ADD")


def _sources_changed(props):
    if props.scanned_sources:
        return props.scanned_sources != source_signature(props)
    return props.scanned_preset != props.preset  # scanned before sources existed


def draw_sets(layout, props):
    if not props.sets:
        if props.scanned_folder or unlisted_materials(props):
            body = section(layout, "Texture Sets", "sets")
            if body is None:
                return
            if props.scanned_folder:
                body.label(text="No texture sets found", icon="INFO")
            _draw_unlisted(body, props)
            end_section(body)
        return

    body = section(layout, "Texture Sets", "sets")
    if body is None:
        return
    body.template_list("LIVEMAT_UL_sets", "", props, "sets", props, "active_set", rows=4)
    if _sources_changed(props):
        body.label(text="Sources changed, scan again", icon="ERROR")
    _draw_unlisted(body, props)
    if props.ignored or props.unmatched:
        info = body.row()
        info.enabled = False
        info.label(text=f"{props.unmatched} unrecognized, {props.ignored} ignored files")

    if 0 <= props.active_set < len(props.sets):
        details = subsection(body, props.sets[props.active_set].name, "set_details", "TEXTURE")
        if details is not None:
            draw_set(details, props, props.active_set)

    body.separator(factor=0.5)
    count = sum(1 for item in props.sets if item.include)
    main_button(body).operator("livemat.build", text=f"Build {plural(count, 'Material')}", icon="MATERIAL")
    end_section(body)


def draw_set(layout, props, index):
    item = props.sets[index]
    preset = registry.get(item.preset or props.scanned_preset)
    col = layout.column()
    if len(props.sources) and item.folder:
        # Several sources: say where this set comes from.
        source = col.row()
        source.enabled = False
        name = registry.get(item.preset).name if registry.get(item.preset) else item.preset
        source.label(text=f"{os.path.basename(item.folder) or item.folder}, {name}", icon="FILE_FOLDER")
    col.prop(item, "material", text="")
    foreign = foreign_textures(item)
    if foreign:
        warning = col.row()
        warning.alert = True
        warning.label(text=f"Uses {plural(foreign, 'texture')} from other sets. Build replaces them", icon="ERROR")
    built_with = registry.get(item.material.get("livemat_preset", "")) if item.material else None
    if built_with is not None:
        # Its textures show in the Material panel; repeating them here is noise.
        info = col.row()
        info.enabled = False
        info.label(text=f"Built with {built_with.name}", icon="CHECKMARK")
    elif preset is not None:
        # Not built yet: a preview of what the build will load.
        files = {entry.slot: entry.path for entry in item.files}
        grid = col.grid_flow(row_major=True, columns=4, even_columns=True, align=True)
        for slot in preset.slots:
            if slot.id in files:
                cell = grid.column(align=True)
                cell.template_icon(icon_value=thumbs.file_icon(files[slot.id]), scale=2.4)
                label = cell.row()
                label.alignment = "CENTER"
                label.label(text=slot.label)
    if item.duplicates:
        col.label(text=f"Skipped {plural(item.duplicates, 'duplicate file')}", icon="INFO")
    row = col.row(align=True)
    row.operator("livemat.build", text="Build", icon="MATERIAL").index = index
    row.operator("livemat.assign", text="Assign to Selected", icon="RESTRICT_SELECT_OFF").index = index


# Material inspector


BLEND_SOURCES = (("base", "Base", "Base"), ("layer_r", "R", "Red"), ("layer_g", "G", "Green"), ("layer_b", "B", "Blue"))


def draw_blend_sources(layout, material):
    """A Blend material has no textures of its own: pick one of its sources and inspect that."""
    wm = bpy.context.window_manager
    setup = material.livemat_blend_material
    row = layout.row(align=True)
    row.label(text=material.name, icon="NODE_MATERIAL")
    hint = row.row()
    hint.enabled = False
    hint.label(text="Blend")
    row = layout.row(align=True)
    row.scale_y = 1.2
    for key, label, _name in BLEND_SOURCES:
        cell = row.row(align=True)
        cell.enabled = getattr(setup, key) is not None
        # prop_enum can't take custom icons: a button that sets the choice can.
        icon = icons.get(f"channel_{label.lower()}") if key != "base" else 0
        picked = wm.livemat_blend_source == key
        if icon:
            op = cell.operator("wm.context_set_enum", text=label, icon_value=icon, depress=picked)
        else:
            op = cell.operator("wm.context_set_enum", text=label, icon="SNAP_FACE", depress=picked)
        op.data_path, op.value = "window_manager.livemat_blend_source", key
    source = getattr(setup, wm.livemat_blend_source)
    if source is None:
        hint = layout.row()
        hint.enabled = False
        name = next(n for k, _l, n in BLEND_SOURCES if k == wm.livemat_blend_source)
        hint.label(text=f"No {name} material. Pick one in the Blend tab", icon="INFO")
        return
    draw_material(layout, source)  # edits reach the Blend material by themselves (blend/live.py)


def draw_material(layout, material):
    """The material inspector: preset, one card per slot, then normal settings."""
    if material is None:
        layout.label(text="No active material", icon="INFO")
        return
    if material.get("livemat_is_blend"):
        draw_blend_sources(layout, material)
        return
    preset = registry.get(material.get("livemat_preset", ""))
    if preset is None:
        layout.label(text=f"{material.name} isn't built by LiveMat", icon="INFO")
        return

    row = layout.row(align=True)
    row.label(text=material.name, icon="MATERIAL")
    sub = row.row(align=True)
    sub.context_pointer_set("material", material)
    sub.menu("LIVEMAT_MT_switch_preset", text=preset.name, icon="PRESET")

    state = getattr(material, "livemat", None)
    items = {item.slot: item for item in state.slots} if state else {}
    nodes = builder.livemat_texture_nodes(material)
    group_node = builder.livemat_group_node(material)

    body = section(layout, "Textures", "textures")
    if body is not None:
        for slot in preset.slots:
            node = nodes.get(slot.id)
            image = node.image if node is not None else None
            # One dropdown per slot, named after it and its file; empty slots start closed.
            header, card = body.panel(f"livemat_slot_{slot.id}", default_closed=image is None)
            shown = bpy.path.basename(image.filepath) if image is not None and image.filepath else None
            header.label(text=f"{slot.label}  ·  {shown}" if shown else slot.label, icon="IMAGE_DATA" if image else "IMAGE")
            if card is not None:
                draw_slot(card.column(), material, slot, node, items.get(slot.id), group_node)
        if not items:
            hint = body.row()
            hint.enabled = False
            hint.label(text="Press Refresh to enable the texture picker", icon="INFO")
        end_section(body)

    if state is not None:
        body = section(layout, "Normals", "normals", closed=True)
        if body is None:
            return
        row = body.split(factor=0.34)
        row.label(text="Baked For")
        row.prop(state, "tangents", text="")
        hint = body.row()
        hint.enabled = False
        per_vertex = state.tangents in tangents.PER_VERTEX
        hint.label(text="Per-vertex bitangent" if per_vertex else "Per-pixel bitangent", icon="INFO")
        end_section(body)


def draw_slot(layout, material, slot, node, item, group_node):
    image = node.image if node is not None else None
    split = layout.split(factor=0.34)

    thumb = split.column()
    if item is not None:
        # Click the thumbnail to pick a texture, like Unity's object picker.
        thumb.template_icon_view(item, "texture", show_labels=True, scale=THUMB_SCALE, scale_popup=PICKER_SCALE)
    else:
        thumb.template_icon(icon_value=layout.icon(image) if image is not None else 0, scale=THUMB_SCALE)

    info = split.column(align=True)
    row = info.row(align=True)
    row.label(text=slot.label)
    op = row.operator("livemat.load_slot", text="", icon="FILEBROWSER", emboss=False)
    op.material, op.slot = material.name, slot.id
    if image is not None:
        op = row.operator("livemat.clear_slot", text="", icon="X", emboss=False)
        op.material, op.slot = material.name, slot.id

    if image is not None and not image.filepath:
        name = info.row()
        name.enabled = False
        name.label(text=image.name)  # generated or packed: the dropdown header only shows file names

    if not slot.semantic("RGB"):
        # One channel: the slot name already says what it holds. Packed maps
        # name each channel so you know which dropdown routes which value.
        single = len(slot.channels) == 1
        for channel, semantic in slot.channels:
            row = info.row(align=True)
            row.label(text="Active Channel" if single else SEMANTIC_NAMES[semantic])
            if item is not None:
                sub = row.row(align=True)
                sub.ui_units_x = 2.2
                sub.prop(item, f"src_{channel}", text="", icon_only=True)
            else:
                row.label(text="", icon_value=icons.get(f"channel_{channel.lower()}"))

    if group_node is None:
        return
    col = layout.column(align=True)
    for semantic in slot.semantics:
        for socket_name, label in SLOT_PARAMETERS.get(semantic, ()):
            socket = group_node.inputs.get(socket_name)
            if socket is None or socket.is_linked:
                continue
            if socket_name == nodegroup.BASE_TINT:
                # Same column as the slot name, label above the color field.
                row = col.split(factor=0.34)
                row.column()
                tint = row.column(align=True)
                tint.label(text=label)
                tint.prop(socket, "default_value", text="")
                state = getattr(material, "livemat", None)
                if state is not None:
                    tint.prop(state, "tint_mask")
            else:
                col.prop(socket, "default_value", text=label, slider=True)
    if slot.id == "detail_normal" and image is not None:
        mapping = builder.detail_mapping(material)
        if mapping is not None:
            row = col.row(align=True)
            row.prop(mapping.inputs["Scale"], "default_value", index=0, text="Tiling X")
            row.prop(mapping.inputs["Scale"], "default_value", index=1, text="Y")


class LIVEMAT_MT_switch_preset(bpy.types.Menu):
    bl_label = "Switch Preset"

    def draw(self, context):
        material = getattr(context, "material", None)
        if material is None:
            return
        current = material.get("livemat_preset")
        for preset in registry.sorted_presets():
            op = self.layout.operator(
                "livemat.switch_preset",
                text=preset.name,
                icon="CHECKMARK" if preset.id == current else "BLANK1",
            )
            op.material = material.name
            op.preset = preset.id


class LIVEMAT_UL_sets(bpy.types.UIList):
    def draw_item(self, _context, layout, _data, item, _icon, _active, _property):
        row = layout.row(align=True)
        row.prop(item, "include", text="")
        row.label(text=item.name)
        if item.material:
            row.label(text=item.material.name, icon="MATERIAL")
        else:
            sub = row.row()
            sub.enabled = False
            sub.label(text="New", icon="ADD")


# Panels

# Side tabs, like Zen UV: an icon column on the left picks the section on the right.
TABS = (
    ("BUILD", "Build", "Build materials from texture folders", "build"),
    ("BLEND", "Blend", "Paint RGBA blend masks the engine reads as vertex colors", "blend"),
    ("TEMPLATES", "Templates", "Your own presets. Coming in a later version", "templates"),
)
_tab_items = []  # kept alive: Blender doesn't copy enum item strings


def _tabs(_self, _context):
    _tab_items[:] = [(key, label, tip, icons.get(icon), number) for number, (key, label, tip, icon) in enumerate(TABS)]
    return _tab_items


class _Sidebar:
    bl_region_type = "UI"
    bl_category = "LiveMat"


class _MainPanel(_Sidebar):
    bl_label = "LiveMat"

    def draw_header(self, _context):
        self.layout.label(icon_value=icons.get("livemat"))

    def draw(self, context):
        wm = context.window_manager
        row = self.layout.row()
        tabs = row.column(align=True)
        tabs.ui_units_x = 1.6
        tabs.scale_y = 1.4
        # Expanded in a column, the enum draws one icon button per tab (with the custom icons).
        tabs.prop(wm, "livemat_tab", expand=True, icon_only=True)
        content = row.column()
        if wm.livemat_tab == "BLEND":
            blend_ui.draw(content, context, section, end_section)
        elif wm.livemat_tab == "TEMPLATES":
            templates.draw(content, section, end_section)
        else:
            props = context.scene.livemat
            draw_source(content, props)
            draw_sets(content, props)
            draw_material(content, active_material(context))


def _sidebar_panels(space, prefix, poll=None):
    """The tabbed LiveMat panel for one editor."""
    main = type(f"LIVEMAT_PT_{prefix}", (_MainPanel, bpy.types.Panel), {"bl_space_type": space})
    if poll is not None:
        main.poll = classmethod(poll)
    return (main,)


def _is_shader_editor(_cls, context):
    # The node editor also hosts geometry and compositor trees.
    return getattr(context.space_data, "tree_type", "") == "ShaderNodeTree"


class LIVEMAT_PT_material(bpy.types.Panel):
    bl_space_type = "PROPERTIES"
    bl_region_type = "WINDOW"
    bl_context = "material"
    bl_label = "LiveMat"

    @classmethod
    def poll(cls, context):
        return getattr(context, "material", None) is not None

    def draw_header(self, _context):
        self.layout.label(icon_value=icons.get("livemat"))

    def draw(self, context):
        draw_material(self.layout, context.material)


_register_classes, _unregister_classes = bpy.utils.register_classes_factory(
    (
        LIVEMAT_MT_switch_preset,
        LIVEMAT_UL_sets,
        *_sidebar_panels("VIEW_3D", "view3d"),
        *_sidebar_panels("NODE_EDITOR", "shader_editor", _is_shader_editor),
        LIVEMAT_PT_material,
    )
)


def register():
    # Which tab is open is a view choice: on the window manager, so it isn't saved or undone.
    bpy.types.WindowManager.livemat_tab = bpy.props.EnumProperty(name="LiveMat Section", items=_tabs, default=0)
    bpy.types.WindowManager.livemat_blend_source = bpy.props.EnumProperty(
        name="Blend Source",
        items=[(key, label, f"Show the {name} material's textures") for key, label, name in BLEND_SOURCES],
        default="base",
    )
    _register_classes()


def unregister():
    _unregister_classes()
    del bpy.types.WindowManager.livemat_blend_source
    del bpy.types.WindowManager.livemat_tab
