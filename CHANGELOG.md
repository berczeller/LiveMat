# Changelog

All notable changes to this project are documented here. The format follows Keep a Changelog and the project uses Semantic Versioning.

## [Unreleased]

## [0.9.0] - 2026-12-21

### Added
- Edit imported vertex colors without creating a material. Pick any byte or float color attribute on points or face corners.
- Each color attribute has its own RGBA layers. Restore the original colors even after flattening a stack.
- Bind a Blend material to the selected color attribute independently of the editing selection.

### Changed
- Vertex Colors replaces Vertex Blend. The editor follows the active color attribute and keeps the existing export order until you explicitly reorder colors.
- Check FBX Export compares the selected attribute with the first color set in a temporary FBX at 8-bit precision.

### Fixed
- Previewing a reimported LiveMat Blend mask without layer history preserves its colors.
- Temporary painting, preview and bake attributes leave identically named artist data intact.

## [0.8.0] - 2026-12-21

### Added
- Refresh the active material, materials on selected objects or just the textures that changed on disk.
- The inspector shows which textures are edited, packed, missing or out of date.
- Large builds and refreshes show progress. Press Esc to stop and use Undo to revert completed work.
- Performance Diagnostics prints timings and image counts to Blender's system console.

### Changed
- Refresh scans each shared folder once per preset and subfolder setting. Builds reuse an image index, and Blend materials share layer updates.
- Auto Reload waits for a batch of changed files to settle before updating the viewport.

### Fixed
- Refresh and Auto Reload preserve unsaved image edits and packed textures. Force Reload All asks before discarding edits.
- Blend preserves unrelated node groups with matching names and follows changes to interpolation, projection, extension and mapping type.

## [0.7.0] - 2026-12-10

### Added
- Rust presets recognise the older texture names still used in the Rust project: `_albedo`, `_diffuse`, `_diff`, `_basecolor` and `_base_color` for the base color, `_normal`, `_normals` and `_n`, `_metallicsmoothness` or `_specgloss`, `_emission` and `_emissive`, `_height` and `_displacement`, `_occlusion` and `_ambientocclusion`, `_alpha` and `_opacity`.
- Rust presets read `_mask` as a blend mask, like the BlendMaskMap of Rust's blend shaders. A Blend material blends a layer by its blend mask, when its material has one, instead of its height.

### Changed
- The Rust spec/gloss preset's description mentions baked LODs as well as skins.

## [0.6.1] - 2026-11-30

### Changed
- The Blend materials list shows each material with its base color thumbnail after its Base, R, G or B chip, like the Texture Sets list. Base has a chip of its own.
- The active material is a dropdown in the inspector, so its icon lines up with the other sections; a Blend material's picked source nests inside it.

### Fixed
- The Mask view went gray while painting with the brush. It now shows the whole mask in color and the brush paints in its channel's color; the Channel view still paints in gray.

## [0.6.0] - 2026-11-30

### Added
- A **Brush** section in both Blend modes to paint and erase like Painter, with size, opacity, hardness and a Round, Square or Image tip. Any grayscale image works as an alpha. It drives Blender's own Vertex Paint and Texture Paint brushes, so pressure and the paint tools still work, and Ctrl swaps paint and erase mid-stroke.
- **Paint with Brush** for Vertex Blend paints the active Paint layer, or adds one.

### Changed
- Blend materials update by themselves as their source materials change, from the inspector, the node editor, a script or undo. The Update Blend Material button and the Blend tab's refresh button are gone.
- Every section of the Build and Blend tabs folds into a dropdown that remembers whether it's open. Build options, added sources, the picked texture set and each texture slot have dropdowns of their own; empty slots, Normals, Selections and Export start closed.
- A cleaner, Blender-native look: one row height, labels in a left column like the Properties editor, Blender's own icons in every header, and one accent button per section. Folders show their name (the full path is in the tooltip), packed channels sit on one row with their slider, and gray hint rows moved into tooltips.
- Texture Sets shows a thumbnail of each set's base color, like a layer stack.

## [0.5.0] - 2026-11-30

### Added
- More than one source in Build: the **+** next to the folder adds another folder with its own preset, and Scan Folder lists the sets of all of them.
- LiveMat materials the Texture Sets list doesn't show, like ones built by a script, are listed when a file opens with an empty list, or with **List Them**. They match the set whose texture files they use, whatever their name, and materials built from the same set get a row each.
- The Material inspector shows a Blend material's sources: pick Base, R, G or B to edit its textures, then Update Blend Material.

### Changed
- Polygon Fill, the layer stack (add, remove, move, bake, paint) and the related options work in Edit Mode. Polygon Fill no longer runs in Object Mode.
- Polygon Fill leaves Alt and Cmd mouse navigation, the wheel and every key to the keymap, ends only on Esc or a plain right click, and stops when Edit Mode ends. Maya-style keymaps keep orbiting and dollying while it's on.
- Painting a Paint layer or a mask channel started in Edit Mode returns to Edit Mode when done.

