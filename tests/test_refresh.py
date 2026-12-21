import os
import time
from unittest.mock import patch

import bpy

from livemat import watch, refresh
from livemat.build import material as builder
from tests.fixtures import METAL_ROUGH, make_texture_set, write_png
from tests.test_operators import OperatorTestBase


class RefreshTestBase(OperatorTestBase):
    def setUp(self):
        super().setUp()
        make_texture_set(self.folder, "Crate", METAL_ROUGH)
        bpy.ops.livemat.build()
        self.material = bpy.data.materials["Crate"]

    def slots(self):
        return builder.livemat_texture_nodes(self.material)

    def base_color_red(self):
        return round(self.slots()["base_color"].image.pixels[0], 3)

    def repaint_base_color(self, value):
        path = os.path.join(self.folder, "Crate_BaseColor.png")
        write_png(path, value)
        later = time.time() + 5  # make sure the timestamp moves even on coarse file systems
        os.utime(path, (later, later))


class RefreshTest(RefreshTestBase):
    def test_reloads_changed_textures(self):
        before = self.base_color_red()
        self.repaint_base_color((20, 120, 60))
        bpy.ops.livemat.refresh()
        self.assertNotEqual(self.base_color_red(), before)

    def test_adds_new_maps(self):
        write_png(os.path.join(self.folder, "Crate_AO.png"), (200,))
        bpy.ops.livemat.refresh()
        self.assertIn("ao", self.slots())

    def test_cleared_slot_stays_empty(self):
        bpy.ops.livemat.clear_slot(material="Crate", slot="metallic")
        bpy.ops.livemat.refresh()
        self.assertNotIn("metallic", self.slots())

    def test_hand_picked_texture_is_kept(self):
        other = write_png(os.path.join(self.folder, "elsewhere", "Rusty.png"), (90, 40, 20))
        bpy.ops.livemat.load_slot(material="Crate", slot="base_color", filepath=str(other))
        bpy.ops.livemat.refresh()
        self.assertEqual(self.slots()["base_color"].image.name, "Rusty.png")

    def test_build_forgets_cleared_slots(self):
        bpy.ops.livemat.clear_slot(material="Crate", slot="metallic")
        bpy.ops.livemat.build()
        self.assertIn("metallic", self.slots())


class AutoReloadTest(RefreshTestBase):
    def setUp(self):
        super().setUp()
        watch._forget()
        self.scene = bpy.context.scene

    def tearDown(self):
        self.props.auto_reload = False
        watch._forget()
        super().tearDown()

    def test_off_does_nothing(self):
        self.props.auto_reload = False
        watch.check(self.scene)
        self.repaint_base_color((20, 120, 60))
        self.assertEqual(watch.check(self.scene), [])
        self.assertEqual(watch.check(self.scene), [])

    def test_reloads_after_change_settles(self):
        self.props.auto_reload = True
        before = self.base_color_red()
        self.assertEqual(watch.check(self.scene), [])  # first pass only records stamps
        self.repaint_base_color((20, 120, 60))
        self.assertEqual(watch.check(self.scene), [])  # change seen, waiting for it to settle
        self.assertEqual(watch.check(self.scene), ["Crate_BaseColor.png"])
        self.assertNotEqual(self.base_color_red(), before)
        self.assertEqual(watch.check(self.scene), [])


class StaleTextureTest(RefreshTestBase):
    def setUp(self):
        super().setUp()
        watch.clear_stale()  # keep the stamps the build recorded
        self.scene = bpy.context.scene
        self.props.auto_reload = False

    def tearDown(self):
        self.props.auto_reload = False
        watch._forget()
        super().tearDown()

    def test_changed_files_are_flagged_and_refresh_clears_them(self):
        watch.check(self.scene)
        self.assertEqual(watch.stale_count(), 0)
        self.repaint_base_color((20, 120, 60))
        watch.check(self.scene)
        self.assertEqual(watch.stale_count(), 1)
        bpy.ops.livemat.refresh()
        self.assertEqual(watch.stale_count(), 0)
        watch.check(self.scene)
        self.assertEqual(watch.stale_count(), 0)

    def test_turning_auto_on_catches_up(self):
        # The export happened while Auto Reload was off, before it was switched on.
        before = self.base_color_red()
        self.repaint_base_color((20, 120, 60))
        watch.check(self.scene)
        self.props.auto_reload = True
        self.assertEqual(watch.check(self.scene), [])  # settling
        self.assertEqual(watch.check(self.scene), ["Crate_BaseColor.png"])
        self.assertNotEqual(self.base_color_red(), before)
        self.assertEqual(watch.stale_count(), 0)


