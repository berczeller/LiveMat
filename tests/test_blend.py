"""Blend: layers, Edit Mode tools, edge angle, saved selections and export."""

import math
import os
import unittest

import bmesh
import bpy
import numpy as np

import livemat
from livemat.blend import composite, data, export


def final_values(mesh, channel="R"):
    """Raw byte values (0-255) of one channel of the final mask, per corner."""
    attribute = mesh.color_attributes[data.FINAL]
    values = np.zeros(len(attribute.data) * 4, dtype=np.float32)
    attribute.data.foreach_get("color_srgb", values)
    return np.rint(values[data.CHANNELS.index(channel)::4] * 255).astype(int)


class CompositeMathTest(unittest.TestCase):
    def test_blend_modes(self):
        below = np.array([0.5], dtype=np.float32)
        value = np.array([0.8], dtype=np.float32)
        full = np.array([1.0], dtype=np.float32)
        expected = {"NORMAL": 0.8, "ADD": 1.0, "SUBTRACT": 0.0, "MULTIPLY": 0.4, "MAX": 0.8, "MIN": 0.5}
        for mode, want in expected.items():
            self.assertAlmostEqual(float(composite.blend(below, value, full, mode)[0]), want, places=5, msg=mode)

    def test_top_layer_wins_and_coverage_lets_lower_show(self):
        count = 2
        bottom = (np.array([0.2, 0.2]), np.array([1.0, 1.0]), 1.0, "NORMAL")
        top = (np.array([0.9, 0.9]), np.array([1.0, 0.0]), 1.0, "NORMAL")
        result = composite.channel(0.0, [top, bottom], count)  # listed top first
        self.assertAlmostEqual(float(result[0]), 0.9, places=5)
        self.assertAlmostEqual(float(result[1]), 0.2, places=5)


class BlendTestBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        livemat.register()

    @classmethod
    def tearDownClass(cls):
        livemat.unregister()

    def setUp(self):
        for obj in list(bpy.data.objects):
            bpy.data.objects.remove(obj)
        bpy.ops.mesh.primitive_cube_add()
        self.obj = bpy.context.active_object
        self.mesh = self.obj.data
        self.tool = bpy.context.scene.livemat_blend_tool
        self.tool.smooth = False
        self.tool.use_seed = True
        self.tool.value = 0.5
        bpy.ops.livemat.blend_start()

    def tearDown(self):
        if bpy.context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        for collection in (bpy.data.objects, bpy.data.meshes):
            for block in list(collection):
                collection.remove(block)

    def edit_select_faces(self, indices):
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.context.tool_settings.mesh_select_mode = (False, False, True)
        bm = bmesh.from_edit_mesh(self.mesh)
        bm.faces.ensure_lookup_table()
        for face in bm.faces:
            face.select_set(False)
        for index in indices:
            bm.faces[index].select_set(True)
        bm.select_flush_mode()
        bmesh.update_edit_mesh(self.mesh)

    def leave_edit(self):
        bpy.ops.object.mode_set(mode="OBJECT")

    def corners_of_face(self, index):
        polygon = self.mesh.polygons[index]
        return list(range(polygon.loop_start, polygon.loop_start + polygon.loop_total))


class MaskStartTest(BlendTestBase):
    def test_start_makes_the_mask_first_and_active(self):
        colors = self.mesh.color_attributes
        self.assertEqual(colors[0].name, data.FINAL)
        self.assertEqual(colors.active_color_name, data.FINAL)
        self.assertEqual((colors[0].data_type, colors[0].domain), ("BYTE_COLOR", "CORNER"))
        self.assertEqual(export.issues(self.mesh), [])


class ImportedColorsTest(BlendTestBase):
    def setUp(self):
        super().setUp()
        bpy.ops.mesh.primitive_cube_add()
        self.obj = bpy.context.object
        self.mesh = self.obj.data
        self.colors = self.mesh.color_attributes

    def add(self, name="Col", kind="BYTE_COLOR", domain="CORNER"):
        attr = self.colors.new(name, kind, domain)
        for i, item in enumerate(attr.data):
            if kind == "BYTE_COLOR":
                item.color_srgb = (i / 32, 0.2, 0.5, 0.8)
            else:
                item.color = (i / 32, -0.25, 1.3, 0.7654321)
        return self.read(name)

    def read(self, name="Col"):
        attr = self.colors[name]
        field = "color" if attr.data_type == "FLOAT_COLOR" else "color_srgb"
        return np.array([getattr(item, field)[:] for item in attr.data], dtype=np.float32)

    def test_new_colors_override_previous_mesh_mode(self):
        self.add()
        self.assertEqual(data.editor_mode(self.mesh, "TEXTURE"), "VERTEX")
        bpy.ops.livemat.blend_mode(mode="TEXTURE")
        self.assertEqual(data.editor_mode(self.mesh, "VERTEX"), "TEXTURE")
        bpy.ops.livemat.blend_mode(mode="VERTEX")

    def test_no_initialization_or_shader_needed(self):
        original = self.add()
        self.assertEqual(data.color_name(self.mesh), "Col")
        bpy.ops.livemat.blend_view(mode="COLORS")
        bpy.ops.livemat.blend_start()
        self.assertEqual(self.colors.keys(), ["Col"])
        self.assertIsNone(self.obj.active_material)
        self.assertIsNone(data.stack_for(self.mesh))
        np.testing.assert_array_equal(original, self.read())

    def test_reimported_mask_preview_and_fill(self):
        import tempfile

        original = self.add(data.FINAL)
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "mask.fbx")
            bpy.ops.export_scene.fbx(filepath=path, use_selection=True)
            before = set(bpy.data.objects)
            bpy.ops.import_scene.fbx(filepath=path)
            self.obj = next(o for o in bpy.data.objects if o not in before and o.type == "MESH")
            bpy.context.view_layer.objects.active = self.obj
            self.mesh = self.obj.data
            self.colors = self.mesh.color_attributes
        self.assertEqual(data.color_name(self.mesh), data.FINAL)
        for mode in ("COLORS", "CHANNEL", "MATERIAL"):
            bpy.ops.livemat.blend_view(mode=mode)
            self.mesh.livemat_blend.channel = "A"
            np.testing.assert_array_equal(original, self.read(data.FINAL))
        self.edit_select_faces([0])
        bpy.ops.livemat.blend_fill(action="ERASE")
        self.leave_edit()
        after = self.read(data.FINAL)
        np.testing.assert_array_equal(original[:, :3], after[:, :3])
        self.assertEqual(np.count_nonzero(after[:, 3] == 0), 4)
        bpy.ops.livemat.color_reset()
        np.testing.assert_array_equal(original, self.read(data.FINAL))

    def test_all_storage_formats(self):
        for domain in ("POINT", "CORNER"):
            for kind in ("BYTE_COLOR", "FLOAT_COLOR"):
                with self.subTest(domain=domain, kind=kind):
                    name = kind + domain
                    original = self.add(name, kind, domain)
                    bpy.ops.livemat.color_select(attribute=name)
                    self.edit_select_faces([0])
                    bpy.ops.livemat.blend_fill(action="SET")
                    self.leave_edit()
                    attr = self.colors[name]
                    self.assertEqual((attr.domain, attr.data_type), (domain, kind))
                    edited = self.read(name)
                    changed = set(np.flatnonzero(edited[:, 0] != original[:, 0]))
                    poly = self.mesh.polygons[0]
                    self.assertEqual(changed, set(poly.vertices if domain == "POINT" else poly.loop_indices))
                    np.testing.assert_array_equal(edited[:, 1:], original[:, 1:])
                    data.active_layer(self.mesh).visible = False
                    np.testing.assert_array_equal(original, self.read(name))
                    data.active_layer(self.mesh).visible = True
                    bpy.ops.livemat.color_reset(flatten=True)
                    self.assertIsNone(data.active_layer(self.mesh))
                    np.testing.assert_array_equal(edited, self.read(name))
                    bpy.ops.livemat.color_reset(flatten=False)
                    np.testing.assert_array_equal(original, self.read(name))

    def test_independent_stacks_and_export_order(self):
        from livemat.blend import fill_tool

        original = self.add()
        self.add("Wind")
        default = self.colors.default_color_name
        fill_tool.apply(self.mesh, [0], 0.7)
        first = self.read()
        bpy.ops.livemat.color_select(attribute="Wind")
        self.assertIsNone(data.active_layer(self.mesh))
        fill_tool.apply(self.mesh, [1], 0.3)
        second = self.read("Wind")
        bpy.ops.livemat.color_select(attribute="Col")
        np.testing.assert_array_equal(first, self.read())
        self.assertIsNotNone(data.active_layer(self.mesh))
        bpy.ops.livemat.color_reset()
        np.testing.assert_array_equal(original, self.read())
        np.testing.assert_array_equal(second, self.read("Wind"))
        self.assertEqual(self.colors.keys(), ["Col", "Wind"])
        self.assertEqual(self.colors.default_color_name, default)

    def test_preview_and_paint_names_are_not_reserved(self):
        original = self.add(data.VIEW)
        paint = self.add(data.PAINT)
        bpy.ops.livemat.blend_view(mode="CHANNEL")
        self.assertEqual(data.color_name(self.mesh), data.VIEW)
        bpy.ops.livemat.blend_view(mode="MATERIAL")
        bpy.ops.livemat.blend_brush()
        bpy.ops.livemat.blend_paint_done()
        np.testing.assert_array_equal(original, self.read(data.VIEW))
        np.testing.assert_array_equal(paint, self.read(data.PAINT))
        self.assertEqual(self.colors.keys(), [data.VIEW, data.PAINT])

    def test_point_brush_and_restore(self):
        from livemat.blend import paint

        original = self.add("Tint", "FLOAT_COLOR", "POINT")
        self.mesh.livemat_blend.channel = "A"
        bpy.ops.livemat.blend_brush()
        self.colors[data.PAINT].data[0].color_srgb = (1, 1, 1, 1)
        self.assertTrue(paint.sync(self.mesh))
        bpy.ops.livemat.blend_paint_done()
        after = self.read("Tint")
        np.testing.assert_array_equal(original[:, :3], after[:, :3])
        self.assertEqual(after[self.mesh.loops[0].vertex_index, 3], 1.0)
        self.assertEqual(np.count_nonzero(original[:, 3] != after[:, 3]), 1)
        bpy.ops.livemat.color_reset()
        np.testing.assert_array_equal(original, self.read("Tint"))

    def test_unbaked_generator_and_safe_cleanup(self):
        original = self.add()
        other = self.add("LiveMat Bake", "FLOAT_COLOR")
        bpy.ops.livemat.blend_layer_add(kind="GENERATOR", generator="AO")
        np.testing.assert_array_equal(original, self.read())
        data.active_layer(self.mesh).samples = 2
        bpy.ops.livemat.blend_bake()
        self.assertTrue(data.active_layer(self.mesh).baked)
        np.testing.assert_array_equal(other, self.read("LiveMat Bake"))
        bpy.ops.livemat.color_reset()
        np.testing.assert_array_equal(original, self.read())

    def test_switch_during_solo_and_restore_in_edit_mode(self):
        original = self.add()
        second = self.add("Wind")
        self.edit_select_faces([0])
        bpy.ops.livemat.blend_view(mode="CHANNEL")
        bpy.ops.livemat.color_select(attribute="Wind")
        bpy.ops.livemat.blend_fill(action="SET")
        self.assertEqual(data.color_name(self.mesh), "Wind")
        self.assertEqual(bpy.ops.livemat.color_reset(), {"FINISHED"})
        self.assertEqual(bpy.context.mode, "EDIT_MESH")
        bpy.ops.livemat.blend_view(mode="MATERIAL")
        self.leave_edit()
        np.testing.assert_array_equal(original, self.read())
        np.testing.assert_array_equal(second, self.read("Wind"))
        self.assertEqual(self.colors.active_color_name, "Wind")

    def test_point_fbx(self):
        self.add(domain="POINT")
        passed, message = export.round_trip(bpy.context, self.obj)
        self.assertTrue(passed, message)


