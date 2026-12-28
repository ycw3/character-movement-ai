# character-movement-ai

MikuMikuDance (MMD) characters in VR with [LÖVR](https://lovr.org): rigged, animated, with faces, hair and skirts that
move, and a library of 50 everyday movements any of them can perform.

## Try it

You need LÖVR **0.19.1 or newer** (earlier versions have a blend shape bug that breaks faces), and Python 3.9+ with
`numpy` and `Pillow` to import the models. The models themselves aren't in this repository; see [Models](#models).

```bash
pip install numpy pillow
```

```bash
python3 tools/import_pmx.py path/to/model1.zip path/to/model2.zip
```

```bash
lovr .
```

| | Headset | Desktop simulator |
|---|---|---|
| Choose a movement or character | point at the menu, trigger | mouse, right button |
| Select a character on stage | point at them, trigger | same |
| Walk / run the selected character | right stick (push further to run) | `I` `J` `K` `L`, `Shift` to walk |
| Remove a character | choose them again in the menu | same |
| Everyone at once | "Everyone together" | same |

On a Quest, install the LÖVR APK, import on your computer, then copy the project over:

```bash
adb push --sync ./. /sdcard/Android/data/org.lovr.app/files
```

`config.lua` sets who is on stage. A standalone Quest starts with one character and no ink outlines; each character is
35–77 thousand vertices, so add more with care.

## Movements

↻ marks loops. The rest play once and return to `idle` (sitting and lying down stay down).

| | |
|---|---|
| Moving (11) | `idle`↻, `walk`↻, `run`↻, `walk_back`↻, `step_left`↻, `step_right`↻, `turn_left`, `turn_right`, `jump`, `crouch`↻, `sneak`↻ |
| Posture (7) | `sit_down`, `sit_idle`↻, `stand_up`, `kneel`, `lie_down`, `sleep`↻, `get_up` |
| Gesture (17) | `wave`, `wave_big`, `bow`, `nod`, `shake_head`, `point`, `beckon`, `stop`, `thumbs_up`, `peace`, `clap`↻, `handshake`, `high_five`, `salute`, `shrug`, `blow_kiss`, `heart` |
| Feeling (8) | `laugh`, `cry`↻, `angry`↻, `cheer`, `think`↻, `surprised`, `shy`↻, `sigh` |
| Everyday (7) | `talk`↻, `look_around`, `stretch`, `yawn`, `pick_up`, `drink`, `dance`↻ |

From code:

```lua
local Character = require 'src.character'
local miku = Character.new('sour_miku_chunweilai')

miku:play('wave')                         -- blends from whatever they were doing
miku:play('sit_down')                     -- continues into sit_idle by itself
miku:play('bow', { after = 'wave' })      -- choose what follows
miku:steer(vx, vz, dt)                    -- walk or run in a direction, every frame
miku:lookAt(x, y, z)                      -- eyes, head and neck
miku:setMorph('あ', .8)                   -- face, on top of the movement

miku:update(dt)  miku:draw(pass)          -- each frame
```

Walks play in place unless driven by `steer`; `motions/index.lua` records each one's natural speed.

**Add your own**: put any `.vmd` file in `motions/custom/` and it appears in the menu. Or write one in
`tools/make_motions.py`, where a movement is a few key poses:

```python
@movement('stop', 'Stop', 'Gesture', 2.0, look=.9)
def stop(m):
    once(m)                                                            # start and end standing
    push = m.R(pos=(-.02, .06, .88), palm=(0, .05, 1), fingers=(0, 1, 0), shape='open')
    m.key(.5, push, twist=10)
    m.key(1.4, push, twist=10)
```

```bash
python3 tools/make_motions.py --fit
```

Two tools help without a headset. `preview` draws a movement as a strip of images; `check` looks for loops that jump,
feet that slide, miss or sink, on every character.

```bash
lovr . preview sour_luka_white wave,bow 8 three
```

```bash
lovr . check
```

## How it works

- **Importing** (`tools/import_pmx.py`). Each PMX becomes a standard glTF file (mesh, skeleton, weights, facial blend
  shapes), which LÖVR skins on the GPU, plus `rig.lua` for what glTF can't express. Meshes are split because LÖVR allows
  255 joints per skin and these models have 230–580 bones.
- **Movement format**. VMD, MMD's own: keyframes per named bone at 30 fps. MMD models share bone names and rest pose,
  so one file works on all of them. `--fit` also solves each movement for each character's proportions, so hands
  really meet when clapping.
- **Skeleton** (`src/skeleton.lua`). Animation, then "append" bones that copy others, then IK. Legs are driven by IK
  goals (`足ＩＫ`), so feet stay planted while hips move. Arms are plain rotations at run time; their IK happens when
  the movements are generated.
- **Hair and clothes** (`src/springs.lua`). Spring bones with body collision, instead of MMD's full physics.
- **Look** (`src/toon.lua`). MMD's toon ramps, sphere maps and outlines.

## Models

The models are other people's work and are deliberately not committed (`characters/` is ignored). The importer copies
each author's terms to `characters/<id>/readme-original.txt`. In short, for the ones this was built with:

- Sour式 Luka, Miku, Rin, Len and Provence (by Sour暄): no commercial, R-18, political or religious use. Editing and
  redistribution are allowed with the readme included, but parts can't be moved to other models.
- カノン (by かこみき): no commercial use, no gore. Edited copies may be shared only under the conditions in its readme.