class RefreshSafetyTest(RefreshTestBase):
    def test_dirty_pixels_survive_refresh_and_rebuild(self):
        image = self.slots()["base_color"].image
        image.pixels[0] = 0.81
        image.update()
        self.repaint_base_color((20, 120, 60))
        for scope in ("ALL", "MODIFIED", "REBUILD"):
            bpy.ops.livemat.refresh(scope=scope)
            self.assertEqual(self.slots()["base_color"].image, image)
            self.assertTrue(image.is_dirty)
            self.assertGreater(image.pixels[0], 0.8)
        bpy.ops.livemat.refresh(scope="FORCE")
        self.assertFalse(image.is_dirty)
        self.assertAlmostEqual(image.pixels[0], 20 / 255, places=3)

    def test_auto_skips_edits(self):
        self.props.auto_reload = True
        image = self.slots()["base_color"].image
        image.pixels[0] = 0.81
        image.update()
        self.repaint_base_color((20, 120, 60))
        for _ in range(3):
            watch.check(bpy.context.scene)
        self.assertEqual(watch.status(image), "Edited")
        self.assertGreater(image.pixels[0], 0.8)

    def test_packed_survives_force(self):
        image = self.slots()["base_color"].image
        before = self.base_color_red()
        image.pack()
        self.repaint_base_color((20, 120, 60))
        bpy.ops.livemat.refresh(scope="FORCE")
        self.assertTrue(image.packed_file)
        self.assertEqual(self.base_color_red(), before)

    def test_failed_reload_stays_visible_until_repaired(self):
        watch.clear_stale()
        image = self.slots()["base_color"].image
        with open(image.filepath, "wb") as stream:
            stream.write(b"invalid")
        bpy.ops.livemat.refresh()
        watch.check(bpy.context.scene)
        self.assertEqual(watch.status(image), "Failed")
        self.repaint_base_color((80, 40, 20))
        bpy.ops.livemat.refresh()
        self.assertEqual(watch.status(image), "Current")
        self.assertAlmostEqual(image.pixels[0], 80 / 255, places=3)

    def test_one_scan_per_folder(self):
        make_texture_set(self.folder, "Barrel", METAL_ROUGH)
        bpy.ops.livemat.build()
        with patch.object(refresh.scanner, "scan_folder", wraps=refresh.scanner.scan_folder) as scan:
            bpy.ops.livemat.refresh()
            self.assertEqual(scan.call_count, 1)
            bpy.ops.livemat.refresh(scope="MODIFIED")
            self.assertEqual(scan.call_count, 1)

    def test_scoped_refresh(self):
        make_texture_set(self.folder, "Barrel", METAL_ROUGH)
        bpy.ops.livemat.build()
        obj = bpy.data.objects.new("Test", bpy.data.meshes.new("Mesh"))
        bpy.context.collection.objects.link(obj)
        bpy.context.view_layer.objects.active = obj
        obj.select_set(True)
        obj.data.materials.append(self.material)
        obj.data.materials.append(bpy.data.materials["Barrel"])
        write_png(os.path.join(self.folder, "Barrel_AO.png"), (200,))
        bpy.ops.livemat.refresh(scope="ACTIVE")
        self.assertNotIn("ao", builder.livemat_texture_nodes(obj.data.materials[1]))
        bpy.ops.livemat.refresh(scope="SELECTED")
        self.assertIn("ao", builder.livemat_texture_nodes(obj.data.materials[1]))
