#!/usr/bin/env python3
"""Qualify Phase 2 ROM packing, pixel identity, and active compositor timing."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET

from PIL import Image

import build_coco_screens as layout
import build_phase2_assets as assets
import verify_phase1
from build_gmc import BANK_BYTES, BUILD, ROOT, Cartridge, checked_payload, sha256, verify_lzss
from gmc_lzss import compress, decompress
from verify_coco_screens import tile_grid, rgb
from verify_phase1 import (alias_fixture, expected_map, pages, read_state, require, symbols,
                           trace_records, verify_mame, xroar)

BUILD = BUILD / "phase2"
ROM = BUILD / "pengo.rom"
RECEIPT = BUILD / "phase2-verification.json"
BOOT_OK = bytes.fromhex("a55ab202b3030006")
ACTIVE_CPU_LIMIT = 27000


def negative_guards():
    cart = Cartridge()
    cart.put("last readable byte", 0, 0x3DFF, b"\x01")
    cases = {
        "empty segment": lambda: cart.put("empty", 0, 0, b""),
        "invalid bank": lambda: cart.put("bank 4", 4, 0, b"\x01"),
        "negative source": lambda: cart.put("negative", 0, -1, b"\x01"),
        "unreadable bank spill": lambda: cart.put("spill", 1, 0x3DFF, b"\x01\x02"),
        "overlapping bank payload": lambda: cart.put("overlap", 0, 0x3DFF, b"\x01"),
        "oversized resident": lambda: checked_payload("resident", bytes(8193), 8192),
        "malformed resident": lambda: checked_payload("resident", b"\x00\x01", 8192, b"\x00\x00"),
        "oversized scoped page": lambda: checked_payload("page", bytes(7681), 7680),
        "page-crossing sprite": lambda: assets.checked_append(bytearray(7679), b"\x00\x00", "sprite"),
        "malformed sparse run": lambda: assets.decode_sparse(b"\x09\x00", bytearray(2560), 0),
        "malformed cold recipe": lambda: assets.decode_screen(bytes(20), 0xE000, 20),
        "truncated LZSS": lambda: verify_lzss("truncated", b"x", b"\x01"),
        "LZSS match underflows": lambda: verify_lzss("underflow", b"xxx", b"\x00\x00\x10"),
        "LZSS destination overrun": lambda: verify_lzss("overrun", b"xx", b"\x01x\x00\x10"),
        "LZSS content mismatch": lambda: verify_lzss("mismatch", b"x", b"\x01y"),
        "LZSS trailing data": lambda: verify_lzss("trailing", b"x", b"\x01x\xff"),
    }
    snapshot = bytes(cart.image), list(cart.segments)
    for name, fail in cases.items():
        try:
            fail()
        except ValueError:
            require((bytes(cart.image), cart.segments) == snapshot, f"{name}: rejection mutated cartridge")
        else:
            raise RuntimeError(f"{name}: malformed input was accepted")
    return list(cases)


def rom_payloads(rom, manifest):
    require(len(rom) == 65536 and sha256(rom) == manifest["rom_sha256"], "ROM identity failed")
    cart = Cartridge()
    payloads = {}
    for segment in manifest["segments"]:
        bank = segment["bank"]
        raw = rom[bank * BANK_BYTES + segment["start"]:bank * BANK_BYTES + segment["end"]]
        require(len(raw) == segment["size"] and sha256(raw) == segment["sha256"], "ROM segment identity failed")
        cart.put(segment["name"], bank, segment["start"], raw)
        if "physical_page" not in segment:
            continue
        page = segment["physical_page"]
        require(page not in payloads, f"duplicate physical owner {page:#x}")
        if "expanded_size" in segment:
            if segment.get('compression') == 'zx0-classic':
                from gmc_zx0 import decompress as unpack_boot
                raw = unpack_boot(raw, segment['expanded_size'])
            else:
                raw = decompress(raw, segment["expanded_size"])
            require(sha256(raw) == segment["expanded_sha256"], f"expanded page {page:#x} digest mismatch")
        checked_payload(f"page {page:#x}", raw, 8192 if page == 0x3E else 7680)
        payloads[page] = raw
    require(bytes(cart.image) == rom, "nonempty bytes outside declared ROM segments")
    return payloads


def atlas_tile(sheet, index, size, columns):
    left, top = index % columns * size, index // columns * size
    return sheet.crop((left, top, left + size, top + size))


def unpack(data):
    return bytes(nibble for byte in data for nibble in (byte >> 4, byte & 15))


def packed(pixels):
    return bytes(first * 16 + second for first, second in zip(pixels[::2], pixels[1::2]))


def read_sources(payloads, manifest):
    core = payloads[0x3F]
    art = manifest["assets"]
    colors = json.loads((ROOT / "assets/arcade/palette.json").read_text())
    prom = {tuple(colors[pen]): slot for slot, pen in enumerate(assets.FIXED_PENS)}
    expected_body = bytes.fromhex("12 24 36 3d 34 37 19 30") * 2
    require(bytes(core[15:256:16]) == expected_body, "incorrect act body shades")
    fixed_codes = bytes.fromhex("00 09 1b 3f 24 26 12 36 35 3d 34 37 0f 2d 19")
    palette_checks = []
    for act, (body, recorded) in enumerate(zip(assets.BODY_PENS, art["act_palettes"]), 1):
        live = core[(act - 1) * 16:act * 16]
        require(live == bytes(recorded) and live[:15] == fixed_codes, f"act {act}: palette slot mismatch")
        assignments = {}
        for code, pen in zip(live, (*assets.FIXED_PENS, body)):
            color = colors[pen]
            require(code not in assignments or assignments[code] == color, f"act {act}: distinct pens collide")
            assignments[code] = color
        palette_checks.append(dict(act=act, distinct_arcade_pen_collisions=0, body_gime=live[15]))

    chars = Image.open(ROOT / "assets/arcade/chars_all_colors.png")
    masks = Image.open(ROOT / "assets/arcade/chars_raw2bpp.png")
    sprite_atlas = Image.open(ROOT / "assets/arcade/sprites_all_colors.png")
    lookups = json.loads((ROOT / "assets/arcade/color_lookup.json").read_text())

    def character(code, attr):
        return atlas_tile(chars, attr * 512 + code, 8, 128)

    def quartet(code, attr):
        image = Image.new("RGB", (16, 16))
        for index in range(4):
            image.paste(character(code + index, attr), (index % 2 * 8, index // 2 * 8))
        return image

    def slots(image):
        return bytes(prom[color] for color in image.getdata())

    cursor = 256
    blocks = {}
    for name, code, attr in art["blocks"]:
        image = Image.new("RGB", (16, 16)) if code is None else quartet(code, attr).transpose(Image.ROTATE_270)
        expected = slots(image)
        require(unpack(core[cursor:cursor + 128]) == expected, f"{name}: block pixels differ from arcade atlas")
        cursor += 128
        blocks[name] = expected
    for name, codes in art["walls"].items():
        wide = name.startswith("vertical")
        image = Image.new("RGB", (16 if wide else 8, 16 if len(codes) == 2 and not wide else 8))
        for index, code in enumerate(codes):
            image.paste(character(code, 9), (index * 8, 0) if wide else (0, index * 8))
        expected = slots(image.transpose(Image.ROTATE_270))
        size = len(expected) // 2
        require(unpack(core[cursor:cursor + size]) == expected, f"{name}: wall pixels differ from arcade atlas")
        cursor += size
    glyphs = {}
    for name, code in art["glyphs"].items():
        expected = bytes(bool(any(pixel)) for pixel in atlas_tile(masks, code, 8, 16).getdata())
        require(bytes((byte >> shift) & 1 for byte in core[cursor:cursor + 8] for shift in range(7, -1, -1))
                == expected, f"{name}: glyph mask differs from arcade atlas")
        cursor += 8
        glyphs[name] = expected
    require(cursor == len(core), "core asset page contains unaccounted bytes")

    sprites = {}
    intervals = {page: [] for page in (0x35, 0x36, 0x37)}
    for name, record in art["sprites"].items():
        code, attr, mirror = record["source"]
        if attr is not None:
            image = atlas_tile(sprite_atlas, attr * 128 + code, 16, 64)
            if mirror:
                image = image.transpose(Image.FLIP_LEFT_RIGHT)
            body = tuple(colors[lookups[attr][2]]) if name.startswith("bee_") else None
            expected = bytes(0 if alpha == 0 else 15 if color == body else prom[color]
                             for *channels, alpha in image.getdata() for color in [tuple(channels)])
        elif code == 500:
            expected = slots(quartet(0x98, 0x10))
        else:
            digits = str(code)
            step = 3 if len(digits) == 5 else 4
            image = Image.new("L", (16, 16))
            start = (13 - step * (len(digits) - 1)) // 2
            for digit, text in enumerate(digits):
                mask = atlas_tile(masks, ord(text), 8, 16).convert("L")
                left, top, right, bottom = mask.getbbox()
                for y in range(5):
                    for x in range(3):
                        if mask.getpixel((round(left + x * (right - 1 - left) / 2),
                                          round(top + y * (bottom - 1 - top) / 4))):
                            image.putpixel((start + digit * step + x, 5 + y), 7)
            expected = image.tobytes()
        sprites[name] = expected
        require(len(record["versions"]) == 2, f"{name}: missing sprite alignment")
        for odd, version in enumerate(record["versions"]):
            page, start = version["page"], version["address"] - 0xE000
            end = start + version["size"]
            require(page in intervals and 0 <= start < end <= len(payloads[page]) <= 7680,
                    f"{name}: sprite stream crosses a scoped window")
            intervals[page].append((start, end))
            backdrop = bytes([0xCA]) * (160 * 16)
            rendered = assets.decode_sparse(payloads[page][start:end], bytearray(backdrop), odd)
            expected_pixels = bytearray(unpack(backdrop))
            stamp(expected_pixels, expected, 16, odd, 0, True)
            require(unpack(rendered) == expected_pixels, f"{name}: sparse pixels or preserved nibbles differ")
    for page, stream_intervals in intervals.items():
        ordered = sorted(stream_intervals)
        extra = art.get("opaque_bee_walks", {})
        end = extra["address"] - 0xE000 if extra.get("page") == page else len(payloads[page])
        require(ordered[0][0] == 0 and ordered[-1][1] == end and
                all(first[1] == second[0] for first, second in zip(ordered, ordered[1:])),
                f"sprite page {page:#x}: overlap or unaccounted bytes")
    return palette_checks, blocks, glyphs, sprites


def cold_references(payloads, screens):
    layout.CHAR_ATLAS = Image.open(ROOT / "assets/coco/chars_all_colors.png")
    layout.SPRITE_ATLAS = Image.open(ROOT / "assets/coco/sprites_all_colors.png")
    layout.AURORA_ATLAS = Image.open(ROOT / "assets/coco/aurora.png")
    references = {}
    expected_names = {name for group in assets.SCREEN_GROUPS.values() for name in group}
    require(set(screens) == expected_names, "missing static CoCo screen recipes")
    for name, record in screens.items():
        page = payloads[record["page"]]
        address, size = record["address"], record["recipe_bytes"]
        require(len(compress(page[address - 0xE000:address - 0xE000 + size])) == record["recipe_lzss_bytes"],
                f"{name}: recipe compressed byte count differs")
        palette, pixels = assets.decode_screen(page, address, size)
        tmx = ET.parse(ROOT / f"tiled/coco-{name}.tmx").getroot()
        layers = [(layer.get("name"), tile_grid(layer)) for layer in tmx.findall("layer") if layer.get("visible") != "0"]
        source = layout.render(layers, [])
        colors = [rgb(code) for code in palette]
        reference = bytes(colors.index(color) for color in source.getdata())
        require(unpack(pixels) == reference, f"{name}: recipe differs from static Tiled pixels")
        references[name] = (bytes(palette), reference)
    return references


def stamp(frame, pixels, width, left, top, transparent=False):
    for index, value in enumerate(pixels):
        if value or not transparent:
            frame[(top + index // width) * 320 + left + index % width] = value


def reference_frame(background, blocks, glyphs, sprites, step):
    result = bytearray(background)
    if step < 0:
        return packed(result)
    ice = step % 4 >= 2
    stamp(result, blocks["ice" if ice else "empty"], 16, 240, 200)
    stamp(result, bytes(6 * bit for bit in glyphs["8" if ice else "0"]), 8, 296, 24)
    movement = (step % 4) * 2
    for x, y, name in ((246, 196, "bee_walk_down_0"), (251, 200, "bee_walk_up_0"),
                       (254, 192, "bee_walk_left_0"), (260, 198, "bee_walk_right_1"),
                       (256, 190, "ice"), (252, 194, "pengo_walk_down_1")):
        pixels = blocks[name] if name == "ice" else sprites[name]
        stamp(result, pixels, 16, x + movement, y, name != "ice")
    return packed(result)


def framebuffer(remote, owner, expected):
    live = remote.read(0x2000, 36000)
    role = "AB"[owner]
    if live != expected:
        bad = next(index for index, pair in enumerate(zip(live, expected)) if pair[0] != pair[1])
        mismatches = sum(actual != reference for actual, reference in zip(unpack(live), unpack(expected)))
        raise RuntimeError(f"{role}: {mismatches} pixel mismatches; first packed byte ({bad % 160},{bad // 160}) "
                           f"is {live[bad]:02x}, expected {expected[bad]:02x}")
    guard = remote.read(0xACA0, 16)
    require(guard == bytes(range(0xA0 + owner * 16, 0xB0 + owner * 16)), f"{role}: guard modified")
    require(not any(live[-160:]), f"{role}: row 224 not black")
    row204 = live[204 * 160:205 * 160]
    require(row204 == remote.read(0x9F80, 128) + remote.read(0xA000, 32), f"{role}: row 204 page crossing")
    (BUILD / f"phase2-frame-{role}.4bpp").write_bytes(live)
    return dict(bytes=len(live), pixel_mismatches=0, sha256=sha256(live), black_row_224=True,
                guard=guard.hex(), row204_boundary_pair=row204[127:129].hex())


def measure_trace(log, boot, run, count):
    trace = trace_records(log)
    def relocated(name):
        return boot["LOADER_RAM"] + boot[name] - boot["loader_start"]

    handoff = next((index for index, item in enumerate(trace) if item[:2] == (relocated("boot_allram"), "b7ffdf")), None)
    require(handoff is not None, "all-RAM write absent from trace")
    banks = [(index, item[2]) for index, item in enumerate(trace) if item[1] == "b7ff40"]
    require(len(banks) == 9 and all(index < handoff for index, _ in banks), "unexpected cartridge bank writes")
    nop_ticks = [ticks for pc, code, _, ticks in trace
                 if run["calibration_start"] < pc < run["calibration_end"] and code == "12"]
    require(nop_ticks == [16] * (3 * count), f"XRoar NOP timing mismatch: {nop_ticks}")
    phases = {run[label]: stage for label, stage in (("frame_render", "restore"), ("frame_damage", "damage"),
              ("frame_capture_start", "capture"), ("frame_draw_start", "draw"), ("frame_publish", "publish"))}
    samples = []
    sample = None
    for pc, _, _, ticks in trace:
        if pc == run["frame_render"]:
            require(sample is None, "overlapping trace samples")
            sample = {stage: 0 for stage in phases.values()}
        if sample is None:
            continue
        if pc in phases:
            stage = phases[pc]
        require(pc != run["vbord_irq"], "Vbord interrupted active compositor work")
        sample[stage] += ticks
        if pc == run["frame_render_end"]:
            require(all(value % 8 == 0 for value in sample.values()), "fractional fast-cycle measurement")
            cycles = {key: value // 8 for key, value in sample.items()}
            total = sum(cycles.values())
            samples.append(dict(owner="BA"[len(samples) % 2], event_ticks=sum(sample.values()),
                                active_cpu_cycles=total, breakdown_cycles=cycles))
            sample = None
    require(len(samples) == count and sample is None, f"missing render timing samples: {len(samples)}/{count}")
    peak = {role: max(item["active_cpu_cycles"] for item in samples if item["owner"] == role) for role in "AB"}
    return dict(samples=samples, peak_cpu_cycles=peak, active_cpu_limit=ACTIVE_CPU_LIMIT,
                cpu_cycles_per_nop=2, nop_event_ticks=16, event_ticks_per_cpu_cycle=8,
                boot_ff40_writes=[value for _, value in banks], post_handoff_ff40_writes=0)


def live_fixture(binary, payloads, references, blocks, glyphs, sprites, count):
    boot, run = symbols("bootstrap"), symbols("resident")
    halt = boot["LOADER_RAM"] + boot["boot_halt"] - boot["loader_start"]
    handoff = boot["LOADER_RAM"] + boot["boot_allram"] - boot["loader_start"]
    options = ("-trap", "write=0xff40", "-trap-trace-n", "1",
               "-trap", f"pc={handoff:#x}", "-trap-range", "1-1", "-trap-trace-n", "1")
    palette, backdrop = references["gameplay-start"]
    board = [reference_frame(backdrop, blocks, glyphs, sprites, ordinal) for ordinal in range(-1, 4)]
    results = {}
    with xroar(binary, ROM, "canonical", options, phase=2) as (remote, log):
        for address in (halt, run["runtime_fault_halt"], run["phase2_loop"]):
            remote.point(address)
        regs = remote.stop_at(run["phase2_loop"])
        require(regs["dp"] == 0 and regs["sp"] == 0x1FFE, "fixed direct page or stack changed")
        require(remote.read(0, 8) == BOOT_OK, "GMC six-page boot proof mismatch")
        require(pages(remote) == expected_map(1, 0x3F), "initial framebuffer owner map wrong")
        for page, payload in payloads.items():
            address = 0xC000 if page == 0x3E else 0xE000
            if address == 0xE000:
                remote.write(0xFFA7, bytes((page,)))
            require(remote.read(address, len(payload)) == payload, f"RAM page {page:#x} differs from ROM payload")
        vector = b"\x7e" + run["vbord_irq"].to_bytes(2, "big")
        remote.write(0xFFA7, b"\x34")
        require(remote.read(0xFEF7, 3) == vector and remote.read(0xFFF8, 2) == bytes.fromhex("fef7"),
                "forced interrupt vector disappeared in scoped state page")
        remote.write(0xFFA7, b"\x3f")
        require(bytes(value & 63 for value in remote.read(0xFFB0, 16)) == palette, "live GIME palette mismatch")
        framebuffer(remote, 1, board[0])
        remote.point(0xFF40, kind=2)
        remote.point(0xFF9D, kind=2)
        for ordinal in range(count):
            owner = 1 ^ (ordinal % 2)
            remote.point(run["frame_render_end"])
            require(remote.monitor("trace 1") == "OK", "XRoar trace unavailable")
            remote.stop_at(run["frame_render_end"])
            require(pages(remote) == expected_map(owner, 0x3F), "frame did not restore core page or back mapping")
            require(read_state(remote, run)["FB_RENDER_PENDING"] == 1, "frame did not publish once")
            remote.point(run["frame_render_end"], False)
            remote.stop_at(run["fixture_committed"], "s")
            require(remote.monitor("trace 0") == "OK", "XRoar trace could not be disabled")
            irq = remote.stop_at(run["vbord_offset_write"] + 3)
            require(irq["a"] == (0xA0, 0xB4)[owner], "wrong value on actual $FF9D commit write")
            remote.stop_at(run["phase2_loop"])
            state = read_state(remote, run)
            require(state["FB_COMMIT_SEQ"] == state["FB_SIM_SEQ"] == ordinal + 1 and not state["FB_RENDER_PENDING"],
                    f"wrong commit handshake for frame {ordinal}: {state}")
            require(pages(remote) == expected_map(owner ^ 1, 0x3F) and state["FB_FRONT_ID"] == owner,
                    "IRQ did not alternate framebuffer ownership")
            verify_step = -1 if ordinal == 0 else (ordinal - 1) % 4
            results["AB"[owner ^ 1]] = dict(framebuffer(remote, owner ^ 1, board[verify_step + 1]), frame=ordinal - 1)
    timing = measure_trace(log, boot, run, count)
    timings = timing["peak_cpu_cycles"]
    require(max(timings.values()) <= ACTIVE_CPU_LIMIT, f"compositor exceeded active cycle target: {timings}")
    require(state["FRAMES"] == count and state["FB_MISSED_COMMITS"] == 0,
            f"missed Vbord commits: {state['FB_MISSED_COMMITS']}")
    return dict(buffers=results, frames_verified=count, missed_commits=state["FB_MISSED_COMMITS"],
                scoped_state_bytes=run["SCOPE_STATE_BYTES"], owner_bytes=run["OWNER_SIZE"],
                resident_bytes=len(payloads[0x3E]), actor_crosses_address="A000 on row 204", **timing)


def run_regressions():
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    env.setdefault("AUDIO_PYTHON", sys.executable)
    for command in (("bash", "scripts/build.sh", "build"), (sys.executable, "scripts/verify_coco_screens.py"),
                    (sys.executable, "scripts/smoke_tester.py")):
        subprocess.run(command, cwd=ROOT, env=env, check=True)
    return {name: "pass" for name in ("verify_assets.py", "verify_coco_screens.py", "smoke_tester.py")}


def main():
    verify_phase1.BUILD = BUILD
    verify_phase1.ROM = ROM
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frames", type=int, default=12)
    parser.add_argument("--xroar", default="xroar")
    parser.add_argument("--mame", default="mame")
    parser.add_argument("--mame-rompath", type=Path, default=Path.home() / "mame/roms")
    args = parser.parse_args()
    if not 8 <= args.frames <= 64 or args.frames % 4:
        parser.error("--frames must be a multiple of four from 8 to 64")
    RECEIPT.unlink(missing_ok=True)
    result = dict(status="fail")
    try:
        rom = ROM.read_bytes()
        manifest = json.loads((BUILD / "pengo-gmc-manifest.json").read_text())
        result["rom_sha256"] = sha256(rom)
        result["base_commit"] = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, cwd=ROOT).strip()
        result["negative_build_guards"] = negative_guards()
        payloads = rom_payloads(rom, manifest)
        result["capacity"] = dict(resident_bytes=len(payloads[0x3E]), resident_limit=8192,
                                  scoped_pages={f"{page:02X}": len(raw) for page, raw in payloads.items()
                                                if page != 0x3E}, scoped_page_limit=7680,
                                  bank_free_bytes=manifest["bank_free_bytes"],
                                  rom_readable_free_bytes=manifest["rom_readable_free_bytes"],
                                  rom_free_after_audio_reserve=manifest["rom_free_after_audio_reserve"])
        palette_checks, blocks, glyphs, sprites = read_sources(payloads, manifest)
        references = cold_references(payloads, manifest["assets"]["screens"])
        result["offline"] = dict(act_palettes=palette_checks, blocks=len(blocks), walls=len(manifest["assets"]["walls"]),
                                 text_masks=len(glyphs), sprites=len(sprites), sprite_streams=2 * len(sprites),
                                 cold_screens=len(references), pixel_mismatches=0)
        print("PASS: all compiled art and negative build guards", flush=True)
        result["xroar_version"] = subprocess.check_output([args.xroar, "--version"], text=True).splitlines()[0]
        require(result["xroar_version"].startswith("XRoar 1.10"), "requires XRoar 1.10 trace timing")
        result["xroar"] = live_fixture(args.xroar, payloads, references, blocks, glyphs, sprites, args.frames)
        print(f"PASS: XRoar A/B pixels and cycle peaks {result['xroar']['peak_cpu_cycles']}", flush=True)
        result["mame_version"] = subprocess.check_output([args.mame, "-version"], text=True).splitlines()[0]
        require(result["mame_version"].startswith("0.220 "), "MAME bank discriminator requires 0.220")
        boot, run = symbols("bootstrap"), symbols("resident")
        alias = alias_fixture(boot, rom, phase=2)
        result["mame"] = verify_mame(args.mame, args.mame_rompath.resolve(), alias, boot, run, rom, phase=2)
        print("PASS: MAME $FF40 boot and $FF44 mirror rejection", flush=True)
        result["regressions"] = run_regressions()
        result["status"] = "pass"
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        result["error"] = str(error)
        raise SystemExit(f"Phase 2 verification failed: {error}") from error
    finally:
        RECEIPT.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