class FillTest(BlendTestBase):
    def test_set_on_faces_writes_raw_bytes_on_their_corners(self):
        self.edit_select_faces([0])
        bpy.ops.livemat.blend_fill(action="SET")
        self.leave_edit()
        values = final_values(self.mesh)
        inside = self.corners_of_face(0)
        self.assertTrue(all(values[i] == 128 for i in inside))
        self.assertEqual(int(sum(values[i] for i in range(len(values)) if i not in inside)), 0)

    def test_smooth_spreads_to_neighbor_corners(self):
        self.tool.smooth = True
        self.edit_select_faces([0])
        bpy.ops.livemat.blend_fill(action="SET")
        self.leave_edit()
        values = final_values(self.mesh)
        # The face's 4 vertices each touch 3 faces of the cube: 12 corners.
        self.assertEqual(int(np.count_nonzero(values == 128)), 12)

    def test_other_channels_are_untouched(self):
        self.edit_select_faces([0, 1])
        bpy.ops.livemat.blend_fill(action="SET")
        self.mesh.livemat_blend.channel = "G"
        bpy.ops.livemat.blend_fill(action="ERASE")
        self.leave_edit()
        self.assertEqual(int(np.count_nonzero(final_values(self.mesh, "R") == 128)), 8)
        self.assertEqual(int(final_values(self.mesh, "G").sum()), 0)
        self.assertEqual(int(final_values(self.mesh, "B").sum()), 0)

    def test_clear_lets_the_layer_below_show(self):
        self.edit_select_faces([0])
        bpy.ops.livemat.blend_fill(action="SET")
        self.leave_edit()
        bpy.ops.livemat.blend_layer_add()  # layer list changes happen in Object Mode
        self.edit_select_faces([0])
        self.tool.value = 1.0
        bpy.ops.livemat.blend_fill(action="SET")
        bpy.ops.livemat.blend_fill(action="CLEAR")
        self.leave_edit()
        values = final_values(self.mesh)
        self.assertTrue(all(values[i] == 128 for i in self.corners_of_face(0)))

    def test_randomize_per_element_is_constant_per_island_and_repeatable(self):
        self.leave_edit() if bpy.context.mode != "OBJECT" else None
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.mesh.duplicate_move(TRANSFORM_OT_translate={"value": (3, 0, 0)})
        bpy.ops.mesh.select_all(action="SELECT")
        self.tool.random_per = "ELEMENT"
        self.tool.seed = 7
        bpy.ops.livemat.blend_fill(action="RANDOMIZE")
        self.leave_edit()
        first = final_values(self.mesh)
        half = len(first) // 2
        self.assertEqual(len(set(first[:half])), 1)
        self.assertEqual(len(set(first[half:])), 1)
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.livemat.blend_fill(action="RANDOMIZE")
        self.leave_edit()
        self.assertTrue(np.array_equal(first, final_values(self.mesh)))

    def test_per_edge_needs_edge_mode(self):
        self.edit_select_faces([0])
        self.tool.random_per = "EDGE"
        result = bpy.ops.livemat.blend_fill(action="RANDOMIZE")
        self.assertEqual(result, {"CANCELLED"})

    def test_layer_opacity_and_visibility_recomposite(self):
        self.edit_select_faces([0])
        self.tool.value = 1.0
        bpy.ops.livemat.blend_fill(action="SET")
        self.leave_edit()
        layer = self.mesh.livemat_blend.layers_r[0]
        layer.opacity = 0.5
        self.assertEqual(int(final_values(self.mesh)[self.corners_of_face(0)[0]]), 128)
        layer.visible = False
        self.assertEqual(int(final_values(self.mesh).sum()), 0)


class EdgeAngleTest(BlendTestBase):
    def run_angle(self, kind, target, low=30, high=180):
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="DESELECT")
        self.tool.angle_kind = kind
        self.tool.angle_min = math.radians(low)
        self.tool.angle_max = math.radians(high)
        bpy.ops.livemat.blend_select_angle(target=target)
        bm = bmesh.from_edit_mesh(self.mesh)
        return bm

    def test_cube_edges_are_all_convex(self):
        bm = self.run_angle("CONVEX", "EDGE")
        self.assertEqual(sum(e.select for e in bm.edges), 12)

    def test_no_concave_edges_on_a_cube(self):
        bm = self.run_angle("CONCAVE", "EDGE")
        self.assertEqual(sum(e.select for e in bm.edges), 0)

    def test_angle_range_excludes_right_angles(self):
        bm = self.run_angle("BOTH", "EDGE", low=100, high=180)
        self.assertEqual(sum(e.select for e in bm.edges), 0)

    def test_faces_on_both_sides(self):
        bm = self.run_angle("CONVEX", "FACE")
        self.assertEqual(sum(f.select for f in bm.faces), 6)
        self.assertEqual(tuple(bpy.context.tool_settings.mesh_select_mode), (False, False, True))


