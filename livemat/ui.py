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
from .style import end_section, gap, labeled, primary, problem, section, split, subsection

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
    "blend_mask": "Blend Mask",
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

THUMB_SCALE = 3.0  # slot thumbnail size, in UI units
PICKER_SCALE = 6.0  # thumbnail size inside the picker grid
main_button = primary  # older name, still used by the Templates tab


def active_material(context):
    material = getattr(context, "material", None)
    if material is None and context.object is not None:
        material = context.object.active_material
    return material


# Source and texture sets


def _draw_source_row(layout, owner, index=None):
    """Folder (its name; the full path is in the tooltip) and preset, in the label column layout."""
    folder = bpy.path.abspath(owner.folder) if owner.folder else ""
    name = os.path.basename(os.path.normpath(folder)) if folder else "Pick a folder"
    row = labeled(layout, "Folder")
    row.operator("livemat.source_pick", text=name, icon="FILE_FOLDER").index = -1 if index is None else index
    if index is None:
        row.operator("livemat.source_add", text="", icon="ADD")
    else:
        row.operator("livemat.source_remove", text="", icon="X").index = index
    row = labeled(layout, "Preset")
    row.alert = owner.preset == registry.NONE  # red until a preset is picked
    row.prop(owner, "preset", text="")


def draw_source(layout, props):
    body = section(layout, "Source", "source")
    if body is None:
        return
    _draw_source_row(body, props)
    if len(props.sources):
        more = subsection(body, plural(len(props.sources), "more folder"), "more_sources", "FILE_FOLDER", closed=True)
        if more is not None:
            for index, source in enumerate(props.sources):
                if index:
                    gap(more)
                _draw_source_row(more, source, index)

    stale = watch.stale_count()
    if stale:
        problem(body, f"{plural(stale, 'texture')} changed on disk").operator("livemat.refresh", text="Refresh")
    gap(body)
    row = labeled(body, "")
    row.active_default = True
    row.operator("livemat.scan", text="Scan", icon="VIEWZOOM")

    options = subsection(body, "Options", "source_options", "PREFERENCES", closed=True)
    if options is not None:
        col = split(options)
        col.prop(props, "recursive", text="Subfolders")
        col.prop(props, "create_missing", text="Create Missing")
        col.prop(props, "rebuild", text="Clean Rebuild")
        col.prop(props, "auto_reload", text="Auto Reload")
        col.prop(props, "diagnostics")
        row = labeled(options, "")
        row.operator_context = "INVOKE_DEFAULT"
        row.operator("livemat.refresh", icon="FILE_REFRESH")
        row.operator_menu_enum("livemat.refresh", "scope", text="", icon="DOWNARROW_HLT")
        row.operator("livemat.authoring_view", text="Neutral View", icon="HIDE_OFF", depress=props.authoring_view)


def _draw_unlisted(body, props):
    """Offer to list LiveMat materials built elsewhere (scripts, other files) that the list misses."""
    missing = len(unlisted_materials(props))
    if missing:
        row = problem(body, f"{plural(missing, 'material')} not listed")
        row.operator("livemat.list_scene_materials", text="List Them")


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
                body.label(text="No texture sets found in the folders", icon="INFO")
            _draw_unlisted(body, props)
        return

    body = section(layout, "Texture Sets", "sets")
    if body is None:
        return
    body.template_list("LIVEMAT_UL_sets", "", props, "sets", props, "active_set", rows=5)
    if _sources_changed(props):
        problem(body, "The sources changed").operator("livemat.scan", text="Scan")
    _draw_unlisted(body, props)
    if 0 <= props.active_set < len(props.sets):
        gap(body)
        draw_set(body, props, props.active_set)
    gap(body)
    count = sum(1 for item in props.sets if item.include)
    row = labeled(body, "")
    row.active_default = True
    row.operator("livemat.build", text=f"Build {plural(count, 'Material')}", icon="MATERIAL")


