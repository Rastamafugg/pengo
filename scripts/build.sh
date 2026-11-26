#!/usr/bin/env bash
set -euo pipefail
ROOT=$(cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ROOT"
case "${1:-build}" in
  game)
    PYTHONDONTWRITEBYTECODE=1 python3 scripts/build_gmc.py
    ;;
  game-run)
    "$0" game
    exec xroar -machine coco3 -ram 512 -ram-init random -cart-type gmc \
      -cart-rom "$ROOT/build/pengo.rom" -cart-autorun -tv-input rgb
    ;;
  verify-phase1)
    PYTHONDONTWRITEBYTECODE=1 python3 scripts/build_gmc.py --phase1
    PYTHONDONTWRITEBYTECODE=1 python3 scripts/verify_phase1.py "${@:2}"
    ;;
  verify-phase2)
    PYTHONDONTWRITEBYTECODE=1 python3 scripts/build_gmc.py --phase2
    PYTHONDONTWRITEBYTECODE=1 python3 scripts/verify_phase2.py "${@:2}"
    ;;
  verify-phase3)
    PYTHONDONTWRITEBYTECODE=1 python3 scripts/build_gmc.py --phase3
    PYTHONDONTWRITEBYTECODE=1 python3 scripts/verify_phase3.py "${@:2}"
    ;;
  verify-phase4)
    PYTHONDONTWRITEBYTECODE=1 python3 scripts/build_gmc.py --phase4
    PYTHONDONTWRITEBYTECODE=1 python3 scripts/verify_phase4.py "${@:2}"
    ;;
  verify-phase5)
    PYTHONDONTWRITEBYTECODE=1 python3 scripts/build_gmc.py --phase5
    PYTHONDONTWRITEBYTECODE=1 python3 scripts/verify_phase5.py "${@:2}"
    ;;
  verify-phase6)
    "$0" game
    PYTHONDONTWRITEBYTECODE=1 python3 scripts/verify_phase6.py "${@:2}"
    ;;
  verify-gmc-audio)
    PYTHONDONTWRITEBYTECODE=1 python3 scripts/verify_gmc_audio.py "${@:2}"
    ;;
  cue-presentation|cue-presentation-run)
    PYTHONDONTWRITEBYTECODE=1 python3 scripts/cue_presentation.py "${@:2}"
    if [[ "$1" == cue-presentation-run ]]; then
      exec xroar -machine coco3 -ram 512 -ram-init random -cart-type gmc \
        -cart-rom "$ROOT/build/cue-presentation/signal-beacon.rom" -cart-autorun -tv-input rgb
    fi
    ;;
  coco-screens)
    python3 scripts/build_coco_screens.py
    python3 scripts/verify_coco_screens.py
    ;;
  extract)
    python3 scripts/extract_arcade_gfx.py
    python3 scripts/capture_arcade.py
    python3 scripts/export_screens.py
    python3 scripts/capture_arcade.py --frames 9000 --coin-frame 1200 --start-frame 1230 \
      --easy --five-lives --input-plan idle --score-tens 2001 --score-frame 1630 \
      --samples 7320 --sample-interval 0 --out build/highscore-capture
    python3 scripts/export_screens.py --capture-dir build/highscore-capture \
      --screens-json scripts/screen_frames/highscore-entry.json --append-manifest
    python3 scripts/capture_arcade.py --frames 15000 --coin-frame 1200 --start-frame 1230 \
      --easy --five-lives --rack-test --input-plan idle \
      --samples 2400,3840,5280,6720,8160,9360,10800,12000 --sample-interval 0 \
      --out build/intermission-capture
    python3 scripts/export_screens.py --capture-dir build/intermission-capture \
      --screens-json scripts/screen_frames/intermissions.json --append-manifest
    python3 scripts/analyze_intermission_sprites.py --capture-dir build/intermission-capture \
      --out build/intermission-capture/intermission-actors.json
    python3 scripts/build_intermission_overview.py
    python3 scripts/capture_cues.py
    "$0" build --refresh-capture
    ;;
  build|audio-tester)
    "${AUDIO_PYTHON:-python3}" scripts/build_audio.py "${@:2}"
    for group in music music-07 music-08 music-09 effect-a effect-b; do
      lwasm -9 --format=raw --output="build/audio/$group/audio-tester.rom" \
        --list="build/audio/$group/audio-tester.lst" --symbols \
        --map="build/audio/$group/audio-tester.map" \
        -I "$ROOT/build/audio/$group" -I "$ROOT/src/audio_tester" src/audio_tester/main.s
    done
    python3 scripts/verify_assets.py
    if [[ "${1:-build}" == build ]]; then
      "$0" game
    fi
    ;;
  audio-tester-run)
    "$0" build
    group=${2:-music}
    case "$group" in music|music-07|music-08|music-09|effect-a|effect-b) ;; *) echo 'Unknown cue group' >&2; exit 2;; esac
    exec xroar -machine coco3 -ram 512 -ram-init random -cart-type gmc \
      -cart-rom "$ROOT/build/audio/$group/audio-tester.rom" -cart-autorun -tv-input rgb
    ;;
  *) echo 'usage: scripts/build.sh {game|game-run|verify-phase1|verify-phase2|verify-phase3|verify-phase4|verify-phase5|verify-phase6|verify-gmc-audio|cue-presentation [--verify]|cue-presentation-run|extract|build|coco-screens|audio-tester|audio-tester-run [music|effect-a|effect-b]}' >&2; exit 2;;
esac