class SelectionSetTest(BlendTestBase):
    def selected_faces(self):
        bm = bmesh.from_edit_mesh(self.mesh)
        return sorted(f.index for f in bm.faces if f.select)

    def test_save_and_click_to_reselect(self):
        self.edit_select_faces([0, 2])
        bpy.ops.livemat.blend_set_add()
        self.edit_select_faces([5])
        bpy.ops.livemat.blend_set_add()
        state = self.mesh.livemat_blend
        self.assertEqual([s.count for s in state.sets], [2, 1])
        state.active_set = 0  # clicking the first item in the list
        self.assertEqual(self.selected_faces(), [0, 2])
        bpy.ops.livemat.blend_set_select(index=1)
        self.assertEqual(self.selected_faces(), [5])

    def test_sets_survive_object_mode(self):
        self.edit_select_faces([3])
        bpy.ops.livemat.blend_set_add()
        self.leave_edit()
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="DESELECT")
        bpy.ops.livemat.blend_set_select(index=0)
        self.assertEqual(self.selected_faces(), [3])

    def test_combine(self):
        self.edit_select_faces([0, 1])
        bpy.ops.livemat.blend_set_add()
        self.edit_select_faces([1, 2])
        bpy.ops.livemat.blend_set_add()
        state = self.mesh.livemat_blend
        for item in state.sets:
            item.pick = True
        self.tool.combine = "INTERSECT"
        bpy.ops.livemat.blend_set_combine()
        self.assertEqual(state.sets[2].count, 1)
        bpy.ops.livemat.blend_set_select(index=2)
        self.assertEqual(self.selected_faces(), [1])


class ViewTest(BlendTestBase):
    def test_channel_view_is_grayscale_and_material_view_cleans_up(self):
        self.edit_select_faces([0])
        bpy.ops.livemat.blend_fill(action="SET")
        self.leave_edit()
        bpy.ops.livemat.blend_view(mode="CHANNEL")
        view = self.mesh.color_attributes[data.VIEW]
        self.assertEqual(self.mesh.color_attributes.active_color_name, data.VIEW)
        corner = self.corners_of_face(0)[0]
        self.assertEqual(tuple(round(v, 3) for v in view.data[corner].color_srgb), (0.502, 0.502, 0.502, 1.0))
        bpy.ops.livemat.blend_view(mode="MATERIAL")
        self.assertNotIn(data.VIEW, self.mesh.color_attributes)
        self.assertEqual(self.mesh.color_attributes.active_color_name, data.FINAL)


class ExportTest(BlendTestBase):
    def test_other_color_attribute_first_is_flagged_and_fixed(self):
        bpy.ops.object.mode_set(mode="OBJECT")
        for obj in list(bpy.data.objects):
            bpy.data.objects.remove(obj)
        bpy.ops.mesh.primitive_cube_add()
        obj = bpy.context.active_object
        old = obj.data.color_attributes.new("Col", "BYTE_COLOR", "POINT")
        for item in old.data:
            item.color_srgb = (0.25, 0.5, 0.75, 1.0)
        obj.data.color_attributes.new(data.FINAL, "BYTE_COLOR", "CORNER")
        obj.data.color_attributes.new("Tint", "FLOAT_COLOR", "POINT")
        bpy.ops.livemat.color_select(attribute=data.FINAL)
        self.assertTrue(export.issues(obj.data))
        bpy.ops.livemat.blend_move_first()
        self.assertEqual(export.issues(obj.data), [])
        self.assertEqual(obj.data.color_attributes.keys(), [data.FINAL, "Col", "Tint"])
        kept = obj.data.color_attributes["Col"]
        self.assertEqual(kept.domain, "POINT")
        self.assertEqual(tuple(round(v, 3) for v in kept.data[0].color_srgb), (0.251, 0.502, 0.749, 1.0))

    def test_round_trip_keeps_values(self):
        self.edit_select_faces([0, 3])
        bpy.ops.livemat.blend_fill(action="SET")
        self.leave_edit()
        objects = len(bpy.data.objects)
        passed, message = export.round_trip(bpy.context, self.obj)
        self.assertTrue(passed, message)
        self.assertEqual(len(bpy.data.objects), objects)


class ShellTest(BlendTestBase):
    def test_tabs(self):
        wm = bpy.context.window_manager
        self.assertEqual(wm.livemat_tab, "BUILD")
        wm.livemat_tab = "BLEND"
        wm.livemat_tab = "TEMPLATES"
        self.assertTrue(hasattr(bpy.types, "LIVEMAT_PT_view3d"))
        self.assertFalse(hasattr(bpy.types, "LIVEMAT_PT_view3d_material"))


class EditModeLayersTest(BlendTestBase):
    """The layer stack works in Edit Mode. A layer exists while its data does, so Edit Mode undo,
    which restores mesh data but not the list, can't leave the two out of step."""

    def edit_layer_data(self, uid, add):
        bm = bmesh.from_edit_mesh(self.mesh)
        name = data.layer_attribute(uid)
        if add:
            bm.loops.layers.float_vector.new(name)
        else:
            bm.loops.layers.float_vector.remove(bm.loops.layers.float_vector[name])

    def test_add_remove_and_move_in_edit_mode(self):
        self.edit_select_faces([0])
        self.assertEqual(bpy.ops.livemat.blend_layer_add(), {"FINISHED"})
        self.assertEqual(bpy.ops.livemat.blend_layer_add(), {"FINISHED"})
        top, below = self.mesh.livemat_blend.layers_r[0], self.mesh.livemat_blend.layers_r[1]
        top_uid, below_uid = top.uid, below.uid
        self.assertEqual(data.live_indices(self.mesh, "R"), [0, 1])
        self.assertEqual(bpy.ops.livemat.blend_layer_move(direction="DOWN"), {"FINISHED"})
        self.assertEqual(self.mesh.livemat_blend.layers_r[1].uid, top_uid)
        self.assertEqual(bpy.ops.livemat.blend_layer_remove(), {"FINISHED"})
        self.assertEqual([self.mesh.livemat_blend.layers_r[i].uid for i in data.live_indices(self.mesh, "R")], [below_uid])
        self.leave_edit()
        self.assertEqual([self.mesh.livemat_blend.layers_r[i].uid for i in data.live_indices(self.mesh, "R")], [below_uid])

    def test_undone_removal_brings_the_layer_back_with_its_settings(self):
        self.edit_select_faces([0])
        bpy.ops.livemat.blend_layer_add()
        layer = self.mesh.livemat_blend.layers_r[0]
        layer.opacity = 0.25
        uid = layer.uid
        bpy.ops.livemat.blend_layer_remove()
        self.assertIsNone(data.active_layer(self.mesh))
        self.edit_layer_data(uid, add=True)  # what Edit Mode undo does: the data comes back, the list is untouched
        self.assertEqual(data.live_indices(self.mesh, "R"), [0])
        self.assertAlmostEqual(self.mesh.livemat_blend.layers_r[0].opacity, 0.25)

    def test_undone_addition_hides_the_layer(self):
        self.edit_select_faces([0])
        bpy.ops.livemat.blend_layer_add()
        uid = self.mesh.livemat_blend.layers_r[0].uid
        self.edit_layer_data(uid, add=False)  # Edit Mode undo of the addition
        self.assertEqual(data.live_indices(self.mesh, "R"), [])
        bpy.ops.livemat.blend_fill(action="SET")  # a fill makes a fresh layer instead of writing into the undone one
        live = data.live_indices(self.mesh, "R")
        self.assertEqual(len(live), 1)
        self.assertNotEqual(self.mesh.livemat_blend.layers_r[live[0]].uid, uid)

    def test_bake_from_edit_mode_comes_back(self):
        self.edit_select_faces([0])
        bpy.ops.livemat.blend_layer_add(kind="GENERATOR", generator="EDGES")
        self.assertEqual(bpy.ops.livemat.blend_bake(), {"FINISHED"})
        self.assertEqual(bpy.context.mode, "EDIT_MESH")
        self.leave_edit()
        self.assertTrue(np.all(final_values(self.mesh) == 255))

    def test_paint_from_edit_mode_returns_to_edit_mode(self):
        self.edit_select_faces([0])
        bpy.ops.livemat.blend_layer_add(kind="PAINT")
        self.assertEqual(bpy.ops.livemat.blend_paint(), {"FINISHED"})
        self.assertEqual(bpy.context.mode, "PAINT_VERTEX")
        self.assertEqual(self.mesh.color_attributes.active_color_name, data.PAINT)
        self.assertEqual(bpy.ops.livemat.blend_paint_done(), {"FINISHED"})
        self.assertEqual(bpy.context.mode, "EDIT_MESH")