### Fixed
- Layers added in Object Mode got no data of their own until something was written into them.
- Listing materials no longer queues them, or new sets from the folders it added, for Build Materials. A row whose material uses textures from other sets warns that building it replaces them.

## [0.4.0] - 2026-11-30

### Added
- Rust 4-Way height curve for Blend materials, matching Rust's Standard Blend 4-Way shader: `saturate(pow(mask × height × (1 + Factor), Falloff))`, with Rust's Factor and Falloff ranges per layer. A fully painted layer still only shows where its height map is bright enough.
- Height Is sRGB option for the Rust 4-Way curve, which decodes height maps from sRGB first as Unity does for masks imported with sRGB on.
- Tint Mask option under each material's Tint, like Rust's Albedo Tint Mask: the tint only applies where the base color's alpha is white.

### Fixed
- Textures whose alpha isn't transparency, such as a Rust `_bc` with a tint mask in its alpha, no longer go dark where the alpha is low. Only alpha meant as transparency loads as Straight now.

## [0.3.0] - 2026-11-25

### Added
- Blend tab that blends LiveMat materials on a mesh by an RGBA mask, as Rust's Vertex Blend and Packed Mask Blend shaders do. A Base is always on, R, G and B layer over it in that order, and A is ambient occlusion.
- Vertex Blend and Mask Blend buttons switch between a vertex color mask and a packed mask texture.
- Blend materials that mix a Base and one LiveMat material each for R, G and B property by property (color, metallic, roughness, normal, height, alpha, emission), with a height blend whose factor and falloff are set per layer, and an AO strength. Previewed live.
- A stack of layers per Vertex Blend channel, with opacity and blend modes, in three kinds: Fill, Paint (painted with Blender's vertex paint brushes, with live preview) and Generator.
- Polygon Fill tool to click a polygon or drag a rectangle in the viewport to fill it, by polygon, connected mesh or UV island, with intersection or center hit-testing and visible polygons only. A highlight shows what will be filled.
- Edit Mode tools to set, erase, clear or randomize a channel on the selection, per vertex, polygon, element or edge, select by edge angle (convex, concave or both), and saved selections that can be selected again and combined.
- Generators baked from the mesh: Ambient Occlusion, Thickness and Curvature with Cycles, and Edge Wear from face angles. Low, High and Invert remap them live without baking again.
- Mask Blend with one packed RGBA mask and an optional macro normal on a chosen UV map. Paint a channel with Blender's texture paint brushes, or bake it from the vertex mask.
- Export checks that make sure engines read the vertex mask as the first color set, with a one-click fix and an FBX round-trip test.
- Export mask textures in the layouts of Rust's Packed Mask, Unity HDRP LayeredLit, Unity Terrain splatmaps, Unreal (packed or landscape layers) or Godot, as 8-bit PNG or TGA.

### Changed
- The sidebar panel has side tabs for Build, Blend and Templates. The Material inspector moved into the Build tab.
- Preset node groups also output their surface (base color, metallic, roughness, normal, height, alpha, emission) next to the BSDF.

## [0.2.0] - 2026-11-24

### Changed
- The tangent switch is now Baked For, with Blender, Unreal Engine and Unity HDRP (per-pixel bitangent) and Unity Built-in/URP and xNormal (per-vertex). Materials set to Unity keep that setting.
- Per-vertex bitangents update by themselves when an object gets the material or a mesh is edited, so Refresh isn't needed for them anymore.

## [0.1.2] - 2026-11-23

### Fixed
- Build and Assign to Selected scan the folder again first, so maps exported since the last scan aren't dropped.
- Meshes with n-gons get Unity tangents too, from a triangulated copy, instead of shading wrong in Unity mode.
- Picking a texture in the thumbnail picker works even if the folder changed after the picker opened.

## [0.1.1] - 2026-11-23

### Fixed
- Textures exported again while Blender was open kept showing their old version with no hint. The panel now warns when textures changed on disk, and turning on Auto Reload reloads them.

## [0.1.0] - 2026-11-22

### Added
- Scan a folder, group textures into sets and build materials from them, matching existing materials by name.
- Presets: Default (Metal/Rough), Default (Specular), Unity Standard, Unity Standard (Specular), Unity Mask Map, Unreal, Unreal Packed, Rust Standard and Rust Standard (Spec/Gloss).
- Channel unpacking, gloss to roughness curves, spec/gloss to metal/rough conversion and DirectX normal conversion inside one node group per preset.
- UDIM tiles, and resolution suffixes like `_2k` in file names.
- Material inspector with a texture picker on each thumbnail, per-channel routing for packed maps, tint, metallic, smoothness and strength sliders, and preset switching.
- Detail normal slot on every preset, with strength and tiling.
- Unity tangents option for normal maps baked for Unity's built-in shaders.
- Refresh, Auto Reload and Neutral View.
- Thumbnails for TGA and other formats Blender doesn't preview.
- `tools/calibrate_gloss.py` to find which gloss curve an exporter uses.
