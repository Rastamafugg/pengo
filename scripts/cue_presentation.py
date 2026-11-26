#!/usr/bin/env python3
"""Build and verify Signal Beacon, an original CoCo 3 GMC presentation."""

import argparse
import json

from PIL import Image, ImageDraw, ImageFont

import verify_phase1 as platform
from build_audio_assets import Cue, MUSIC, pack_cues
from build_coco_screens import gime_code
from build_gmc import (BANK_BYTES, BUILD, RESIDENT_MAX, SIGNATURE_OFFSET, SIGNATURES,
                       Cartridge, assemble, checked_payload, sha256, verify_lzss)
from gmc_lzss import compress


OUT = BUILD / "cue-presentation"
WIDTH, HEIGHT = 320, 192
FRAME_BASE = 0x0800
AUDIO_WINDOW = 0xE000
TUNING = ((226, 5, 20), (190, 5, 20), (151, 5, 30), (190, 6, 18),
          (169, 5, 20), (134, 5, 30), (151, 6, 18), (127, 5, 20),
          (113, 4, 28), (127, 6, 20), (151, 7, 16), (113, 8, 30))
LOCK = ((134, 4, 10), (101, 3, 20))
BLACK, NAVY, BLUE, TEAL, GRID, AMBER, ICE, STEEL, ASH, WHITE = (
    (0, 0, 0), (0, 0, 85), (0, 0, 170), (0, 85, 85), (0, 85, 170),
    (255, 170, 85), (170, 255, 255), (85, 170, 170), (85, 85, 85), (255, 255, 255),
)
PALETTE = (BLACK, NAVY, BLUE, TEAL, GRID, AMBER, ICE, STEEL, ASH, WHITE, BLACK, BLACK)
TUNING_COLOURS = (AMBER, STEEL, NAVY, NAVY)
LOCK_COLOURS = (STEEL, ICE, NAVY, GRID)
REPLAY_COLOURS = (STEEL, ICE, WHITE, GRID)


def draw_scene():
    scene = Image.new("L", (WIDTH, HEIGHT), 1)
    draw = ImageDraw.Draw(scene)
    draw.fontmode = "1"
    font = ImageFont.load_default()

    title = Image.new("L", (100, 12))
    title_draw = ImageDraw.Draw(title)
    title_draw.fontmode = "1"
    title_draw.text((0, 0), "SIGNAL BEACON", font=font, fill=9)
    title = title.resize((200, 24), Image.NEAREST)
    scene.paste(title, (16, 13), title.point([0] + [255] * 255))
    draw.line((16, 42, 303, 42), fill=4)
    draw.line((16, 42, 54, 42), fill=5, width=2)
    for x, y in ((29, 66), (62, 51), (95, 75), (118, 59), (144, 70), (168, 53),
                 (190, 84), (223, 58), (259, 78), (281, 64), (298, 97)):
        draw.point((x, y), fill=7)

    # Beam facets use an independent palette entry so they appear at lock.
    draw.line((222, 54, 161, 99, 303, 69), fill=15)
    draw.line((253, 52, 161, 99, 282, 89), fill=15)
    draw.polygon(((0, 139), (48, 110), (72, 122), (112, 101), (143, 126),
                  (194, 118), (235, 102), (290, 127), (319, 113), (319, 148), (0, 148)), fill=2)
    draw.line((0, 139, 48, 110, 72, 122, 112, 101, 143, 126), fill=4)
    draw.line((194, 118, 235, 102, 290, 127, 319, 113), fill=4)
    draw.polygon(((0, 145), (52, 138), (108, 142), (158, 131), (212, 141),
                  (272, 136), (319, 142), (319, 153), (0, 153)), fill=3)
    draw.line((0, 151, 319, 151), fill=4)

    # The dish and support are authored as straight lines in native pixels.
    draw.polygon(((149, 113), (158, 113), (172, 141), (135, 141)), fill=8, outline=7)
    draw.line((141, 133, 163, 127, 148, 119), fill=7)
    draw.rectangle((130, 141, 177, 145), fill=7)
    draw.polygon(((126, 83), (143, 98), (169, 105), (190, 102), (177, 115),
                  (157, 117), (137, 104)), fill=4, outline=6)
    draw.line((126, 83, 141, 100, 157, 109, 174, 111, 190, 102), fill=7)
    draw.line((149, 104, 162, 93, 173, 105), fill=7)
    draw.ellipse((160, 91, 164, 95), fill=5)

    draw.rectangle((16, 160, 303, 181), outline=4)
    draw.line((89, 160, 89, 181), fill=4)
    draw.line((188, 160, 188, 181), fill=4)
    draw.rectangle((24, 169, 27, 172), fill=12)
    draw.text((33, 165), "TUNING", font=font, fill=12)
    draw.rectangle((98, 169, 101, 172), fill=13)
    draw.text((107, 165), "SIGNAL LOCKED", font=font, fill=13)
    draw.text((199, 165), "SPACE TO REPLAY", font=font, fill=14)
    return scene