class BrushTest(BlendTestBase):
    """The LiveMat brush: Blender's paint brushes set up from the Blend tab."""

    def tearDown(self):
        super().tearDown()
        from livemat.blend import brush

        for name in brush.NAMES.values():
            if name in bpy.data.brushes:
                bpy.data.brushes.remove(bpy.data.brushes[name])

    def test_square_tip_fits_the_circle(self):
        from livemat.blend import brush

        tip = brush.tip_pixels("SQUARE", 1.0, size=64)[..., 3]
        self.assertEqual(tip.shape, (64, 64))
        self.assertAlmostEqual(float(tip[32, 32]), 1.0)
        self.assertEqual(float(tip[0, 0]), 0.0)  # brush corners stay clear: the round falloff would cut them
        self.assertEqual(float(tip[32, 2]), 0.0)
        side = int(np.count_nonzero(tip[32] > 0.5))
        self.assertAlmostEqual(side / 64, 1 / math.sqrt(2), delta=0.05)
        soft = brush.tip_pixels("SQUARE", 0.0, size=64)[..., 3]
        self.assertLess(float(soft[32, 20]), 1.0)  # softness fades in from the edge

    def test_image_tip_reads_brightness(self):
        from livemat.blend import brush

        image = bpy.data.images.new("alpha", 4, 4, alpha=True)
        pixels = np.zeros((4, 4, 4), dtype=np.float32)
        pixels[..., 3] = 1.0
        pixels[:, :2, :3] = 1.0  # left half white
        image.pixels.foreach_set(pixels.ravel())
        tip = brush.tip_pixels("IMAGE", 1.0, image=image, size=8)
        self.assertTrue(np.allclose(tip[:, :4, 3], 1.0))
        self.assertTrue(np.allclose(tip[:, 4:, 3], 0.0))
        bpy.data.images.remove(image)

    def test_hardness_curve(self):
        from livemat.blend import brush

        b = brush.ensure("VERTEX_PAINT")
        brush.set_hardness(b, 0.8)
        points = [tuple(round(v, 3) for v in p.location) for p in b.curve_distance_falloff.curves[0].points]
        self.assertEqual(points, [(0.0, 1.0), (0.8, 1.0), (1.0, 0.0)])  # from the center (x 0) to the edge
        brush.set_hardness(b, 1.0)
        self.assertEqual(b.curve_distance_falloff_preset, "CONSTANT")

    def test_sync_copies_the_settings(self):
        from livemat.blend import brush

        tool = bpy.context.scene.livemat_blend_tool
        tool.brush_size, tool.brush_opacity, tool.brush_mode, tool.brush_tip = 33, 0.4, "ERASE", "SQUARE"
        b = brush.sync(bpy.context, "TEXTURE_PAINT")
        self.assertIsNotNone(b.asset_data)  # activatable
        self.assertEqual((b.size, round(b.strength, 3)), (33, 0.4))
        self.assertEqual(tuple(b.color), (0.0, 0.0, 0.0))  # Erase paints black
        self.assertEqual(tuple(b.secondary_color), (1.0, 1.0, 1.0))  # Ctrl swaps back to white
        self.assertEqual(b.texture.image.name, brush.TIP)
        tool.brush_tip, tool.brush_mode = "ROUND", "PAINT"
        b = brush.sync(bpy.context, "TEXTURE_PAINT")
        self.assertIsNone(b.texture)
        self.assertEqual(tuple(b.color), (1.0, 1.0, 1.0))

    def test_painting_keeps_the_mask_in_color(self):
        from livemat.blend import paint

        state = self.mesh.livemat_blend
        state.channel = "G"
        self.edit_select_faces([0])
        bpy.ops.livemat.blend_fill(action="SET")  # G = 0.5 on face 0
        self.leave_edit()
        state.channel = "R"
        bpy.ops.livemat.blend_layer_add(kind="PAINT")
        self.assertEqual(bpy.ops.livemat.blend_paint(), {"FINISHED"})
        self.assertEqual(paint.tint(self.mesh), (1.0, 0.0, 0.0))  # the brush paints red on R
        attribute = self.mesh.color_attributes[data.PAINT]
        values = np.zeros(len(attribute.data) * 4, dtype=np.float32)
        attribute.data.foreach_get("color_srgb", values)
        values = values.reshape(-1, 4)
        corners = self.corners_of_face(0)
        self.assertTrue(np.allclose(values[corners, 1], 0.5, atol=0.01))  # G shows in the Paint attribute
        # A red stroke on face 0 becomes the R layer's coverage there, and G is left alone.
        values[corners, 0] = 1.0
        attribute.data.foreach_set("color_srgb", values.ravel())
        paint.sync(self.mesh)
        bpy.ops.livemat.blend_paint_done()
        final = final_values(self.mesh, "R")
        self.assertTrue(all(final[i] == 255 for i in corners))
        self.assertTrue(all(final_values(self.mesh, "G")[i] == 128 for i in corners))

    def test_channel_view_paints_gray(self):
        from livemat.blend import paint

        self.mesh.livemat_blend.view_channel = "R"
        bpy.ops.livemat.blend_layer_add(kind="PAINT")
        bpy.ops.livemat.blend_paint()
        self.assertEqual(paint.tint(self.mesh), (1.0, 1.0, 1.0))
        bpy.ops.livemat.blend_paint_done()
        self.mesh.livemat_blend.view_channel = ""

    def test_paint_with_brush_adds_a_paint_layer(self):
        self.edit_select_faces([0])
        bpy.ops.livemat.blend_fill(action="SET")  # the active layer is a Fill layer
        self.assertEqual(bpy.ops.livemat.blend_brush(), {"FINISHED"})
        self.assertEqual(bpy.context.mode, "PAINT_VERTEX")
        layer = data.active_layer(self.mesh)
        self.assertEqual((layer.kind, layer.name), ("PAINT", "Brush"))
        self.assertEqual(self.mesh.livemat_blend.painting, layer.uid)
        self.assertEqual(bpy.ops.livemat.blend_paint_done(), {"FINISHED"})
        self.assertEqual(bpy.context.mode, "EDIT_MESH")


