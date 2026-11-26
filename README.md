# Pengo for the CoCo 3

Native 6809 CoCo 3 port with a playable Act 1–16 round lifecycle, integrated
live GMC SN76489 audio, arcade asset extraction, and standalone GMC cue testers.
This checkout uses LadyBug's layout: `src/`, `scripts/`, `assets/arcade/`, `tiled/`,
generated `build/`, and an HTML `wiki/`.

Run `bash scripts/build.sh game-run` in Ubuntu WSL, or `./pengo.ps1 game-run`
from Windows, to build and launch the GMC cartridge in XRoar with 512 KiB of
emulated CoCo 3 RAM. Select **1ST START** on the credit-start main screen with Space or Enter.
The default controls are the arrow keys to walk and Space or Z to push.
**O** opens Options directly for difficulty, extra-life, and keybinding settings.
Run `bash scripts/build.sh verify-phase6` for the Phase 6 emulator suite.
Run `bash scripts/build.sh verify-phase5` for the integrated audio, gameplay,
cycle, MAME and legacy regression gates (`verify-phase1` through `verify-phase4`,
`verify-gmc-audio`, `verify_assets.py`, `verify_coco_screens.py` and `smoke_tester.py`).
The generated game is `build/pengo.rom`.

## Signal Beacon presentation

Signal Beacon is a standalone 320×192 CoCo 3 GMC cartridge with an original
illustration and two authored cues. It boots into **Tuning**. When the opening
cue finishes, **Signal Locked** lights up and the confirmation cue starts on
the next video frame. Press **Space** when **Space to Replay** lights up.

Run `./pengo.ps1 cue-presentation-run` on Windows or
`bash scripts/build.sh cue-presentation-run` in Ubuntu WSL. To build and
check the audio and display handoff in XRoar, run
`bash scripts/build.sh cue-presentation --verify`. The ROM is
`build/cue-presentation/signal-beacon.rom`.

## Delivered assets

- `assets/arcade/chars_raw2bpp.png`: both banks, 512 upright 8×8 tiles.
- `assets/arcade/sprites_raw2bpp.png`: both banks, 128 upright 16×16 sprites.
- `chars_bank0.png`, `chars_bank1.png`, and matching sprite sheets: sample colour attributes.
- `chars_all_colors.png` and `sprites_all_colors.png`: every tile/sprite under all 128 hardware colour attributes. Raw pixels, palette, lookup and eight waveform tables are also JSON.
- `pengo.tiled-project`: 17 editable 224×288 arcade screen maps in `tiled/`, with a tile layer, sprite objects, and a hidden MAME screenshot reference. They include the original seven snapshots, the credited start and high-score initials screens, and all eight even-act intermissions. Every reconstructed map matches its MAME reference exactly. See `wiki/intermissions.html` for layouts and measured animation timing.
- `assets/arcade/audio/`: all 25 defined ROM cue selectors, LadyBug-compatible command streams, manifests, and paired host-synthesized Namco/GMC WAV previews. Names preserve selector identity; game-event meanings are not yet verified.

The arcade reference maps remain intact. The first CoCo layout adaptation is now
available as `tiled/coco-*.tmx`, using the selected 320×225 RGB mode and original
tile sizes. See the following section for previews and layout decisions.

## CoCo screen layouts

Open `pengo.tiled-project` and choose one of the 17 `coco-*.tmx` maps.
`assets/coco/screens/overview.png` shows all layouts;
individual PNGs and nearest-neighbour 2× previews are in the same folder.

- Maze screens rotate the complete 224×256 arcade maze clockwise into a
  256×224 board at x=8. The right-side 56-pixel panel preserves player scores,
  high score, lives, remaining bees, stage information and copyright. Actors move
  with the maze but keep upright artwork. Score labels are held visible for the
  design preview instead of reproducing a captured blink phase.
- Title, thanks and player-ready content stays centred in a 224-pixel column,
  with 48 black pixels on each side. Vertical gaps are tightened; logo, legend,
  messages and SEGA artwork remain unscaled. Existing status information remains
  at the top/bottom of those layouts.
- The ice scene preserves its central 224 pixels, trims 32 pixels of high sky and
  32 pixels of unused foreground, and extends 48 pixels left/right using reflected
  contiguous patches of existing tiles. Shoreline and mountain joins meet exactly.
  This first attempt has intentionally mirrored edges; visual repetition can be
  revised directly in the separate extension layer. All six characters are retained.

