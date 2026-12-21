# LiveMat

![Blender](https://img.shields.io/badge/Blender-5.2%2B-7fd3ff?style=flat-square) ![Type](https://img.shields.io/badge/Blender-extension-ff8fa3?style=flat-square) ![Python](https://img.shields.io/badge/Python-3.13-c4a7ff?style=flat-square) ![Version](https://img.shields.io/badge/version-0.9.0-ffc36b?style=flat-square) ![License](https://img.shields.io/badge/license-GPL--3.0--or--later-6fd6a0?style=flat-square)

---

Texture sets from Substance 3D Painter, Designer and game pipelines never come in the same shape: metal/rough or spec/gloss, OpenGL or DirectX normals, packed channels or one file per map, and a different suffix for every studio (`_normal`, `_nrm`, `_n`). I got tired of wiring them by hand and getting a color space or a channel wrong. LiveMat recognizes each map from a preset and does the conversions in the shader, so the material in Eevee shades like it did in the tool it came from.

## Features

### Build

- Scans one or more folders (and their subfolders if you want), each with its own preset, groups textures into sets, matches them to materials by name and creates the rest.
- Lists LiveMat materials already in the file, including ones built by scripts, by adding their folders as sources.
- Nine built-in presets for Substance, Unity, Unreal and Rust pipelines.
- Color spaces, channel unpacking, gloss to roughness, spec/gloss to metal/rough and DirectX to OpenGL normals, in one shared node group per preset.
- UDIM tiles and resolution suffixes like `_2k` in file names.
- A Unity-style material inspector with a texture picker on each thumbnail, per-channel routing for packed maps, and tint, metallic, smoothness and strength sliders under each map.
- A detail normal slot on every preset, with its own strength and tiling.
- **Baked For** picks per-pixel tangents (Blender, Unreal Engine, Unity HDRP) or per-vertex ones (Unity Built-in and URP, xNormal).
- **Refresh** picks up new maps. **Auto Reload** updates changed files while you work. Both preserve unsaved edits and packed textures.
- **Neutral View** switches to a neutral view transform for side-by-side checks with Painter, and back.
- Existing node setups are kept in a frame, never deleted, unless **Rebuild** is on.
- Thumbnails for TGA and other formats Blender doesn't preview.

### Blend

- Blend materials mix a Base and one LiveMat material each for R, G and B by an RGBA mask, like Rust's Vertex Blend and Packed Mask Blend shaders, with A as ambient occlusion.
- Blend materials follow their source materials as you edit them, with no update button. The inspector shows a Blend material's Base, R, G and B sources to edit right there.
- Optional height blend with a Factor and Falloff per layer.
- **Vertex Colors** detects existing color attributes on the selected mesh. Edit any RGBA channel with Fill, Paint and Generator layers, independently of the material.
- Each attribute keeps its own stack. The first edit saves **Original Colors**. **Flatten** merges the visible result into a new base and clears all four layer stacks. **Restore Original** discards edits across all four channels, even after flattening.
- A **Brush** like Painter's paints and erases both modes with Blender's own brushes: size, opacity, hardness and a Round, Square or Image tip (load any grayscale alpha). The material preview follows each stroke.
- Generators bake Ambient Occlusion, Thickness and Curvature with Cycles, or Edge Wear from face angles.
- Everything works in Edit Mode: a **Polygon Fill** tool like Painter's, the layer stack, and tools to set, erase, randomize, select by edge angle and save selections. Polygon Fill leaves Alt navigation and every shortcut to your keymap.
- **Mask Blend** uses one packed RGBA texture and an optional macro normal on a chosen UV map, painted with Blender's brushes or baked from the vertex mask.
- **Check FBX Export** reimports a temporary FBX and compares the first color set with the selected attribute at 8-bit precision.
- **Export Mask Texture** saves the mask as 8-bit PNG or TGA for Rust, Unity HDRP LayeredLit, Unity Terrain, Unreal (packed or landscape layers) or Godot.

## Presets

| Preset | Maps | Normal |
|---|---|---|
| Default (Metal/Rough) | Base Color, Metallic, Roughness, Normal, Height, AO, Emissive, Opacity | OpenGL |
| Default (Specular) | Diffuse, Specular, Glossiness, Normal, Height, AO, Emissive, Opacity | OpenGL |
| Unity Standard | Albedo (+ alpha), Metallic (R) + Smoothness (A), Normal, Occlusion (G), Height (G), Emission | OpenGL |
| Unity Standard (Specular) | Albedo (+ alpha), Specular (RGB) + Smoothness (A), Normal, Occlusion (G), Height (G), Emission | OpenGL |
| Unity Mask Map (URP/HDRP) | Base Map (+ alpha), Mask Map (Metal R, AO G, Smoothness A), Normal, Height, Emission | OpenGL |
| Unreal | Base Color, Metallic, Roughness, Normal, AO, Height, Emissive, Opacity | DirectX |
| Unreal Packed | Base Color, ORM (AO R, Roughness G, Metal B), Normal, Height, Emissive, Opacity | DirectX |
| Rust Standard | `_bc`, `_mg` (Metal RGB, Gloss A), `_nrm`, `_ao`, `_disp`, `_mask` (blend mask), `_em`, `_a`, plus older names like `_albedo`, `_normal` or `_metallicsmoothness` | OpenGL |
| Rust Standard (Spec/Gloss) | `_bc` (diffuse), `_sg` (Specular RGB, Gloss A), `_nrm`, `_ao`, `_disp`, `_mask` (blend mask), `_em`, `_a`, plus older names like `_diffuse`, `_normal` or `_specgloss`. For skins and baked LODs | OpenGL |

Every preset also takes a detail normal (`_detail_normal`, `_detail_nrm`, `_detail_n` or `_dnrm`), blended over the main normal like Unity's detail layer. AO loads with its strength at 0 and height with a bump strength of 0, since neither belongs in a physically based material by default. Turn them up in the inspector if you want them.

## Requirements

- Blender 5.2 or newer.

## Install

1. Download `LiveMat-0.9.0.zip` from the [latest release](https://github.com/berczeller/LiveMat/releases/latest).
2. In Blender, open **Edit > Preferences > Get Extensions**, then **Install from Disk** in the top-right menu, and pick the zip.

GitHub's automatic "Source code" archives are not installable add-ons. Use the `LiveMat-0.9.0.zip` asset.

## Usage

Open the sidebar (`N`) in the 3D Viewport or the Shader Editor and go to the **LiveMat** tab.

1. In **Build**, pick the texture folder and a preset, then press **Scan Folder**. The **+** next to the folder adds another folder with its own preset.
2. Untick the sets you want to skip and press **Build Materials**.
3. Tweak the active material in the **Material** panel, in the sidebar or under **Material Properties**.
4. To edit vertex colors, select the mesh and open **Blend > Vertex Colors**. You can skip the material setup steps. Choose an attribute or press **Create Color Attribute** if the mesh has none. Pick R, G, B or A, then paint with **Brush** or fill a selection in Edit Mode.
5. For a material preview, open **Materials** and press **Create Blend Material**. The material keeps its chosen mask when you inspect other attributes. **Use Selected Colors** changes that binding for everyone using the material. Choose **Mask Blend** for texture painting.

**Templates** (your own presets) isn't available yet.

## Known limits

- Open the menu beside **Refresh** to update the active material, selected objects or modified textures. Shared images update everywhere. **Force Rebuild** rebuilds LiveMat nodes. **Force Reload All** discards unsaved edits to external LiveMat images after confirmation.
- Check texture status in the inspector. Press Esc to stop a large build or refresh, then use Undo to revert completed work. Enable **Performance Diagnostics** in Options for timings in Blender's system console.
- Point colors share one value across all faces at a vertex. Corner colors can differ across seams. LiveMat uses raw byte values for byte colors and linear values for float colors. Fill and paint work on face corners, leaving loose vertices alone.
- Layer stacks belong to the mesh and are keyed by attribute name. Keep those names stable while editing. Objects that share a mesh share its edits. Save the .blend to keep layers, snapshots and saved selections.
- FBX carries the combined colors without the editable layers. Finish painting and exit Channel view before exporting. **Export** warns if another set comes first. Use **Export Selected Colors First** to explicitly move the selected set to the front.
- Per-vertex tangents are stored in a `.livemat_bitangent` attribute that FBX doesn't export either. N-gons are triangulated on a temporary copy for it, so the mesh doesn't change.
- In Substance 3D Painter, **Compute tangent space per fragment** off matches the per-vertex targets, on matches the per-pixel ones.
- Every preset reads gloss as plain inverted roughness (`LINEAR`), like Unity's Standard shader. To check what a custom exporter does, export a set once with a roughness map and once with the packed gloss map, then run `tools/calibrate_gloss.py` from this repo to print the best-fitting curve:

      blender -b --factory-startup --python tools/calibrate_gloss.py -- Crate_Roughness.png Crate_mg.tga

## Credits

**Author:** Tom Berczeller

The spec/gloss conversion follows the [Khronos glTF](https://github.com/KhronosGroup/glTF) `KHR_materials_pbrSpecularGlossiness` conversion notes.

The Blend tools are inspired by Damian Lazarski's Vertex Color Channel Tool for 3ds Max.

## License

Released under the [GNU General Public License v3.0 or later](LICENSE), © 2026 Tom Berczeller.
