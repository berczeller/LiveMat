import os
import tempfile
import unittest

import bpy

import livemat
from livemat.build import material as builder
from livemat.build import nodegroup
from tests.fixtures import METAL_ROUGH, make_texture_set, write_png


class OperatorTestBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        livemat.register()

    @classmethod
    def tearDownClass(cls):
        livemat.unregister()

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.folder = self._tmp.name
        self.props = bpy.context.scene.livemat
        self.props.folder = self.folder
        self.props.preset = "default_metal_rough"
        self.props.create_missing = True
        self.props.rebuild = False
        self.props.sets.clear()
        self.props.sources.clear()
        self.props.scanned_folder = self.props.scanned_preset = self.props.scanned_sources = ""

    def tearDown(self):
        for collection in (bpy.data.objects, bpy.data.meshes, bpy.data.materials, bpy.data.node_groups, bpy.data.images):
            for block in list(collection):
                collection.remove(block)
        self._tmp.cleanup()

    def sets(self):
        return {item.name: item for item in self.props.sets}


class ScanTest(OperatorTestBase):
    def test_matches_existing_material_by_name(self):
        make_texture_set(self.folder, "Crate", METAL_ROUGH)
        make_texture_set(self.folder, "Barrel", METAL_ROUGH)
        crate = bpy.data.materials.new("MI_Crate")
        bpy.ops.livemat.scan()
        found = self.sets()
        self.assertEqual(sorted(found), ["Barrel", "Crate"])
        self.assertEqual(found["Crate"].material, crate)
        self.assertIsNone(found["Barrel"].material)
        self.assertEqual(len(found["Crate"].files), 4)

    def test_missing_folder_is_an_error(self):
        self.props.folder = os.path.join(self.folder, "nope")
        with self.assertRaises(RuntimeError):
            bpy.ops.livemat.scan()

    def test_rescan_keeps_choices(self):
        make_texture_set(self.folder, "Crate", METAL_ROUGH)
        bpy.ops.livemat.scan()
        other = bpy.data.materials.new("Something Else")
        self.sets()["Crate"].include = False
        self.sets()["Crate"].material = other
        bpy.ops.livemat.scan()
        self.assertFalse(self.sets()["Crate"].include)
        self.assertEqual(self.sets()["Crate"].material, other)


class SourcesTest(OperatorTestBase):
    """Several folders, each with its preset, scanned into one list."""

    def second_folder(self):
        folder = os.path.join(self.folder, "..", os.path.basename(self.folder) + "_second")
        os.makedirs(folder, exist_ok=True)
        self.addCleanup(lambda: __import__("shutil").rmtree(folder, ignore_errors=True))
        return os.path.normpath(folder)

    def test_scan_and_build_from_two_folders(self):
        other = self.second_folder()
        make_texture_set(self.folder, "Crate", METAL_ROUGH)
        make_texture_set(other, "Barrel", METAL_ROUGH)
        self.assertEqual(bpy.ops.livemat.source_add(), {"FINISHED"})
        source = self.props.sources[0]
        self.assertEqual(source.preset, "default_metal_rough")  # starts from the first source's preset
        source.folder = other
        bpy.ops.livemat.scan()
        found = self.sets()
        self.assertEqual(sorted(found), ["Barrel", "Crate"])
        self.assertEqual(os.path.normcase(found["Barrel"].folder), os.path.normcase(other))
        bpy.ops.livemat.build()
        self.assertEqual(os.path.normcase(builder.material_folder(bpy.data.materials["Barrel"])), os.path.normcase(other))
        self.assertEqual(os.path.normcase(builder.material_folder(bpy.data.materials["Crate"])), os.path.normcase(os.path.normpath(self.folder)))

    def test_source_needs_a_preset_and_can_be_removed(self):
        other = self.second_folder()
        make_texture_set(self.folder, "Crate", METAL_ROUGH)
        bpy.ops.livemat.source_add()
        self.props.sources[0].folder = other
        self.props.sources[0].preset = "NONE"
        with self.assertRaises(RuntimeError):
            bpy.ops.livemat.scan()
        bpy.ops.livemat.source_remove(index=0)
        self.assertEqual(len(self.props.sources), 0)
        self.assertEqual(bpy.ops.livemat.scan(), {"FINISHED"})

    def test_the_same_source_twice_is_scanned_once(self):
        make_texture_set(self.folder, "Crate", METAL_ROUGH)
        bpy.ops.livemat.source_add()
        self.props.sources[0].folder = self.folder
        bpy.ops.livemat.scan()
        self.assertEqual(len(self.props.sets), 1)

    def test_only_added_sources(self):
        other = self.second_folder()
        make_texture_set(other, "Barrel", METAL_ROUGH)
        self.props.folder = ""
        bpy.ops.livemat.source_add()
        self.props.sources[0].folder = other
        bpy.ops.livemat.scan()
        self.assertEqual(sorted(self.sets()), ["Barrel"])