class ReviewRegressionTest(BlendTestBase):
    def test_new_layers_get_their_own_data(self):
        bpy.ops.livemat.blend_layer_add()
        bpy.ops.livemat.blend_layer_add()
        uids = [layer.uid for layer in self.mesh.livemat_blend.layers_r]
        self.assertEqual(data.present(self.mesh), {data.layer_attribute(uid) for uid in uids})

    def test_channel_view_follows_the_picked_channel(self):
        self.edit_select_faces([0])
        self.tool.value = 1.0
        bpy.ops.livemat.blend_fill(action="SET")
        self.leave_edit()
        bpy.ops.livemat.blend_view(mode="CHANNEL")
        self.mesh.livemat_blend.channel = "G"
        view = self.mesh.color_attributes[data.VIEW]
        self.assertEqual(round(view.data[self.corners_of_face(0)[0]].color_srgb[0], 3), 0.0)

    def test_round_trip_with_topology_modifiers(self):
        self.edit_select_faces([0])
        bpy.ops.livemat.blend_fill(action="SET")
        self.leave_edit()
        self.obj.modifiers.new("Triangulate", "TRIANGULATE")
        passed, message = export.round_trip(bpy.context, self.obj)
        self.assertTrue(passed, message)

    def test_smooth_per_polygon_gives_one_value_per_vertex(self):
        self.tool.smooth = True
        self.tool.random_per = "POLYGON"
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.context.tool_settings.mesh_select_mode = (True, False, False)
        bm = bmesh.from_edit_mesh(self.mesh)
        bm.faces.ensure_lookup_table()
        bm.verts.ensure_lookup_table()
        for vert in bm.verts:
            vert.select_set(False)
        lone = next(v for v in bm.verts if v not in bm.faces[0].verts)
        for vert in list(bm.faces[0].verts) + [lone]:
            vert.select_set(True)
        bmesh.update_edit_mesh(self.mesh)
        bpy.ops.livemat.blend_fill(action="RANDOMIZE")
        self.leave_edit()
        values = final_values(self.mesh)
        per_vertex = {}
        for corner, loop in enumerate(self.mesh.loops):
            if values[corner]:
                per_vertex.setdefault(loop.vertex_index, set()).add(int(values[corner]))
        self.assertTrue(per_vertex)
        self.assertTrue(all(len(found) == 1 for found in per_vertex.values()), per_vertex)

    def test_settings_on_a_mesh_without_mask_create_nothing(self):
        bpy.ops.mesh.primitive_plane_add()
        plane = bpy.context.active_object.data
        plane.livemat_blend.base[0] = 0.5
        self.assertNotIn(data.FINAL, plane.color_attributes)

    def test_view_attribute_is_flagged_for_export(self):
        bpy.ops.livemat.blend_view(mode="CHANNEL")
        self.assertTrue(any("Channel view" in problem for problem in export.issues(self.mesh)))
        bpy.ops.livemat.blend_view(mode="MATERIAL")
        self.assertEqual(export.issues(self.mesh), [])

    def test_no_faces_is_reported(self):
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.context.tool_settings.mesh_select_mode = (True, False, False)
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.mesh.delete(type="ONLY_FACE")
        bpy.ops.mesh.select_all(action="SELECT")
        self.assertEqual(bpy.ops.livemat.blend_fill(action="SET"), {"CANCELLED"})

    def test_undone_selection_keeps_the_current_selection(self):
        self.edit_select_faces([0])
        bpy.ops.livemat.blend_set_add()
        bm = bmesh.from_edit_mesh(self.mesh)
        bm.faces.layers.bool.remove(bm.faces.layers.bool[data.set_attribute(self.mesh.livemat_blend.sets[0].uid)])
        bmesh.update_edit_mesh(self.mesh)
        self.edit_select_faces([4])
        self.assertEqual(bpy.ops.livemat.blend_set_select(index=0), {"CANCELLED"})
        bm = bmesh.from_edit_mesh(self.mesh)
        self.assertEqual(sorted(f.index for f in bm.faces if f.select), [4])

    def test_orphaned_layer_data_is_cleaned_up(self):
        self.mesh.attributes.new(data.LAYER_PREFIX + "gone", "FLOAT_VECTOR", "CORNER")
        data.composite_mesh(self.mesh)
        self.assertNotIn(data.LAYER_PREFIX + "gone", self.mesh.attributes)


class LayerKindsTest(BlendTestBase):
    def add(self, kind, generator="AO"):
        if bpy.context.mode != "OBJECT":
            self.leave_edit()
        bpy.ops.livemat.blend_layer_add(kind=kind, generator=generator)
        return self.mesh.livemat_blend.layers_r[0]

    def test_paint_layer_strokes_become_coverage(self):
        layer = self.add("PAINT")
        layer.paint_value = 1.0
        from livemat.blend import paint

        paint.start(bpy.context, self.obj, layer)
        self.assertEqual(bpy.context.mode, "PAINT_VERTEX")
        self.assertEqual(self.mesh.color_attributes.active_color_name, data.PAINT)
        # A brush stroke: white on the corners of face 0.
        strokes = self.mesh.color_attributes[data.PAINT]
        for corner in self.corners_of_face(0):
            strokes.data[corner].color_srgb = (1.0, 1.0, 1.0, 1.0)
        self.assertTrue(paint.sync(self.mesh))
        values = final_values(self.mesh)
        self.assertTrue(all(values[i] == 255 for i in self.corners_of_face(0)))
        self.assertEqual(self.mesh.color_attributes.active_color_name, data.PAINT)  # still painting there
        bpy.ops.livemat.blend_paint_done()
        self.assertEqual(bpy.context.mode, "OBJECT")
        self.assertNotIn(data.PAINT, self.mesh.color_attributes)
        self.assertEqual(self.mesh.color_attributes.active_color_name, data.FINAL)
        self.assertTrue(all(final_values(self.mesh)[i] == 255 for i in self.corners_of_face(0)))

    def test_leaving_vertex_paint_another_way_keeps_strokes(self):
        layer = self.add("PAINT")
        from livemat.blend import paint

        paint.start(bpy.context, self.obj, layer)
        strokes = self.mesh.color_attributes[data.PAINT]
        strokes.data[0].color_srgb = (1.0, 1.0, 1.0, 1.0)
        bpy.ops.object.mode_set(mode="OBJECT")
        paint._tick()  # what the timer does after the mode change
        self.assertEqual(self.mesh.livemat_blend.painting, "")
        self.assertNotIn(data.PAINT, self.mesh.color_attributes)
        self.assertEqual(int(final_values(self.mesh)[0]), 255)

    def test_edge_wear_on_a_cube(self):
        layer = self.add("GENERATOR", "EDGES")
        self.assertTrue(bpy.ops.livemat.blend_bake.poll())
        bpy.ops.livemat.blend_bake()
        # Every cube corner touches 90 degree convex edges; levels 30..90 make that 1.
        self.assertTrue(np.all(final_values(self.mesh) == 255))
        layer.high = 1.0  # 90 degrees now sits halfway between 30 and 180 degrees
        values = final_values(self.mesh)
        self.assertTrue(np.all((values > 60) & (values < 120)), values[:4])

    def test_cycles_bakes_restore_the_scene(self):
        engine = bpy.context.scene.render.engine
        material = bpy.data.materials.new("Mine")
        self.mesh.materials.append(material)
        for generator in ("AO", "THICKNESS", "CURVATURE"):
            layer = self.add("GENERATOR", generator)
            layer.samples = 4
            self.assertEqual(bpy.ops.livemat.blend_bake(), {"FINISHED"}, generator)
            self.assertTrue(layer.baked)
        self.assertEqual(bpy.context.scene.render.engine, engine)
        self.assertEqual(self.mesh.materials[0], material)
        self.assertNotIn("LiveMat Bake", bpy.data.materials)
        self.assertNotIn("LiveMat Bake", self.mesh.color_attributes)
        self.assertEqual(self.mesh.color_attributes.active_color_name, data.FINAL)

    def test_ao_bake_is_bright_on_an_open_cube(self):
        layer = self.add("GENERATOR", "AO")
        layer.samples = 8
        bpy.ops.livemat.blend_bake()
        self.assertGreater(final_values(self.mesh).mean(), 200)  # nothing occludes a lone cube

    def test_fill_refuses_other_layer_kinds(self):
        self.add("PAINT")
        self.edit_select_faces([0])
        self.assertEqual(bpy.ops.livemat.blend_fill(action="SET"), {"CANCELLED"})