def build():
    OUT.mkdir(parents=True, exist_ok=True)
    scene = draw_scene()
    pixels = scene.tobytes()
    frame = bytes(left << 4 | right for left, right in zip(pixels[::2], pixels[1::2]))
    require = platform.require
    require(FRAME_BASE + len(frame) == 0x8000, "frame must fit exactly in $0800-$7FFF")

    for name, dynamic in (("tuning", TUNING_COLOURS), ("locked", REPLAY_COLOURS)):
        preview = scene.convert("P")
        preview.putpalette([channel for rgb in PALETTE + dynamic for channel in rgb])
        preview.resize((640, 384), Image.NEAREST).save(OUT / f"{name}.png")
    initial = bytes(map(gime_code, PALETTE + TUNING_COLOURS))
    names = ("TUNING_ACTIVE", "LOCK_DIM", "REPLAY_DIM", "BEAM_DIM",
             "TUNING_DIM", "LOCK_ACTIVE", "BEAM_ACTIVE", "REPLAY_ACTIVE")
    colours = (*TUNING_COLOURS, LOCK_COLOURS[0], LOCK_COLOURS[1], LOCK_COLOURS[3], REPLAY_COLOURS[2])
    (OUT / "presentation-palette.inc").write_text(
        "".join(f"{name} equ ${gime_code(rgb):02x}\n" for name, rgb in zip(names, colours))
        + "presentation_palette\n        fcb " + ",".join(f"${value:02x}" for value in initial) + "\n")

    cues = {}
    for selector, (notes, priority) in enumerate(((TUNING, 1), (LOCK, 4))):
        stream = b"".join(bytes((0x10, period & 255, period >> 8, attenuation, 2, wait))
                          for period, attenuation, wait in notes) + b"\0"
        cues[selector] = Cue(stream, sha256(stream), MUSIC, priority)
    audio_pages, _ = pack_cues(cues)
    audio_page = 0x25
    require(not any(audio_pages[page] for page in audio_pages if page != audio_page),
            "Signal Beacon cues must fit on page $25")

    cart = Cartridge()
    for bank, signature in SIGNATURES.items():
        cart.put(f"bank-{bank}-signature", bank, SIGNATURE_OFFSET, signature)
    streams = [(audio_page, 0xA000, audio_pages[audio_page])]
    for page in range(0x38, 0x3C):
        offset = FRAME_BASE if page == 0x38 else 0
        start = (page - 0x38) * 0x2000 + offset - FRAME_BASE
        streams.append((page, 0xA000 + offset, frame[start:start + 0x2000 - offset]))
    offsets = {bank: SIGNATURE_OFFSET + len(signature) for bank, signature in SIGNATURES.items()}
    lines = [f"BANK_{bank}_SIGNATURE equ ${signature.hex()}" for bank, signature in SIGNATURES.items()]
    lines += [f"BANK_SIGNATURE_ADDRESS equ ${0xC000+SIGNATURE_OFFSET:04x}",
              "CORE_ASSET_BYTES equ 2", f"BOOT_STREAM_COUNT equ {len(streams)}", "boot_stream_table"]
    for index, (page, destination, data) in enumerate(streams):
        name = f"page-{page:02x}"
        packed = compress(data)
        verify_lzss(name, data, packed)
        bank = 2 + (index & 1)
        start = offsets[bank]
        end = start + len(packed)
        cart.put(name, bank, start, packed, physical_page=page, destination=destination,
                 expanded_size=len(data), expanded_sha256=sha256(data))
        lines += [f"        fcb {bank},${page:02x}",
                  f"        fdb ${0xC000+start:04x},${0xC000+end:04x}",
                  f"        fdb ${destination:04x},${destination+len(data):04x}"]
        offsets[bank] = end
    (OUT / "pengo-boot-streams.inc").write_text("\n".join(lines) + "\n")
    defines = ("CUE_PRESENTATION=1",)
    boot = assemble("bootstrap", "gmc_bootstrap.s", 2, directory=OUT, definitions=defines)
    resident = assemble("resident", "cue_presentation.s", directory=OUT, definitions=defines)
    cart.put("bootstrap", 0, 0, checked_payload("bootstrap", boot, 0x0800, b"DK"))
    cart.put("resident", 1, 0, checked_payload("resident", resident, RESIDENT_MAX, b"\0\0"))
    cart.put("core-prefix", 1, RESIDENT_MAX, b"\0\0")
    rom = OUT / "signal-beacon.rom"
    rom.write_bytes(cart.image)
    manifest = dict(rom_sha256=sha256(cart.image), framebuffer_sha256=sha256(frame),
                    framebuffer_bytes=len(frame), streams=len(streams), segments=cart.segments)
    return rom, frame, audio_pages[audio_page], initial, manifest