def draw_set(layout, props, index):
    item = props.sets[index]
    preset = registry.get(item.preset or props.scanned_preset)
    col = split(layout)
    col.prop(item, "material", text="Material")
    foreign = foreign_textures(item)
    if foreign:
        problem(layout, f"{plural(foreign, 'texture')} from other sets: Build replaces them")
    if item.material is None and preset is not None:
        # Not built yet: what the build will load.
        files = {entry.slot: entry.path for entry in item.files}
        row = labeled(layout, "Loads")
        grid = row.grid_flow(row_major=True, columns=4, even_columns=True, align=True)
        for slot in preset.slots:
            if slot.id in files:
                cell = grid.column(align=True)
                cell.template_icon(icon_value=thumbs.file_icon(files[slot.id]), scale=2.0)
                cell.label(text=slot.label)
    row = labeled(layout, "")
    row.operator("livemat.build", text="Build", icon="MATERIAL").index = index
    row.operator("livemat.assign", text="Assign", icon="RESTRICT_SELECT_OFF").index = index


# Material inspector


BLEND_SOURCES = (("base", "Base", "Base"), ("layer_r", "R", "Red"), ("layer_g", "G", "Green"), ("layer_b", "B", "Blue"))


def draw_blend_sources(layout, material, key="inspector"):
    """A Blend material has no textures of its own: pick one of its sources and inspect that."""
    wm = bpy.context.window_manager
    setup = material.livemat_blend_material
    body = section(layout, material.name, "NODE_MATERIAL", key=key)
    if body is None:
        return
    row = body.row(align=True)
    for source_key, label, _name in BLEND_SOURCES:
        cell = row.row(align=True)
        cell.enabled = getattr(setup, source_key) is not None
        # prop_enum can't take custom icons: a button that sets the choice can.
        chip = icons.get("channel_base" if source_key == "base" else f"channel_{label.lower()}")
        picked = wm.livemat_blend_source == source_key
        op = cell.operator("wm.context_set_enum", text=label, icon_value=chip, depress=picked)
        op.data_path, op.value = "window_manager.livemat_blend_source", source_key
    source = getattr(setup, wm.livemat_blend_source)
    if source is None:
        name = next(n for k, _l, n in BLEND_SOURCES if k == wm.livemat_blend_source)
        body.label(text=f"No {name} material, pick one in the Blend tab", icon="INFO")
        return
    # Edits reach the Blend material by themselves (blend/live.py).
    draw_material(body, source, key=f"{key}_source")


def draw_material(layout, material, key="inspector"):
    """The material inspector: a dropdown named after the material, with its preset, slots and normals."""
    if material is None:
        layout.label(text="No active material", icon="INFO")
        return
    if material.get("livemat_is_blend"):
        draw_blend_sources(layout, material, key)
        return
    preset = registry.get(material.get("livemat_preset", ""))
    if preset is None:
        layout.label(text=f"{material.name} isn't built by LiveMat", icon="INFO")
        return

    # The material's name is a section header like the others, so its icon lines up with theirs.
    layout = section(layout, material.name, thumbs.material_icon(material) or "MATERIAL", key=key)
    if layout is None:
        return
    row = labeled(layout, "Preset")
    row.context_pointer_set("material", material)
    row.menu("LIVEMAT_MT_switch_preset", text=preset.name, icon="PRESET")

    state = getattr(material, "livemat", None)
    items = {item.slot: item for item in state.slots} if state else {}
    nodes = builder.livemat_texture_nodes(material)
    group_node = builder.livemat_group_node(material)

    body = subsection(layout, "Textures", f"{key}_textures", "IMAGE_DATA")
    if body is not None:
        if not items:
            problem(body, "The texture picker needs a refresh").operator("livemat.refresh", text="Refresh")
        for slot in preset.slots:
            node = nodes.get(slot.id)
            image = node.image if node is not None else None
            # One dropdown per slot, named after it and its file; empty slots start closed.
            header, card = body.panel(f"livemat_{key}_slot_{slot.id}", default_closed=image is None)
            shown = bpy.path.basename(image.filepath) if image is not None and image.filepath else None
            header.label(text=f"{slot.label}  ·  {shown}" if shown else slot.label)
            if image is not None:
                header.label(text=watch.status(image))
            if card is not None:
                draw_slot(card.column(), material, slot, node, items.get(slot.id), group_node)

    if state is not None:
        body = subsection(layout, "Normals", f"{key}_normals", "NORMALS_FACE", closed=True)
        if body is not None:
            split(body).prop(state, "tangents", text="Baked For")