class PolygonFillTest(BlendTestBase):
    def picker(self):
        from livemat.blend import fill_tool

        return fill_tool.Picker(self.obj)

    def test_ray_picks_the_top_face(self):
        from mathutils import Vector

        picker = self.picker()
        index = picker.ray(Vector((0.2, 0.1, 5.0)), Vector((0.0, 0.0, -1.0)))
        self.assertGreater(self.mesh.polygons[index].normal.z, 0.9)

    def test_islands(self):
        from livemat.blend import fill_tool

        # Move face 0's UVs away: it becomes its own UV island, still connected in 3D.
        uv = self.mesh.uv_layers.active.data
        for corner in self.corners_of_face(0):
            uv[corner].uv = (uv[corner].uv[0] + 5.0, uv[corner].uv[1])
        mesh_islands, uv_islands = fill_tool.islands(self.mesh)
        self.assertEqual(len(set(mesh_islands)), 1)
        self.assertEqual(sum(1 for island in uv_islands if island == uv_islands[0]), 1)
        picker = self.picker()
        self.assertEqual(len(picker.expand([0], "MESH")), 6)
        self.assertEqual(picker.expand([0], "UV_ISLAND"), {0})
        self.assertEqual(len(picker.expand([1], "UV_ISLAND")), 5)
        self.assertEqual(picker.expand([0], "POLYGON"), {0})

    def test_rectangle_hit_tests_and_occlusion(self):
        from mathutils import Vector

        from livemat.blend import fill_tool

        picker = self.picker()
        # A top-down orthographic view: x, y in world units are the 2D coordinates.
        project = lambda point: (point.x, point.y)
        down = Vector((0.0, 0.0, -1.0))
        # A small rectangle around the middle holds the top and bottom face centers.
        center = fill_tool.polygons_in_rectangle(picker, project, (-0.1, -0.1, 0.1, 0.1), "CENTER", False, None, down)
        self.assertEqual(len(center), 2)
        visible = fill_tool.polygons_in_rectangle(picker, project, (-0.1, -0.1, 0.1, 0.1), "CENTER", True, None, down)
        self.assertEqual(len(visible), 1)  # the bottom face is hidden by the top one
        self.assertGreater(self.mesh.polygons[visible.pop()].normal.z, 0.9)
        # A rectangle over one corner touches the faces that meet there, but no face center.
        corner = fill_tool.polygons_in_rectangle(picker, project, (0.9, 0.9, 1.1, 1.1), "INTERSECT", False, None, down)
        self.assertEqual(len(corner), 4)
        self.assertEqual(fill_tool.polygons_in_rectangle(picker, project, (0.9, 0.9, 1.1, 1.1), "CENTER", False, None, down), set())

    def test_apply_and_clear(self):
        from livemat.blend import fill_tool

        fill_tool.apply(self.mesh, {0}, 0.5)
        values = final_values(self.mesh)
        self.assertTrue(all(values[i] == 128 for i in self.corners_of_face(0)))
        fill_tool.apply(self.mesh, {0}, 0.5, clear=True)
        self.assertEqual(int(final_values(self.mesh).sum()), 0)

    def test_works_in_edit_mode_only(self):
        from livemat.blend import fill_tool

        self.edit_select_faces([])
        fill_tool.apply(self.mesh, {3}, 1.0)  # Edit Mode writes go through bmesh
        self.leave_edit()
        values = final_values(self.mesh)
        self.assertTrue(all(values[i] == 255 for i in self.corners_of_face(3)))
        self.assertEqual(int(np.count_nonzero(values)), len(self.corners_of_face(3)))
        # The operator needs Edit Mode and a 3D Viewport; there's none headless, so both checks fail here.
        self.assertFalse(fill_tool.LIVEMAT_OT_blend_polygon_fill.poll(bpy.context))

    def test_hidden_faces_cant_be_picked(self):
        from mathutils import Vector

        self.edit_select_faces([])
        bm = bmesh.from_edit_mesh(self.mesh)
        bm.faces.ensure_lookup_table()
        top = max(bm.faces, key=lambda f: f.normal.z).index
        bm.faces[top].hide_set(True)
        bmesh.update_edit_mesh(self.mesh)
        picker = self.picker()
        index = picker.ray(Vector((0.2, 0.1, 5.0)), Vector((0.0, 0.0, -1.0)))
        self.assertNotEqual(index, top)  # the ray goes through to the bottom face
        self.assertNotIn(top, picker.expand([index], "MESH"))

    def test_controls_leave_the_keymap_alone(self):
        from types import SimpleNamespace

        from livemat.blend import fill_tool

        def event(kind, value="PRESS", **mods):
            flags = {name: mods.get(name, False) for name in ("alt", "ctrl", "shift", "oskey")}
            return SimpleNamespace(type=kind, value=value, **flags)

        # Maya-style navigation (Alt + mouse buttons) and the wheel belong to the keymap.
        for kind in ("LEFTMOUSE", "RIGHTMOUSE"):
            self.assertTrue(fill_tool.is_navigation(event(kind, alt=True)))
        self.assertTrue(fill_tool.is_navigation(event("MIDDLEMOUSE")))
        self.assertTrue(fill_tool.is_navigation(event("WHEELUPMOUSE")))
        self.assertFalse(fill_tool.is_navigation(event("LEFTMOUSE")))
        self.assertFalse(fill_tool.is_navigation(event("LEFTMOUSE", ctrl=True)))  # Ctrl+click clears
        # Only Esc and a plain right click end the tool: Alt+right drag dollies instead.
        self.assertTrue(fill_tool.is_finish(event("ESC")))
        self.assertTrue(fill_tool.is_finish(event("RIGHTMOUSE")))
        self.assertFalse(fill_tool.is_finish(event("RIGHTMOUSE", alt=True)))
        self.assertFalse(fill_tool.is_finish(event("RIGHTMOUSE", shift=True)))
        self.assertFalse(fill_tool.is_finish(event("SPACE")))


class BlendMaterialTest(BlendTestBase):
    """Renders compare the Blend material with its sources, so the mask decoding and mixing are checked numerically."""

    def setUp(self):
        super().setUp()
        import tempfile

        from tests.fixtures import make_texture_set

        self._tmp = tempfile.TemporaryDirectory()
        folder = self._tmp.name
        make_texture_set(folder, "Brick", {"_BaseColor": (200, 40, 40), "_Roughness": (230,), "_Height": (0,)})
        make_texture_set(folder, "Moss", {"_BaseColor": (40, 160, 60), "_Roughness": (230,), "_Height": (255,)})
        props = bpy.context.scene.livemat
        props.folder = folder
        props.preset = "default_metal_rough"
        props.create_missing = True
        bpy.ops.livemat.build()
        self.brick = bpy.data.materials["Brick"]
        self.moss = bpy.data.materials["Moss"]

        scene = bpy.context.scene
        scene.render.engine = "CYCLES"
        scene.cycles.samples = 16
        scene.cycles.use_denoising = False
        scene.render.resolution_x = scene.render.resolution_y = 2
        scene.render.image_settings.file_format = "OPEN_EXR"
        if scene.world is None:
            scene.world = bpy.data.worlds.new("World")
        scene.world.color = (1.0, 1.0, 1.0)
        bpy.ops.object.camera_add(location=(0, 0, 5))
        camera = bpy.context.active_object
        camera.data.type = "ORTHO"
        camera.data.ortho_scale = 0.5
        scene.camera = camera
        bpy.context.view_layer.objects.active = self.obj
        self.obj.select_set(True)
        self.obj.data.materials.clear()
        self.obj.data.materials.append(self.brick)
        self.tool.mode = "VERTEX"  # a test may leave the switch on Mask Blend

    def tearDown(self):
        super().tearDown()
        for collection in (bpy.data.materials, bpy.data.node_groups, bpy.data.images, bpy.data.cameras):
            for block in list(collection):
                collection.remove(block)
        self._tmp.cleanup()

    def render(self):
        import os

        path = os.path.join(self._tmp.name, "probe.exr")
        bpy.context.scene.render.filepath = path
        bpy.ops.render.render(write_still=True)
        image = bpy.data.images.load(path)
        pixel = tuple(image.pixels[:3])
        bpy.data.images.remove(image)
        return pixel

    def set_mask_r(self, value):
        from livemat.blend import fill_tool

        fill_tool.apply(self.mesh, range(len(self.mesh.polygons)), value)

    def assertPixel(self, got, want, delta):
        for a, b in zip(got, want):
            self.assertAlmostEqual(a, b, delta=delta)

    def test_blend_follows_the_mask(self):
        brick = self.render()
        self.obj.active_material = self.moss
        moss = self.render()
        self.obj.active_material = self.brick

        bpy.ops.livemat.blend_material_create()
        blend = self.obj.active_material
        setup = blend.livemat_blend_material
        self.assertEqual(setup.base, self.brick)
        setup.layer_r = self.moss
        setup.use_height = False

        self.set_mask_r(0.0)
        self.assertPixel(self.render(), brick, 0.02)
        self.set_mask_r(1.0)
        self.assertPixel(self.render(), moss, 0.02)
        # Byte 128 has to blend halfway: decoding the mask as linear would give 0.216 instead.
        self.set_mask_r(0.5)
        middle = tuple((a + b) / 2 for a, b in zip(brick, moss))
        self.assertPixel(self.render(), middle, 0.02)

    def test_height_blend_keeps_the_ends(self):
        bpy.ops.livemat.blend_material_create()
        blend = self.obj.active_material
        blend.livemat_blend_material.layer_r = self.moss
        self.set_mask_r(0.0)
        brick_like = self.render()
        self.obj.active_material = self.brick
        self.assertPixel(brick_like, self.render(), 0.02)

    def test_only_livemat_materials_can_be_picked(self):
        from livemat.blend import material

        self.assertTrue(material.is_source(self.brick))
        self.assertFalse(material.is_source(bpy.data.materials.new("Plain")))
        bpy.ops.livemat.blend_material_create()
        self.assertFalse(material.is_source(self.obj.active_material))


