# Saugus: the Windows-PC steps (KsEditor -> drivable in Assetto Corsa)

Everything up to the FBX is automatic. These are the steps that need Assetto Corsa's own tools on Windows.
Expect about 30-45 minutes the first time, and about 5 minutes for later rebuilds once the persistence file is saved.

## What you get from the pipeline
```
ac_track/
  kseditor_input/        <- load this in KsEditor
    saugus.fbx
    texture/             (17 aerial-photo textures + road, sidewalk, curb and paint textures)
  saugus/                <- this becomes  ...\assettocorsa\content\tracks\saugus\
    ui/ui_track.json, ui/preview.png, ui/outline.png
    map.png, data/map.ini, data/surfaces.ini
    ai/                  (empty for now)
```

## 1. Install the tools (once)
1. **Assetto Corsa SDK**: in Steam, go to Library, pick "Tools" from the dropdown and install **Assetto Corsa SDK**.
   KsEditor is in `...\steamapps\common\Assetto Corsa SDK\editor\ksEditor.exe` (the exact path can differ by SDK version).
2. **Content Manager** (free, recommended): this is the easiest way to launch a single track and check it.
3. Optional: **Custom Shaders Patch (CSP)**. Not needed for v0.2, but useful later for rain, lights and night.

## 2. Open the FBX
1. Start `ksEditor.exe`, then **File > Load FBX** and pick `kseditor_input\saugus.fbx`.
   Keep the `texture` folder next to the FBX. KsEditor finds textures by file name there.
2. Wait. It's about 2.3M triangles, so loading takes a minute or two.
3. **Scale check:** find the `AC_START_0` empty and look at a lane. It should be about 3.5 m wide (KsEditor shows
   coordinates in metres). If everything is 100x too big or too small, tell Claude, and the pipeline will
   re-export with `--fbx-scale 0.01` (or 100).

## 3. Materials (shaders)
Open the **Materials** tab. There are about 35 materials. Set them all to `ksPerPixel` with txDiffuse as below:

| Material | txDiffuse file | What it is |
|---|---|---|
| `ortho_g*` (17 of them) | `ortho_g*.jpg` | aerial photo on the terrain |
| `asphalt_new` | `asphalt_new.jpg` | Route 1, ramps, numbered routes, bridge decks |
| `asphalt_arterial` | `asphalt_arterial.jpg` | main roads (Essex St, Central St, Lincoln Ave...) |
| `asphalt_worn` | `asphalt_worn.jpg` | side streets: older, cracked and patched |
| `chipseal`, `gravel`, `dirt` | same-name `.jpg` | the unpaved and surface-treated streets |
| `sidewalk` | `sidewalk.jpg` | concrete sidewalks |
| `curb` | `curb.jpg` | granite curb faces (also used for bridge slabs) |
| `jersey_concrete`, `bridge_concrete` | `sidewalk.jpg` / `curb.jpg` | barriers, bridges |
| `line_white`, `line_yellow` | `paint_white.jpg` / `paint_yellow.jpg` | lane markings |
| `trees` | `trees.png` | **shader `ksPerPixelAT`** (alpha test) so the leaves are cut out; 100k trees as crossed cards |
| `sign_atlas_0`, `sign_atlas_1` | `sign_atlas_0.png` / `_1.png` | street-name sign blades |
| `sign_post` | `curb.jpg` | sign posts |
| `invisible_wall` | any | **select objects `1WALL_TOWNLINE_*` and untick "Renderable"** (keep them, they are the out-of-town wall) |

Physics comes from the object names, not the materials: `1ROAD` (new asphalt), `1WORN`, `1CHIPSEAL`, `1GRAVEL`, `1DIRT`,
`1CURB`, `1SIDEWALK`, `1GRASS`, `1WALL`. The track's `data/surfaces.ini` (already in the track folder) defines the
custom ones. Worn asphalt is slightly lumpy, and gravel and dirt have less grip and get dusty.

Tips:
- Multi-select all `ortho_g*` materials and set the shader once.
- If a material shows as missing or black, its texture file isn't in `texture\` next to the FBX.
- **Save the persistence file** (File menu, "Save persistence"). It's a small `.ini` that remembers every shader setting.
  On the next build, load the new FBX and then load persistence, and all materials are set again.

## 4. Export the KN5
- **File > Save KN5** (the menu may also say "Export KN5 track"). Name it **`saugus.kn5`**. The name must match the track folder, in lowercase.
- Put `saugus.kn5` into the `saugus\` track folder from the pipeline, then copy that whole folder to
  `...\steamapps\common\assettocorsa\content\tracks\saugus\`.

## 5. First drive
1. In Content Manager, go to Drive > Practice, pick track **Saugus, MA** and any road car, then Go.
2. You spawn in **Saugus Center**, on Central St just north of the Central / Main / Hamilton St junction by Town Hall, facing south into the centre. There are 12 slots in single file, so up to 12 cars.
3. Things to check and report back:
   - The car faces south down Central St toward the centre, not sideways or backwards (spawn rotation).
   - Driving onto grass or lots works, and you can't leave town (invisible wall plus jersey barriers at every road out).
   - Bridges: drive over Essex St, Main St and Walnut St over Route 1, then under them on Route 1.
   - FPS. If it's low, say so: terrain density is one setting (`--terrain-area`, `--far-area`).
   - Anything floating, sunk, or with a hole.
   - Curbs: you should feel a sharp 15 cm bump driving onto a sidewalk. Tell me if it's too harsh or doesn't register.

## Finding your way
- The in-game map (`map.png`) names the main roads and marks Saugus Center. Content Manager's map app and the CSP minimap both use it.
- `saugus_street_map.png` names every street. Put it on a second screen or phone.
- Every junction of two named streets has a green street-name sign (491 of them).
- Trees, signs and markings have no collision. You can't hit a tree, which keeps free roam forgiving.

## 6. AI line (optional, for traffic or AI opponents later)
In Content Manager or AC, use the AI-line recording app on a lap you choose (for example a Route 1 to Essex St to Main St loop).
This writes `ai\fast_lane.ai`. For free roam with nobody else, you can skip it.

## Known limits of v0.2
- No 3D buildings yet. The aerial photo is draped on the ground, so roofs are flat images. Trees are 3-card billboards from lidar positions and heights.
- Bridge undersides are simple concrete slabs, and the aerial photo under each bridge still shows the deck.
- Lane markings stop 12 m short of junctions. There are no crosswalks or stop bars yet.
- Curbs have no driveway cuts yet, so pulling into a driveway means driving over the curb.
- Road textures are generated per road type. They aren't photos of the real patches on each street.
- Some MassDOT roads are private (condo loops, etc.) and are included. Parking lots are drivable as grass physics.
