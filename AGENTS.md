# Pengo

Native 6809 CoCo 3 port of Sega's arcade Pengo. Read `README.md` and
`wiki/index.html` before changing build, extraction, audio or platform code.

- Reuse the established LadyBug patterns recorded in `wiki/lessons.html`.
- Keep arcade reference fidelity separate from CoCo screen adaptation.
- Build through `bash scripts/build.sh build` in Ubuntu WSL. Windows entry:
  `./pengo.ps1 build`.
- Run `python3 scripts/verify_assets.py` after asset/data changes and
  `python3 scripts/smoke_tester.py` after tester changes.
- Keep each tester's live payload within `$C000-$DFFF`, mutable state below
  `$0800`, and framebuffer at `$0800-$7FFF`.
- Preserve explicit cartridge visibility, SCS, PIA sound routing, cold mute and
  PSG write timing. Prove live ROM bytes before runtime diagnosis.
- Store generated outputs and commercial program/system ROM bytes only in
  ignored locations. Retain compact provenance, hashes and verification results.
- Do not rename selector cues as game events without trigger evidence.
- Report emulator checks and physical hardware listening separately.
- Update the HTML wiki when recording platform constraints or lessons.
