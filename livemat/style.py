# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 Tom Berczeller

"""One look for every LiveMat panel, close to Blender's own Properties editor.

- One row height everywhere. A section has at most one accent (primary) button.
- One gap, between groups only.
- Blender's own monochrome icons; color is kept for the RGBA channel chips and the side tabs.
- Labels on the left and controls on the right (property split), so columns line up.
- Explanations live in tooltips, not in gray text rows. Only problems get a row.
"""

GAP = 0.5  # separator factor between groups inside a section
LABEL = 0.4  # width of the label column, as in Blender's property split

# Header icons, from Blender's set so every header reads the same.
SECTION_ICONS = {
    "source": "FILE_FOLDER",
    "sets": "TEXTURE",
    "textures": "IMAGE_DATA",
    "normals": "NORMALS_FACE",
    "blend": "NODE_MATERIAL",
    "layers": "RENDERLAYERS",
    "fill": "SNAP_FACE",
    "selection": "RESTRICT_SELECT_OFF",
    "export": "EXPORT",
    "templates": "PRESET",
}


def section(layout, title, icon, key=None, closed=False):
    """A collapsible section. Returns the column to draw into, or None while it's closed."""
    header, body = layout.panel(f"livemat_{key or title.lower().replace(' ', '_')}", default_closed=closed)
    if isinstance(icon, int):
        header.label(text=title, icon_value=icon)  # a thumbnail
    else:
        header.label(text=title, icon=SECTION_ICONS.get(icon, icon))
    if body is None:
        return None
    return body.column()


def subsection(layout, title, key, icon="NONE", closed=False):
    """A nested dropdown inside a section. None while it's closed."""
    header, body = layout.panel(f"livemat_{key}", default_closed=closed)
    header.label(text=title, icon=icon)
    return body.column() if body is not None else None


def end_section(body):
    """Kept for callers: sections end flush, Blender spaces the panels itself."""


def gap(layout):
    layout.separator(factor=GAP)


def primary(layout):
    """A full-width row for the section's one main action, in the theme's accent color."""
    row = layout.row(align=True)
    row.active_default = True
    return row


def split(layout):
    """A column with labels on the left and controls on the right."""
    col = layout.column()
    col.use_property_split = True
    col.use_property_decorate = False
    return col


def labeled(layout, label):
    """A row whose label sits in the left column, lined up with property-split rows."""
    row = layout.split(factor=LABEL, align=True)
    left = row.row()
    left.alignment = "RIGHT"
    left.label(text=label)
    return row.row(align=True)


def problem(layout, text):
    """The one kind of text row kept: something the user needs to fix."""
    row = layout.row()
    row.alert = True
    row.label(text=text, icon="ERROR")
    return row