class LiveBlendTest(BlendMaterialTest):
    """Blend materials follow their sources' edits without a manual update."""

    def test_material_binds_selected_colors_explicitly(self):
        colors = self.mesh.color_attributes
        colors.new("Tint", "FLOAT_COLOR", "POINT")
        bpy.ops.livemat.color_select(attribute="Tint")
        bpy.ops.livemat.blend_material_create()
        blend = self.obj.active_material
        setup = blend.livemat_blend_material
        self.assertEqual(setup.vertex_attribute, "Tint")
        self.assertTrue(setup.vertex_float)
        bpy.ops.livemat.color_select(attribute=data.FINAL)
        node = next(n for n in blend.node_tree.nodes if n.bl_idname == "ShaderNodeVertexColor")
        self.assertEqual(node.layer_name, "Tint")
        bpy.ops.livemat.color_bind()
        node = next(n for n in blend.node_tree.nodes if n.bl_idname == "ShaderNodeVertexColor")
        self.assertEqual(node.layer_name, data.FINAL)
        self.assertFalse(setup.vertex_float)

    def test_layer_group_ownership_and_rename(self):
        from livemat.blend import material

        other = bpy.data.node_groups.new(material.LAYER_GROUP_PREFIX + self.moss.name, "ShaderNodeTree")
        other.nodes.new("ShaderNodeValue").name = "UserNode"
        layer = material.layer_group(self.moss)
        self.assertNotEqual(other, layer)
        self.assertIn("UserNode", other.nodes)
        self.moss.name = "Green Moss"
        self.assertEqual(material.layer_group(self.moss), layer)

    def test_shared_layer_built_once_per_batch(self):
        from unittest.mock import patch
        from livemat.blend import material

        bpy.ops.livemat.blend_material_create()
        other = self.obj.active_material.copy()
        other.use_fake_user = True
        with patch.object(material, "layer_group", wraps=material.layer_group) as build:
            material.rebuild_all()
            self.assertEqual(build.call_count, 1)

    def test_sampling_changes_propagate(self):
        from livemat.blend import live, material
        from livemat.build import material as builder

        bpy.ops.livemat.blend_material_create()
        blend = self.obj.active_material
        blend.livemat_blend_material.layer_r = self.moss
        live.check()
        source = builder.livemat_texture_nodes(self.moss)["base_color"]
        layer = material.layer_group(self.moss)
        for key, value in (("interpolation", "Closest"), ("extension", "CLIP"), ("projection", "BOX")):
            setattr(source, key, value)
            self.assertEqual(live.check(), [blend])
            copy = next(n for n in layer.nodes if getattr(n, "image", None) == source.image)
            self.assertEqual(getattr(copy, key), value)

    def test_source_edits_rebuild_the_blend(self):
        from livemat.blend import live
        from livemat.build import material as builder
        from livemat.build import nodegroup

        bpy.ops.livemat.blend_material_create()
        blend = self.obj.active_material
        blend.livemat_blend_material.layer_r = self.moss
        blend.livemat_blend_material.use_height = False
        self.set_mask_r(1.0)
        live.check()  # first look: only records
        moss = self.render()
        self.assertEqual(live.check(), [])  # nothing changed
        group = builder.livemat_group_node(self.moss)
        group.inputs[nodegroup.BASE_TINT].default_value = (0.0, 0.0, 0.0, 1.0)
        self.assertEqual(live.check(), [blend])
        self.assertEqual(live.check(), [])
        self.assertTrue(all(c < 0.02 for c in self.render()), moss)  # the black tint reached the Blend material


class RustBlendMaskTest(BlendMaterialTest):
    """A Rust layer with a _mask blends by it, as Rust's BlendMaskMap; without one, by its height."""

    def rust_material(self, name, maps):
        from livemat import registry
        from livemat.build import material as builder
        from livemat.core import scanner
        from tests.fixtures import make_texture_set

        folder = os.path.join(self._tmp.name, name)
        os.makedirs(folder)
        make_texture_set(folder, name, maps)
        preset = registry.get("rust_standard")
        material = bpy.data.materials.new(name)
        builder.build_material(material, scanner.scan_folder(folder, preset).sets[0], preset, folder=folder)
        return material

    def blends_by_mask(self, blend, source):
        """Whether the layer's Blend Mask output drives its weight (its Height is always mixed in)."""
        node = next(n for n in blend.node_tree.nodes if n.bl_idname == "ShaderNodeGroup" and n.label == source.name)
        return node.outputs["Blend Mask"].is_linked

    def test_mask_steers_the_blend(self):
        masked = self.rust_material("plaster", {"_bc": (200, 200, 200), "_mask": (40,)})
        plain = self.rust_material("paint", {"_bc": (40, 40, 200)})
        bpy.ops.livemat.blend_material_create()
        blend = self.obj.active_material
        setup = blend.livemat_blend_material
        setup.layer_r, setup.layer_g = masked, plain
        setup.height_curve = "RUST"
        self.assertTrue(self.blends_by_mask(blend, masked))
        self.assertFalse(self.blends_by_mask(blend, plain))