def draw_slot(layout, material, slot, node, item, group_node):
    image = node.image if node is not None else None
    row = layout.split(factor=0.3)

    thumb = row.column()
    if item is not None:
        # Click the thumbnail to pick a texture, like Unity's object picker.
        thumb.template_icon_view(item, "texture", show_labels=True, scale=THUMB_SCALE, scale_popup=PICKER_SCALE)
    else:
        thumb.template_icon(icon_value=layout.icon(image) if image is not None else 0, scale=THUMB_SCALE)

    info = row.column(align=True)
    buttons = info.row(align=True)
    buttons.alignment = "RIGHT"
    op = buttons.operator("livemat.load_slot", text="", icon="FILEBROWSER", emboss=False)
    op.material, op.slot = material.name, slot.id
    if image is not None:
        op = buttons.operator("livemat.clear_slot", text="", icon="X", emboss=False)
        op.material, op.slot = material.name, slot.id
    if image is not None and not image.filepath:
        info.label(text=image.name)  # generated or packed: the dropdown header only shows file names

    def parameter(semantic):
        """The (socket, label) of the slider a semantic has, if it's shown."""
        for socket_name, label in SLOT_PARAMETERS.get(semantic, ()):
            socket = group_node.inputs.get(socket_name) if group_node is not None else None
            if socket is not None and not socket.is_linked:
                return socket, label
        return None, None

    done = set()
    if not slot.semantic("RGB"):
        # One row per channel: what it holds, which texture channel feeds it, and its slider.
        single = len(slot.channels) == 1
        for channel, semantic in slot.channels:
            socket, label = parameter(semantic)
            row = labeled(layout, label if single and label else SEMANTIC_NAMES[semantic])
            chip = row.row(align=True)
            chip.ui_units_x = 2.4
            if item is not None:
                chip.prop(item, f"src_{channel}", text="", icon_only=True)
            else:
                chip.label(text="", icon_value=icons.get(f"channel_{channel.lower()}"))
            if socket is not None:
                row.prop(socket, "default_value", text="", slider=True)
                done.add(socket.name)

    if group_node is None:
        return
    col = split(layout)
    for semantic in slot.semantics:
        for socket_name, label in SLOT_PARAMETERS.get(semantic, ()):
            socket = group_node.inputs.get(socket_name)
            if socket is None or socket.is_linked or socket_name in done:
                continue
            if socket_name == nodegroup.BASE_TINT:
                col.prop(socket, "default_value", text=label)
                state = getattr(material, "livemat", None)
                if state is not None:
                    col.prop(state, "tint_mask")
            else:
                col.prop(socket, "default_value", text=label, slider=True)
    if slot.id == "detail_normal" and image is not None:
        mapping = builder.detail_mapping(material)
        if mapping is not None:
            col.prop(mapping.inputs["Scale"], "default_value", index=0, text="Tiling X")
            col.prop(mapping.inputs["Scale"], "default_value", index=1, text="Y")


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


def set_thumbnail(item, preset):
    """icon_value of a set's base color texture (or its first file), like a layer thumbnail."""
    files = {entry.slot: entry.path for entry in item.files}
    slot = None
    if preset is not None:
        slot = preset.slot_for("base_color") or preset.slot_for("diffuse")
    path = files.get(slot.id) if slot is not None else None
    return thumbs.file_icon(path or next(iter(files.values()), None))


class LIVEMAT_UL_sets(bpy.types.UIList):
    """Texture sets like a layer stack: build tick, thumbnail, name, then the material it builds."""

    def draw_item(self, _context, layout, data, item, _icon, _active, _property):
        preset = registry.get(item.preset or data.scanned_preset)
        row = layout.row(align=True)
        row.prop(item, "include", text="")
        names = row.split(factor=0.5, align=True)
        names.label(text=item.name, icon_value=set_thumbnail(item, preset))
        target = names.row()
        target.enabled = item.material is not None
        target.label(text=item.material.name if item.material else "New material")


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
