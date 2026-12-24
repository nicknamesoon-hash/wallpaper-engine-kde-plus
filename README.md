# wallpaper-engine-kde-plus

An improved build of the [Wallpaper Engine KDE plugin](https://github.com/catsout/wallpaper-engine-kde-plugin)
for **KDE Plasma 6**, plus a desktop app to browse, apply and download your wallpapers.

It renders far more *scene* wallpapers correctly than the stock plugin. It also adds an
experimental SceneScript runtime, so wallpapers can react to the mouse, show clocks and move layers.

> You need to own [Wallpaper Engine on Steam](https://store.steampowered.com/app/431960/).
> The plugin uses the wallpapers and the `assets` folder that Steam downloads. It contains no
> Wallpaper Engine content.

## What's different from upstream

### Scene renderer
- **No more crashes on broken scenes.** Object and particle parse errors are caught per object
  instead of killing plasmashell.
- **No GPU hangs on AMD.** Every sampler a shader declares now gets a fallback texture. Unbound
  descriptors used to hang the GPU ring and freeze the screen.
- **Safe to close at any time.** Switching the wallpaper or logging out while a scene is still
  loading stops the load instead of crashing. The same goes for running out of video memory.
- **Numbers parse the same in every locale.** With a decimal-comma locale, `0.5` could be read
  as `0`.
- **Automatic shader repair.** Many workshop effect shaders are written in HLSL style, which
  GLSL rejects. When a shader fails to compile, the renderer reads the compiler errors and
  rewrites the offending lines, then tries again, up to 16 times. It handles these cases:
  - scalar-to-vector and vector-narrowing conversions;
  - `bool` used in arithmetic, and `%` on floats;
  - assignments to shader inputs;
  - literal-first `max`/`min`, and `uint` math with `int` literals;
  - non-constant `const` declarations;
  - user functions that shadow built-ins;
  - missing `return` statements and closing braces, and `M_PI`;
  - the reserved words `input` and `active` used as names.

  Tested on 182 scenes, failing shaders dropped from 112 in 47 scenes to 23 in 8. Shaders that still fail are skipped, and the rest of the scene renders.
- **Lighting.** `#require LightingV1` and `PerformLighting_V1` are implemented on top of the
  existing PBR code, so lit layers are no longer missing.
- **Keyframe animations** for layer properties (alpha, color, origin, scale, angles). Bezier
  handles and single, loop and mirror modes are supported.
- **Parenting.** Child layers follow their parent's transform.
- **User properties.** The values and conditions in `project.json` are applied to the scene, with
  the user's own values on top (see [Per-wallpaper settings](#per-wallpaper-settings)).
- **Text layers.** Text is drawn with Qt, using the scene's font, size and alignment, and can be
  updated by scripts. A text is anchored at the edge it is aligned to.
- **Aligned layers** keep their aligned edge in place when they are scaled or rotated.
- **Layers with effects** follow their parent, their animation and their script. Position animations
  marked as relative are added to the saved position.
- **Newer formats:** textures in TEXB0004, puppet models in MDLV0023 (including the
  `0x0181000E` vertex layout) and new MDLA animation headers. There is also a guard against
  endless loops on unknown data.
- **Faster load for large scenes.** The staging buffer now grows geometrically, so a heavy
  particle scene compiles its render graph in 19 s instead of more than 150 s.
- **Sound.** A missing or empty sound stream now plays silence instead of crashing.
- **Crashes when wallpapers are switched.** A shared texture handle was closed twice, which could close
  a file of another thread; sounds could read files of a scene that was already gone; and a scene
  that was removed right after it was created took the process down.
- **Non-standard scene sizes** (for example 21:9 scenes on a 16:9 screen). *Crop/fill*, which
  is how Wallpaper Engine itself shows scenes, is now the default display mode. In *fit* mode the
  final pass draws only the scene rectangle, so the bars stay clean black instead of showing
  off-scene layers and the scene's clear color.
- **Fullscreen and project layers.** Post-processing layers that cover the whole screen (tint,
  scan lines, vignette) are drawn over the screen instead of a tiny quad, and project layers no
  longer squeeze scenes with other proportions.

### SceneScript (experimental, off by default)
- A QJSEngine runtime that runs the wallpaper's ES-module scripts, with a 2 s watchdog.
- Supported API:
  - `thisLayer` and `thisScene.getLayer`;
  - `Vec2`, `Vec3`, `Vec4`, `Mat4`, `WEMath`, `WEVector` and `WEColor`;
  - `engine` (frametime, runtime, timers, user properties);
  - `input.cursorWorldPosition`, `shared`, `localStorage` and `createScriptProperties`.
- Scripts can change a layer's origin, angles, scale, visibility, color, alpha and text.
- Scripts can also drive effect settings, switch effects on and off, change particle overrides
  (count, rate, color, alpha, size, lifetime, speed) and set the camera zoom and clear color. This is
  what day/night cycles are usually made of.
- Sound layers can be started, stopped and paused by scripts. Sounds marked "start silent" wait for
  their script.
- Children of a hidden group are hidden with it.
- Audio buffers are a silent stub, so the API exists but sound reactivity does not work.

### Per-wallpaper settings
Many authors ship settings with their wallpaper: colors, sliders, switches, lists, texts, custom
images. The manager shows them in **«Параметри цих шпалер…»** ("Settings of this wallpaper"), and
the plugin applies them to the running wallpaper.
- Supported types: `bool`, `slider`, `color`, `combo`, `textinput`, `scenetexture` (your own
  image), `file` and `directory`. Rows are shown or hidden by the author's conditions.
- Scenes reload with the new values. Web pages get them live through
  `wallpaperPropertyListener`, including folder contents and
  `wallpaperRequestRandomFileForProperty`.
- Only values that differ from the author's defaults are stored, under `user_properties` in
  `~/.config/wekde/wallpaper/<folder name>.json`.
- Settings that the wallpaper reads from its scripts need scene scripts turned on.
- Shortcut launchers (`usershortcut`) are not supported.

### Web wallpapers
- Pages receive their properties again. With newer Qt only the last injected script was kept,
  so the page never got `QWebChannel`.
- Pages can load their own local files again (scripts, images). Newer Qt turned this off as a
  side effect of allowing remote URLs.

### Plugin settings
- **Pause when locked:** pauses while the screen is locked or the lid is closed. On by default.
- **Scene scripts (experimental).**

### Wallpaper manager (`manager/`)
A PySide6 desktop app:
- Browse installed workshop wallpapers with a search box and filters by type.
  Each wallpaper shows whether it is compatible. 18+ items are hidden by default.
- Edit the settings that the wallpaper's author provides.
- Apply a wallpaper to every Plasma desktop in one click.
- Download new wallpapers through the Steam Workshop (`steam://` links, so your Steam
  subscriptions stay the source of truth).
- Check that Wallpaper Engine is installed in a Steam library and that its `assets` folder is present.
- Edit all plugin settings: FPS, fill mode, mouse input, scripts, audio, pause rules and auto-switch.
- **Render GPU selection** for hybrid laptops (for example NVIDIA PRIME offload). This adds a
  systemd drop-in for `plasma-plasmashell.service` and rolls back automatically if the shell
  does not come back.

The manager UI is currently in Ukrainian.

## Install (Arch / CachyOS / other Arch-based distros)

```bash
git clone https://github.com/nicknamesoon-hash/wallpaper-engine-kde-plus.git
cd wallpaper-engine-kde-plus/plugin
makepkg -si
systemctl --user restart plasma-plasmashell
```

The package keeps the name `plasma6-wallpapers-wallpaper-engine-git`, so it replaces the AUR
package. To stop your AUR helper from overwriting it, add this line to `/etc/pacman.conf`:

```
IgnorePkg = plasma6-wallpapers-wallpaper-engine-git
```

Then pick **Wallpaper Engine for Kde** in *Desktop and Wallpaper* settings, and point it at your
Steam library folder.

Install the manager (per user, no root needed; requires `pyside6`):

```bash
sudo pacman -S pyside6
./manager/install.sh
we-wallpaper-manager
```

## Repository layout

| Path | Contents |
| --- | --- |
| `plugin/PKGBUILD` | Builds upstream at pinned commits and applies the patches |
| `plugin/scene-renderer.patch` | Changes to [wallpaper-scene-renderer](https://github.com/catsout/wallpaper-scene-renderer) (`src/backend_scene`) |
| `plugin/plugin.patch` | Changes to the plugin: QML settings and the session monitor for lock and lid |
| `manager/` | The wallpaper manager app |
| `tools/` | Developer test tools: shader survey, render smoke test, black-layer bisection |

## Developer tools

Build the standalone viewer from the patched sources, then run the tests over every
installed scene:

```bash
cd plugin && makepkg -o && cd ..
tools/build-viewer.sh
tools/shader_survey.py /tmp/we-logs     # parse only: shader failures and repairs
tools/render_smoke.py /tmp/we-logs      # 25 s render per scene: crashes, device loss, hangs
```

The tools render on the NVIDIA GPU through PRIME offload by default. Set `WE_TOOLS_NO_PRIME=1`
to use the default GPU.

The viewer reads these debug environment variables:

| Variable | Effect |
| --- | --- |
| `WE_SCRIPTS=1` | Turn on scripts |
| `WE_TIME_OF_DAY=21.5` | Time of day (hours) that scripts see, to test day/night cycles |
| `WE_SHOT=file.png` | Save a screenshot after `WE_SHOT_MS` |
| `WE_DEBUG_ONLY=id,id` / `WE_DEBUG_HIDE=id,id` | Draw only, or hide, these layers |
| `WE_EXIT_AFTER_PARSE=1` | Exit right after the scene is parsed |
| `WE_FILL=0/1/2` | Display mode: stretch, fit or crop (default crop) |
| `WE_USER_DIR=dir` | Folder with per-wallpaper settings (`<folder name>.json`) |
| `WE_RELOAD_MS=n` | Read those settings again every `n` ms |
| `WE_RECREATE_MS=n` | Destroy and create the scene again every `n` ms (shutdown test) |
| `WE_NO_ANIM`, `WE_NO_TEXT`, `WE_NO_PARENT`, `WE_NO_USERPROPS`, `WE_NO_PUPPET_ANIM` | Turn off one feature for A/B tests |

## Known issues

- Some characters render as black silhouettes when a layer has a long effect chain.
- 23 shaders still fail to compile and are skipped (for example `worley`, `pow`/`mix` with
  mismatched vector types, and `ApplyBlending` overloads).
- A few puppet models use animation data that is not understood yet, so they stay static.
- There is no bloom, real HDR output, shadow maps or audio reactivity.
- Video wallpapers behave as in upstream.
- Camera shake is not supported.
- Media integration (track title, cover art) is not available to scenes or web pages. Scene scripts are
  told that nothing is playing, so "now playing" widgets stay hidden.

## Credits and license

Built on [catsout/wallpaper-engine-kde-plugin](https://github.com/catsout/wallpaper-engine-kde-plugin)
and [catsout/wallpaper-scene-renderer](https://github.com/catsout/wallpaper-scene-renderer).
All credit for the original plugin and renderer goes to their authors.

Licensed under **GPL-2.0**, the same license as upstream (see `LICENSE`).
Wallpaper Engine is a trademark of its respective owner. This project is not affiliated with it
or with Valve.