class PixelMaskTest(BlendMaterialTest):
    """Mask Blend: the packed RGBA mask (A is AO), painting, baking from vertex colors and export layouts."""

    def make_blend(self):
        bpy.ops.livemat.blend_material_create()
        blend = self.obj.active_material
        setup = blend.livemat_blend_material
        setup.layer_r = self.moss
        setup.use_height = False
        setup.resolution = "512"
        return blend

    def fill_mask(self, blend, rgba):
        from livemat.blend import material, texture

        image = texture.packed_image(blend, create=True)
        width, height = image.size
        texture.write_rgba(image, np.broadcast_to(np.array(rgba, dtype=np.float32), (height, width, 4)))
        blend.livemat_blend_material.mask_source = "TEXTURE"
        material.build(blend)

    def mask_at_face(self, blend, face=0):
        """The packed mask's RGBA at the UV center of a face."""
        from livemat.blend import texture

        uvs = np.zeros(len(self.mesh.loops) * 2, dtype=np.float32)
        self.mesh.uv_layers.active.data.foreach_get("uv", uvs)
        uvs = uvs.reshape(-1, 2)
        polygon = self.mesh.polygons[face]
        u, v = uvs[polygon.loop_start:polygon.loop_start + polygon.loop_total].mean(axis=0)
        rgba = texture.read_rgba(blend.livemat_blend_material.mask_image)
        height, width = rgba.shape[:2]
        return rgba[int(v * height), int(u * width)]

    def sources(self):
        brick = self.render()
        self.obj.active_material = self.moss
        moss = self.render()
        self.obj.active_material = self.brick
        return brick, moss

    def test_packed_mask_drives_the_blend(self):
        brick, moss = self.sources()
        blend = self.make_blend()
        self.fill_mask(blend, (0.0, 0.0, 0.0, 1.0))
        self.assertPixel(self.render(), brick, 0.02)
        self.fill_mask(blend, (1.0, 0.0, 0.0, 1.0))
        self.assertPixel(self.render(), moss, 0.02)

    def test_blue_is_on_top(self):
        brick, _moss = self.sources()
        blend = self.make_blend()
        blend.livemat_blend_material.layer_b = self.brick
        self.fill_mask(blend, (1.0, 0.0, 1.0, 1.0))
        self.assertPixel(self.render(), brick, 0.02)

    def test_alpha_is_ambient_occlusion(self):
        brick, _moss = self.sources()
        blend = self.make_blend()
        self.fill_mask(blend, (0.0, 0.0, 0.0, 0.0))
        self.assertTrue(all(c < 0.02 for c in self.render()))  # fully occluded: black
        blend.livemat_blend_material.ao_strength = 0.0
        self.assertPixel(self.render(), brick, 0.02)

    def test_vertex_alpha_is_ambient_occlusion_too(self):
        brick, _moss = self.sources()
        self.make_blend()
        self.assertPixel(self.render(), brick, 0.02)  # a new vertex mask is unoccluded
        self.mesh.livemat_blend.channel = "A"
        self.set_mask_r(0.0)
        self.assertTrue(all(c < 0.02 for c in self.render()))

    def test_new_mask_is_empty_with_full_ao(self):
        blend = self.make_blend()
        self.assertEqual(bpy.ops.livemat.blend_mask_new(), {"FINISHED"})
        image = blend.livemat_blend_material.mask_image
        self.assertEqual(tuple(image.size), (512, 512))
        self.assertEqual(image.colorspace_settings.name, "Non-Color")
        self.assertEqual(tuple(float(c) for c in self.mask_at_face(blend)), (0.0, 0.0, 0.0, 1.0))

    def test_bake_from_vertex(self):
        blend = self.make_blend()
        self.set_mask_r(1.0)
        self.assertEqual(bpy.ops.livemat.blend_mask_from_vertex(), {"FINISHED"})
        self.assertEqual(blend.livemat_blend_material.mask_source, "TEXTURE")
        self.assertEqual(bpy.context.scene.livemat_blend_tool.mode, "TEXTURE")
        r, g, _b, a = (float(c) for c in self.mask_at_face(blend))
        self.assertAlmostEqual(r, 1.0, places=2)
        self.assertAlmostEqual(g, 0.0, places=2)
        self.assertAlmostEqual(a, 1.0, places=2)

    def test_paint_a_channel(self):
        from livemat.blend import material, texture

        blend = self.make_blend()
        self.fill_mask(blend, (0.25, 0.0, 0.0, 1.0))
        texture.paint_start(bpy.context, blend, "G")
        setup = blend.livemat_blend_material
        self.assertEqual(setup.painting, "G")
        paint = bpy.data.images[material.PAINT_IMAGE]
        paint.pixels.foreach_set(np.ones(len(paint.pixels), dtype=np.float32))
        self.assertEqual(bpy.ops.livemat.blend_mask_done(), {"FINISHED"})
        self.assertEqual(setup.painting, "")
        self.assertIsNone(bpy.data.images.get(material.PAINT_IMAGE))
        r, g, _b, a = (float(c) for c in self.mask_at_face(blend))
        self.assertAlmostEqual(r, 0.25, places=2)
        self.assertAlmostEqual(g, 1.0, places=2)
        self.assertAlmostEqual(a, 1.0, places=2)

    def test_mask_painting_from_edit_mode_returns_there(self):
        blend = self.make_blend()
        bpy.ops.object.mode_set(mode="EDIT")
        self.assertEqual(bpy.ops.livemat.blend_mask_paint(channel="R"), {"FINISHED"})
        self.assertEqual(bpy.context.mode, "PAINT_TEXTURE")
        self.assertEqual(bpy.ops.livemat.blend_mask_done(), {"FINISHED"})
        self.assertEqual(bpy.context.mode, "EDIT_MESH")
        self.assertEqual(blend.livemat_blend_material.painting, "")
        self.assertEqual(bpy.ops.livemat.blend_mask_from_vertex(), {"FINISHED"})  # bakes from Edit Mode too
        self.assertEqual(bpy.context.mode, "EDIT_MESH")

    def test_mode_switch(self):
        tool = bpy.context.scene.livemat_blend_tool
        self.assertEqual(bpy.ops.livemat.blend_mode(mode="TEXTURE"), {"FINISHED"})
        self.assertEqual(tool.mode, "TEXTURE")
        blend = self.make_blend()  # new materials follow the switch
        self.assertEqual(blend.livemat_blend_material.mask_source, "TEXTURE")
        self.assertEqual(bpy.ops.livemat.blend_mode(mode="VERTEX"), {"FINISHED"})
        self.assertEqual(blend.livemat_blend_material.mask_source, "VERTEX")
        self.assertEqual(tool.mode, "VERTEX")
        bpy.context.view_layer.objects.active = None  # the switch works with nothing selected too
        self.assertEqual(bpy.ops.livemat.blend_mode(mode="TEXTURE"), {"FINISHED"})
        self.assertEqual(tool.mode, "TEXTURE")
        tool.mode = "VERTEX"

    def test_export_layouts(self):
        import os

        from livemat.blend import texture

        rgba = np.zeros((4, 4, 4), dtype=np.float32)
        rgba[...] = (1.0, 1.0, 0.0, 0.5)
        folder = os.path.join(self._tmp.name, "out")

        def first_pixel(path):
            image = bpy.data.images.load(path)
            image.colorspace_settings.name = "Non-Color"
            pixel = tuple(round(v, 2) for v in image.pixels[:4])
            bpy.data.images.remove(image)
            return pixel

        paths = texture.export(rgba, folder, "mask", "RUST", "PNG")
        self.assertEqual([os.path.basename(p) for p in paths], ["mask_mask.png"])
        self.assertEqual(first_pixel(paths[0]), (1.0, 1.0, 0.0, 0.5))
        paths = texture.export(rgba, folder, "hdrp", "UNITY_HDRP", "PNG")
        self.assertEqual(first_pixel(paths[0]), (1.0, 1.0, 0.0, 1.0))
        paths = texture.export(rgba, folder, "terrain", "UNITY_TERRAIN", "TARGA")
        self.assertEqual(first_pixel(paths[0]), (0.0, 0.0, 1.0, 0.0))  # G covers R; Base is the first weight
        paths = texture.export(rgba, folder, "land", "UNREAL_LANDSCAPE", "PNG")
        self.assertEqual(sorted(os.path.basename(p) for p in paths), ["land_B.png", "land_Base.png", "land_G.png", "land_R.png"])


class BlendReviewRegressionTest(PixelMaskTest):
    def test_other_blend_materials_keep_their_links(self):
        first = self.make_blend()
        links = len(first.node_tree.links)
        self.obj.active_material = self.brick
        bpy.ops.livemat.blend_material_create()  # same base: rebuilds the shared layer group
        self.assertEqual(len(first.node_tree.links), links)
        from livemat.blend import material

        material.rebuild_all()
        self.assertEqual(len(first.node_tree.links), links)

    def test_height_blend_keeps_the_ends_at_full_factor(self):
        brick, moss = self.sources()
        blend = self.make_blend()
        setup = blend.livemat_blend_material
        setup.use_height = True
        setup.factor_r = 1.0
        setup.falloff_r = 0.2
        self.set_mask_r(0.0)  # Moss is as high as a height map gets, and still must not show
        self.assertPixel(self.render(), brick, 0.02)
        self.set_mask_r(1.0)
        self.assertPixel(self.render(), moss, 0.02)

    def rust_blend(self, base, layer):
        self.obj.active_material = base
        bpy.ops.livemat.blend_material_create()
        setup = self.obj.active_material.livemat_blend_material
        setup.layer_r = layer
        setup.height_curve = "RUST"
        setup.rust_height_srgb = False
        setup.rust_factor_r = 1.0
        setup.rust_falloff_r = 1.0
        return setup

    def test_rust_curve_multiplies_mask_and_height(self):
        brick, moss = self.sources()
        self.rust_blend(self.brick, self.moss)  # Moss height is 1: w = mask * 2
        self.set_mask_r(0.0)
        self.assertPixel(self.render(), brick, 0.02)
        self.set_mask_r(0.25)
        self.assertPixel(self.render(), tuple((a + b) / 2 for a, b in zip(brick, moss)), 0.02)

    def test_rust_curve_needs_height_even_at_full_paint(self):
        brick, moss = self.sources()
        self.rust_blend(self.moss, self.brick)  # Brick height is 0, so it never shows
        self.set_mask_r(1.0)
        self.assertPixel(self.render(), moss, 0.02)

    def test_resolution_change_before_baking(self):
        from livemat.blend import texture

        blend = self.make_blend()
        texture.packed_image(blend, create=True)  # made at 512
        blend.livemat_blend_material.resolution = "1024"
        self.set_mask_r(1.0)
        self.assertEqual(bpy.ops.livemat.blend_mask_from_vertex(), {"FINISHED"})
        self.assertEqual(tuple(blend.livemat_blend_material.mask_image.size), (1024, 1024))

    def test_export_from_vertex_leaves_the_packed_mask_alone(self):
        import os

        from livemat.blend import texture

        blend = self.make_blend()
        self.fill_mask(blend, (0.25, 0.0, 0.0, 1.0))  # painted earlier
        blend.livemat_blend_material.mask_source = "VERTEX"
        self.set_mask_r(1.0)
        tool = bpy.context.scene.livemat_blend_tool
        tool.export_folder = os.path.join(self._tmp.name, "out")
        self.assertEqual(bpy.ops.livemat.blend_mask_export(), {"FINISHED"})
        mask = texture.read_rgba(blend.livemat_blend_material.mask_image)
        self.assertAlmostEqual(float(mask[..., 0].mean()), 0.25, places=2)

    def test_bakes_ignore_selected_to_active(self):
        bpy.context.scene.render.bake.use_selected_to_active = True
        try:
            if bpy.context.mode != "OBJECT":
                bpy.ops.object.mode_set(mode="OBJECT")
            bpy.ops.livemat.blend_layer_add(kind="GENERATOR", generator="AO")
            self.mesh.livemat_blend.layers_r[0].samples = 2
            self.assertEqual(bpy.ops.livemat.blend_bake(), {"FINISHED"})
            self.make_blend()
            self.assertEqual(bpy.ops.livemat.blend_mask_from_vertex(), {"FINISHED"})
        finally:
            bpy.context.scene.render.bake.use_selected_to_active = False