class SceneMaterialsTest(OperatorTestBase):
    """LiveMat materials built by a script, which the list didn't know about."""

    def build_headless(self, name, *, folder):
        from livemat import registry
        from livemat.core import scanner

        preset = registry.get("default_metal_rough")
        texture_set = scanner.scan_folder(self.folder, preset).sets[0]
        material = bpy.data.materials.new(name)
        builder.build_material(material, texture_set, preset, folder=folder)
        return material

    def test_listed_even_when_renamed_and_without_a_stored_folder(self):
        from livemat import operators

        make_texture_set(self.folder, "Crate", METAL_ROUGH)
        material = self.build_headless("MI_Something", folder=None)
        self.props.folder = ""
        self.assertEqual(operators.unlisted_materials(self.props), [material])
        self.assertEqual(bpy.ops.livemat.list_scene_materials(), {"FINISHED"})
        self.assertEqual(os.path.normcase(os.path.normpath(self.props.folder)), os.path.normcase(os.path.normpath(self.folder)))
        self.assertEqual(self.props.preset, "default_metal_rough")
        self.assertEqual(self.sets()["Crate"].material, material)  # matched by the key it was built from
        self.assertEqual(operators.unlisted_materials(self.props), [])

    def test_matched_by_texture_files_one_row_each(self):
        """Like a script that builds several tinted materials from one set and keys them by their own names."""
        from livemat import operators, registry
        from livemat.core import scanner

        make_texture_set(self.folder, "Crate", METAL_ROUGH)
        make_texture_set(self.folder, "Barrel", METAL_ROUGH)
        preset = registry.get("default_metal_rough")
        crate = next(s for s in scanner.scan_folder(self.folder, preset).sets if s.name == "Crate")
        built = []
        for name in ("wall (Base)", "wall (R)"):
            crate.key = name.lower().replace(" ", "_")  # not the set's key, as such scripts store it
            material = bpy.data.materials.new(name)
            builder.build_material(material, crate, preset, folder=self.folder)
            built.append(material)
        self.assertEqual(bpy.ops.livemat.list_scene_materials(), {"FINISHED"})
        rows = [item for item in self.props.sets if item.name == "Crate"]
        self.assertEqual(sorted(item.material.name for item in rows), sorted(m.name for m in built))
        self.assertEqual(operators.unlisted_materials(self.props), [])
        self.assertIsNone(self.sets()["Barrel"].material)
        self.assertFalse(any(item.include for item in rows))  # listed, not queued for Build All
        # Building one row builds its own material, not the other one sharing the set.
        index = next(i for i, item in enumerate(self.props.sets) if item.material == built[1])
        self.assertEqual(bpy.ops.livemat.build(index=index), {"FINISHED"})
        self.assertEqual(len([item for item in self.props.sets if item.name == "Crate"]), 2)

    def test_adds_a_source_next_to_the_main_one(self):
        from livemat import operators

        make_texture_set(self.folder, "Crate", METAL_ROUGH)
        material = self.build_headless("Crate", folder=self.folder)
        elsewhere = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(elsewhere, ignore_errors=True))
        self.props.folder = elsewhere
        make_texture_set(self.folder, "Unused", METAL_ROUGH)
        operators.list_scene_materials(self.props)
        self.assertEqual(len(self.props.sources), 1)
        self.assertEqual(self.sets()["Crate"].material, material)
        self.assertFalse(self.sets()["Unused"].include)  # found in an added folder: not queued to be created
        self.assertEqual(operators.foreign_textures(self.sets()["Crate"]), 0)