The northern-lights revision restores the complete arcade sky band in a separate
`Full northern lights` layer and `coco-aurora.tsx` tileset. Original sky lines 0–79
are fitted into 48 lines; the final 16 convergence lines retain their positions.
Derived 8×8 tiles keep the cyan ribbons distinct within the CoCo palette. Mountain
outlines, ice and actor positions remain as in the first attempt.

CoCo tilesets quantize the arcade colours to the GIME's 64 RGB choices. Each
screen uses at most 16 palette entries. The maps contain 40×28 tile cells (224
lines), with the 225th hardware line black. Each preview has a matching 36,000-byte
packed `.4bpp` framebuffer and 16-byte `.pal` file. These are assets for later
runtime integration, not a hardware screen viewer.

```sh
bash scripts/build.sh coco-screens
```

PowerShell: `./pengo.ps1 coco-screens`. Generation reads the retained arcade Tiled
maps and atlases; no arcade ROM or MAME session is needed. The verifier checks
complete maze rotation against source pixels, actor positions, exact scene joins,
black side margins, map rendering, palette capacity and packed-frame round trips.
The original arcade verification remains independent.

## Build and listen

Use Ubuntu WSL with Python 3, Pillow, LWTOOLS (`lwasm`), and XRoar with GMC support.
The existing installation supplies these tools and CoCo system ROMs. No commercial arcade or CoCo system ROM is copied into this repository.

```sh
bash scripts/build.sh build
python3 scripts/smoke_tester.py
bash scripts/build.sh audio-tester-run music
```

From PowerShell, use `./pengo.ps1 build` or `./pengo.ps1 audio-tester-run effect-a`.
Six 64 KB GMC images are produced under `build/audio/<library>/audio-tester.rom`.
Only the first 8 KB bank contains code/data; each image is padded for the GMC.
Choose `music`, `music-07`, `music-08`, `music-09`, `effect-a`, or `effect-b`.
Press the displayed digit to play a cue; SPACE stops it. Keys refer to local menu IDs,
not the global manifest IDs. The long music images each contain one selectable cue on key 0.

For physical listening, program a generated image into the same GMC cartridge setup
used for LadyBug and boot it on the CoCo 3. This tester needs the GMC SN76489;
it does not play through the bare CoCo DAC. Physical hardware listening has not been performed.

The Namco-to-GMC conversion preserves three voice pitches and volumes at frame
boundaries, but replaces the eight waveform timbres with square waves and clamps
pitches outside the SN76489's 10-bit period range. The manifest records affected
voice ticks. Arcade timing is 2000/33 Hz; playback uses the CoCo's 60 Hz service.
Music 8 exports one exact 576-tick output cycle, proven against 7200 captured ticks.
Music 9 is complete. The standalone tester stops at each stream end, including the
loop-cycle preview. WAVs are host reconstructions, not recordings of physical hardware
or MAME's final mixer; subframe write timing is not retained in those previews.

## Re-extract from the installed arcade ROM

```sh
bash scripts/build.sh extract
```

Default ROM: `~/mame/roms/pengo.zip`; driver: `pengo`, installed MAME 0.220.
`extract_arcade_gfx.py` and `capture_arcade.py` accept `--rom` overrides.
`capture_cues.py` currently uses the default installed ROM directory.
Natural capture inserts a coin at frame 4800, starts a game, and applies a repeatable
direction/push plan. Additional idle-input runs capture the credited start prompt,
the high-score initials screen, and intermissions for acts 2 through 16. The high-score
run injects a qualifying score into emulator RAM to reach initials entry; the
intermission run uses rack-test progression. Cue capture parks the foreground at the
ROM's `$1866` input-wait loop and drives `$8C60`–`$8CA0` selectors while the original
IRQ sequencer runs. These are controlled captures, not proof of natural cue trigger
coverage.

Builds work from the retained compressed cue trace without requiring an arcade ROM.
Raw capture RAM, decrypted program bytes, Lua, disassembly and intermediate BGRA
files stay under ignored `build/`. Do not add those commercial program bytes to Git.
`build/verification.json` verifies pixel identity, all selectors, bytecode, durations,
PSG write bounds and cartridge capacity. `build/xroar-verification.json` verifies
live code identity, all menus, initial PSG bytes and complete wait/pointer timelines.

See `wiki/index.html` for extraction provenance, audio format, and reused LadyBug lessons.