def verify(binary, rom, frame, audio, initial, manifest):
    platform.BUILD = OUT
    symbols = platform.symbols("resident")
    tick_entry = symbols["presentation_tick"]
    tick_end = symbols["presentation_frame_done"]
    scan_column = symbols["presentation_scan_column"]
    state = symbols["PRESENTATION_STATE"]
    slot = symbols["AUDIO_SLOTS"] + symbols["AS_PAGE"]
    opening_ticks = sum(wait for _, _, wait in TUNING)
    answer_ticks = sum(wait for _, _, wait in LOCK)
    finish_tick = opening_ticks + answer_ticks + 1
    states = {0: symbols["STATE_TUNING"], opening_ticks: symbols["STATE_LOCK_PENDING"],
              opening_ticks + 1: symbols["STATE_LOCKED"], finish_tick: symbols["STATE_REPLAY"]}
    playing_states = (symbols["STATE_TUNING"], symbols["STATE_LOCKED"])
    opts = tuple(arg for port in ("0xff02", "0xff40", "0xff41", "0xff99", "0xff9d")
                 for arg in ("-trap", f"write={port}", "-trap-trace-n", "1"))
    require = platform.require
    with platform.xroar(binary, rom, "signal-beacon", opts) as (remote, log):
        remote.point(tick_entry)
        regs = remote.stop_at(tick_entry)
        require(regs["sp"] == 0x07FE, "presentation stack entered the framebuffer")
        require(remote.read(0, 8) == bytes.fromhex("a55ab202b3030005"), "GMC handoff failed")
        live_rom = rom.read_bytes()[BANK_BYTES:BANK_BYTES + RESIDENT_MAX]
        require(remote.read(0xC000, RESIDENT_MAX) == live_rom, "presentation resident differs from ROM")
        require(platform.pages(remote)[:4] == list(range(0x38, 0x3C)), "framebuffer page map")
        require(remote.read(FRAME_BASE, len(frame)) == frame, "initial framebuffer mismatch")
        require(remote.read(0xFFB0, 16) == initial, "initial palette mismatch")
        remote.write(0xFFA7, b"\x25")
        require(remote.read(AUDIO_WINDOW, len(audio)) == audio, "cue page differs from the source stream")
        remote.write(0xFFA7, b"\x3f")
        remote.point(0xFF40, kind=2)
        remote.point(tick_entry, False)
        remote.point(tick_end)
        expected_state = states[0]
        for tick in range(finish_tick + 2):
            remote.stop_at(tick_end)
            expected_state = states.get(tick, expected_state)
            expected_active = expected_state in playing_states
            require(remote.read(state, 1)[0] == expected_state, f"state at tick {tick}")
            require(bool(remote.read(slot, 1)[0]) == expected_active, f"cue activity at tick {tick}")
            if tick in (opening_ticks, finish_tick):
                dynamic = LOCK_COLOURS if tick == opening_ticks else REPLAY_COLOURS
                require(remote.read(0xFFB0, 16) == bytes(map(gime_code, PALETTE + dynamic)),
                        f"display state at tick {tick}")
        require(remote.read(FRAME_BASE, len(frame)) == frame, "framebuffer changed during palette handoff")
        require(platform.pages(remote)[7] == 0x3F, "audio scope leaked")

    port_writes = []
    tick_writes = []
    cold_mutes = []
    psg = cold_mutes
    for pc, code, value, _ in platform.trace_records(log):
        if pc == scan_column:
            psg = []
            tick_writes.append(psg)
        if code == "b7ff41":
            psg.append(value)
        if code in ("b7ff99", "fdff9d", "b7ff40"):
            port_writes.append((code, value))
    require(len(tick_writes) == finish_tick + 2, "incomplete VBlank trace")
    require(cold_mutes == [0x9F, 0xBF, 0xDF, 0xFF] * 3, "cold mute sequence")
    require(tick_writes[0] == [0x82, 0x0E, 0x95], "opening tone did not start on tick 0")
    require([value for code, value in port_writes if code == "b7ff40"] == [2, 3, 1, 2, 3, 2, 3, 2],
            "unexpected GMC bank select sequence")
    require(("b7ff99", 0x1E) in port_writes and ("fdff9d", 0xE1) in port_writes,
            "display geometry writes missing")
    require(tick_writes[opening_ticks] == [0x9F], "opening cue did not end on its release tick")
    require(tick_writes[opening_ticks + 1] == [0x86, 0x08, 0x94], "answer did not start on the next tick")
    require(tick_writes[finish_tick] == [0x9F], "answer cue did not end before replay was enabled")
    result = dict(status="pass", **manifest, opening_ticks=opening_ticks, answer_ticks=answer_ticks,
                  lock_screen_tick=opening_ticks, answer_start_tick=opening_ticks + 1,
                  replay_enabled_tick=finish_tick, post_handoff_bank_writes=0,
                  psg_at_handoff=tick_writes[opening_ticks:opening_ticks + 2])
    (OUT / "verification.json").write_text(json.dumps(result, indent=2) + "\n")
    print(f"PASS: Signal Beacon release on tick {opening_ticks}, answer on {opening_ticks + 1}, "
          f"replay enabled on {finish_tick}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--xroar", default="xroar")
    args = parser.parse_args()
    if args.verify:
        (OUT / "verification.json").unlink(missing_ok=True)
    rom, frame, audio, palette, manifest = build()
    print(f"Built {rom.relative_to(BUILD.parent)} ({rom.stat().st_size} bytes)")
    if args.verify:
        verify(args.xroar, rom, frame, audio, palette, manifest)


if __name__ == "__main__":
    main()