class BuildTest(OperatorTestBase):
    def test_build_all_creates_and_reuses(self):
        make_texture_set(self.folder, "Crate", METAL_ROUGH)
        make_texture_set(self.folder, "Barrel", METAL_ROUGH)
        crate = bpy.data.materials.new("Crate")
        bpy.ops.livemat.build()  # scans first, since nothing was scanned yet
        self.assertEqual(crate["livemat_preset"], "default_metal_rough")
        self.assertEqual(builder.material_folder(crate), os.path.normpath(self.props.scanned_folder))
        self.assertIn("Barrel", bpy.data.materials)

    def test_create_missing_off_skips_new_sets(self):
        make_texture_set(self.folder, "Barrel", METAL_ROUGH)
        self.props.create_missing = False
        bpy.ops.livemat.build()
        self.assertNotIn("Barrel", bpy.data.materials)

    def test_excluded_sets_are_skipped(self):
        make_texture_set(self.folder, "Barrel", METAL_ROUGH)
        bpy.ops.livemat.scan()
        self.sets()["Barrel"].include = False
        bpy.ops.livemat.build()
        self.assertNotIn("Barrel", bpy.data.materials)

    def test_assign_to_selected(self):
        make_texture_set(self.folder, "Crate", METAL_ROUGH)
        bpy.ops.livemat.scan()
        bpy.ops.mesh.primitive_cube_add()
        cube = bpy.context.active_object
        cube.select_set(True)
        bpy.ops.livemat.assign(index=0)
        self.assertEqual(cube.active_material.name, "Crate")
        self.assertIn("livemat_preset", cube.active_material)


class MaterialEditTest(OperatorTestBase):
    def setUp(self):
        super().setUp()
        make_texture_set(self.folder, "Crate", METAL_ROUGH)
        bpy.ops.livemat.build()
        self.material = bpy.data.materials["Crate"]

    def group_input(self, name):
        return builder.livemat_group_node(self.material).inputs[name]

    def test_load_slot_replaces_one_texture(self):
        path = write_png(os.path.join(self.folder, "other", "Rough2.png"), (10,))
        self.group_input(nodegroup.NORMAL_STRENGTH).default_value = 2.5
        bpy.ops.livemat.load_slot(material="Crate", slot="roughness", filepath=str(path))
        nodes = builder.livemat_texture_nodes(self.material)
        self.assertEqual(nodes["roughness"].image.name, "Rough2.png")
        self.assertEqual(nodes["base_color"].image.name, "Crate_BaseColor.png")
        self.assertAlmostEqual(self.group_input(nodegroup.NORMAL_STRENGTH).default_value, 2.5)

    def test_clear_slot(self):
        bpy.ops.livemat.clear_slot(material="Crate", slot="metallic")
        self.assertNotIn("metallic", builder.livemat_texture_nodes(self.material))
        self.assertIn("roughness", builder.livemat_texture_nodes(self.material))

    def test_switch_preset_rescans_folder(self):
        self.group_input(nodegroup.NORMAL_STRENGTH).default_value = 3.0
        bpy.ops.livemat.switch_preset(material="Crate", preset="unreal")
        self.assertEqual(self.material["livemat_preset"], "unreal")
        group = builder.livemat_group_node(self.material).node_tree
        self.assertTrue(any(n.label == "DirectX to OpenGL" for n in group.nodes))
        self.assertAlmostEqual(self.group_input(nodegroup.NORMAL_STRENGTH).default_value, 3.0)

    def test_slot_defaults_carry_over_only_within_a_preset(self):
        self.group_input("Height").default_value = (0.2, 0.2, 0.2, 1.0)
        bpy.ops.livemat.clear_slot(material="Crate", slot="metallic")
        self.assertAlmostEqual(self.group_input("Height").default_value[0], 0.2)
        bpy.ops.livemat.switch_preset(material="Crate", preset="unreal")
        self.assertAlmostEqual(self.group_input("Height").default_value[0], 0.5)

    def test_switch_to_preset_without_matching_files(self):
        # Rust now takes _BaseColor and _Normal too, so leave only a file no preset reads.
        for name in os.listdir(self.folder):
            os.remove(os.path.join(self.folder, name))
        write_png(os.path.join(self.folder, "Crate_Weird.png"), (1, 1, 1))
        with self.assertRaises(RuntimeError):
            bpy.ops.livemat.switch_preset(material="Crate", preset="rust_standard")
        self.assertEqual(self.material["livemat_preset"], "default_metal_rough")

    def test_read_back_texture_set(self):
        texture_set = builder.texture_set_from_material(self.material)
        self.assertEqual(texture_set.key, "crate")
        self.assertEqual(sorted(texture_set.files), ["base_color", "metallic", "normal", "roughness"])


class AuthoringViewTest(OperatorTestBase):
    def test_toggle_restores_settings(self):
        view = bpy.context.scene.view_settings
        before = (view.view_transform, view.look, view.exposure)
        view.exposure = 1.5
        bpy.ops.livemat.authoring_view()
        self.assertIn(view.view_transform, ("Khronos PBR Neutral", "Standard"))
        self.assertEqual(view.exposure, 0.0)
        bpy.ops.livemat.authoring_view()
        self.assertEqual((view.view_transform, view.look, view.exposure), (before[0], before[1], 1.5))
