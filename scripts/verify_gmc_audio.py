#!/usr/bin/env python3
"""Verify scoped GMC audio with authored test tones in a dedicated cartridge."""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

import verify_phase1 as platform
from build_audio_assets import CUE_LIMIT, Cue, EFFECT_A, EFFECT_B, MUSIC, PAGES, PAGE_BYTES, WINDOW, pack_cues
from build_gmc import (
    BANK_BYTES, BUILD, READABLE, RESIDENT_MAX, ROOT, SIGNATURE_OFFSET, SIGNATURES,
    Cartridge, checked_payload, sha256, verify_lzss,
)
from gmc_lzss import compress


OUT = BUILD / "gmc-audio"
MUTE = [0x9F, 0xBF, 0xDF, 0xFF]


def tone(voice, period, attenuation):
    return bytes([0x10 | voice, period & 255, period >> 8, attenuation])


def synth(data, family, priority, **flags):
    return Cue(data, sha256(data), family, priority, **flags)


def fixture_cues():
    first = tone(0, 0x356, 5) + tone(1, 0x284, 6) + tone(2, 0x137, 7)
    final = tone(0, 0x271, 8) + tone(1, 0x154, 4) + tone(2, 0x263, 3)
    cues = {
        0: synth(first + b"\x02\x01" + tone(0, 0x36A, 6) + b"\x02\x01"
                 + final + b"\x02\xff\x02\xff\x02\x40\x00", MUSIC, 2, loop=True),
        1: synth(tone(1, 0x092, 2) + b"\x02\x05\x00", EFFECT_A, 4),
        2: synth(tone(2, 0x0A3, 1) + b"\x02\x06\x00", EFFECT_B, 4),
        3: synth(tone(1, 0x111, 1) + b"\x02\x01\x00", EFFECT_A, 5),
        4: synth(tone(1, 0x0B4, 3) + b"\x02\x01\x00", EFFECT_A, 4),
        5: synth(tone(2, 0x0C5, 2) + b"\x02\x03\x00", EFFECT_B, 2),
        6: synth(b"\x00", MUSIC, 15, stop=True),
        7: synth(b"\x00", EFFECT_B, 15, stop=True),
        8: synth(tone(0, 0x221, 2) + b"\x02\x01\x1e\x01\x02\x01\x00", MUSIC, 1),
        9: synth(tone(1, 0x234, 4) + b"\x02\xff\x02\x02\x00", EFFECT_A, 5),
        10: synth(tone(1, 0x165, 6) + b"\x02\x01\x00", EFFECT_A, 4),
    }
    for family in (MUSIC, EFFECT_A, EFFECT_B):
        voices = range(3) if family == MUSIC else (family,)
        pair = b"".join(b"".join(tone(voice, 0x36C + voice + step, 8 + voice + step)
                                 for voice in voices) + b"\x02\x01" for step in (0, 1))
        repeats, remainder = divmod(7320, len(pair))
        cues[45 + family] = synth(pair * repeats + b"\x02\x01" * (remainder // 2) + b"\x00", family, 1)
    return cues


def assemble(name, source, definitions=()):
    binary = OUT / f"{name}.bin"
    map_path = OUT / f"{name}.map"
    subprocess.run(["lwasm", "-9", "--format=raw", f"--output={binary}", f"--map={map_path}",
                    "-I", str(OUT), "-I", str(ROOT / "src"), *definitions, str(ROOT / "src" / source)],
                   cwd=ROOT, check=True)
    return binary.read_bytes(), {label: int(value, 16) for label, value in re.findall(
        r"^Symbol: (\w+) .* = (\w+)$", map_path.read_text(), re.M)}


def expect_rejection(cues, message):
    try:
        pack_cues(cues)
    except ValueError as error:
        platform.require(message in str(error), f"unexpected packer rejection: {error}")
    else:
        raise RuntimeError(f"packer accepted invalid fixture: {message}")


def build_fixture():
    cues = fixture_cues()
    raw_pages, descriptors = pack_cues(cues)
    for selector, entry in descriptors.items():
        start = entry["address"] - WINDOW
        raw = raw_pages[entry["page"]][start:start + entry["size"]]
        platform.require(raw == cues[selector].data and sha256(raw) == entry["sha256"],
                         f"cue {selector}: descriptor does not identify exact bytes")
    platform.require(descriptors[6]["address"] == descriptors[7]["address"]
                     and descriptors[6]["page"] == descriptors[7]["page"], "stop deduplication")
    expect_rejection({0: Cue(b"\x00", "0" * 64, MUSIC, 0)}, "SHA-256 mismatch")
    expect_rejection({0: synth(b"\x00", MUSIC, 0, loop=True)}, "invalid command")
    expect_rejection({0: synth(tone(0, 1, 0) + b"\x00", EFFECT_A, 0)}, "invalid command")
    expect_rejection({0: synth(tone(0, 1, 0) * 2 + b"\x00", MUSIC, 0)}, "invalid command")
    expect_rejection({0: synth(b"\x02\x01" + tone(0, 1, 0) + b"\x00", MUSIC, 0, loop=True)}, "invalid command")
    expect_rejection({0: synth(b"\x02\x01" * 3840 + b"\x00", MUSIC, 0)}, "do not fit")
    expect_rejection({
        **cues, 48: synth(b"\x02\x01" * 1024 + b"\x00", MUSIC, 0)}, "do not fit")

    cart = Cartridge()
    lines = [f"BANK_{bank}_SIGNATURE equ ${value.hex()}" for bank, value in SIGNATURES.items()]
    for bank, value in SIGNATURES.items():
        cart.put(f"bank-{bank}-signature", bank, SIGNATURE_OFFSET, value)
    lines += [f"BANK_SIGNATURE_ADDRESS equ ${0xC000 + SIGNATURE_OFFSET:04x}",
              "CORE_ASSET_BYTES equ 2", f"BOOT_STREAM_COUNT equ {len(PAGES)}", "boot_stream_table"]
    for page, bank, start in zip(PAGES, (2, 3, 0), (0x12, 0x12, 0x0800)):
        raw = checked_payload(f"audio page ${page:02x}", raw_pages[page], PAGE_BYTES)
        packed = compress(raw)
        verify_lzss(f"audio page ${page:02x}", raw, packed)
        cart.put(f"audio-page-{page:02x}", bank, start, packed, physical_page=page,
                 expanded_size=len(raw), expanded_sha256=sha256(raw))
        lines += [f"        fcb {bank},${page:02x}",
                  f"        fdb ${0xC000 + start:04x},${0xC000 + start + len(packed):04x}",
                  f"        fdb $A000,${0xA000 + len(raw):04x}"]
    (OUT / "pengo-boot-streams.inc").write_text("\n".join(lines) + "\n")
    resident, run = assemble("resident", "gmc_audio_fixture.s")
    platform.require((run["AUDIO_TABLE_PAGE"], run["AUDIO_TABLE"], run["AUDIO_CUE_LIMIT"])
                     == (PAGES[0], WINDOW, CUE_LIMIT), "packer and player descriptor tables differ")
    bootstrap, boot = assemble("bootstrap", "gmc_bootstrap.s", ("-D", "PHASE2=1"))
    cart.put("resident", 1, 0, checked_payload("resident", resident, RESIDENT_MAX, b"\x00\x00"))
    cart.put("core-assets", 1, RESIDENT_MAX, b"\x00\x00")
    cart.put("bootstrap", 0, 0, checked_payload("bootstrap", bootstrap, 0x0800, b"DK"))
    cart_path = OUT / "fixture.rom"
    cart_path.write_bytes(cart.image)
    occupied = [sum(seg["size"] for seg in cart.segments if seg["bank"] == bank) for bank in range(4)]
    manifest = dict(rom_bytes=len(cart.image), rom_sha256=sha256(cart.image),
                    bank_readable_free_bytes=[READABLE - size for size in occupied],
                    rom_readable_free_bytes=4 * READABLE - sum(occupied),
                    resident_bytes=len(resident), engine_bytes=run["audio_engine_end"] - run["audio_engine_start"],
                    mutable_bytes=run["AUDIO_STATE_END"] - run["AUDIO_SLOTS"], low_module_bytes=0,
                    segments=cart.segments, descriptors=descriptors)
    return cart_path, boot, run, raw_pages, manifest


def verify_xroar(binary, rom, boot, run, raw_pages):
    handoff = boot["LOADER_RAM"] + boot["boot_allram"] - boot["loader_start"]
    ports = (0xFF40, 0xFF41, 0xFF01, 0xFF03, 0xFF23)
    options = tuple(arg for port in ports for arg in ("-trap", f"write={port:#x}", "-trap-trace-n", "1"))
    options += ("-trap", f"pc={handoff:#x}", "-trap-trace-n", "1",
                "-trap", f"write={run['FIXTURE_TICKS']:#x}", "-trap-trace-n", "1")
    long_cue_start = 589
    long_cue_release = 846
    next_cue_start = 847
    tick_count = 849
    requests = {
        0: (0, 255, 255), 1: (255, 1, 2), 2: (255, 3, 5), 3: (255, 4, 255),
        577: (255, 1, 2), 579: (255, 255, 2), 580: (255, 255, 7),
        581: (63, 64, 255), 582: (45, 46, 47), 584: (8, 255, 255),
        587: (0, 255, 255), 588: (6, 255, 255),
        long_cue_start: (255, 9, 255), next_cue_start: (255, 10, 255),
    }
    with platform.xroar(binary, rom, "fixture", options, phase=5) as (remote, log):
        remote.point(run["fixture_tick"])
        remote.stop_at(run["fixture_tick"])
        platform.require(remote.read(0, 8) == bytes.fromhex("a55ab202b3030003"), "fixture boot proof")
        image = rom.read_bytes()
        platform.require(remote.read(0xC000, RESIDENT_MAX) == image[BANK_BYTES: BANK_BYTES + RESIDENT_MAX],
                         "live fixture resident differs from ROM")
        for page, expected in raw_pages.items():
            remote.write(0xFFA7, bytes([page]))
            platform.require(remote.read(WINDOW, len(expected)) == expected,
                             f"live page ${page:02x} differs from packed source")
        remote.write(0xFFA7, b"\x3f")
        remote.point(0xFF40, kind=2)
        remote.point(run["fixture_tick"], False)
        remote.point(run["fixture_break"])
        slot = run["AUDIO_SLOTS"] + run["AUDIO_SLOT_BYTES"]
        wait_offset = run["AS_WAIT"]
        slot_wait_at_boundaries = {}
        slot_page_at_boundaries = {}
        active_slot_ticks = 0
        expected_waits = {long_cue_start: 255, 843: 1, 844: 2, 845: 1,
                          long_cue_release: 0, next_cue_start: 1, 848: 0}
        for tick in range(tick_count):
            if tick in requests:
                remote.write(run["FIXTURE_CUES"], bytes(requests[tick]))
            if tick in (578, 583):
                remote.write(run["FIXTURE_STOP"], b"\x01")
            remote.stop_at(run["fixture_break"])
            if tick >= long_cue_start:
                slot_page = remote.read(slot + run["AS_PAGE"], 1)[0]
                long_cue_expected = tick < long_cue_release
                expected_active = long_cue_expected or tick == next_cue_start
                platform.require(bool(slot_page) == expected_active,
                                 f"effect A at tick {tick}: page {slot_page:#04x}, expected active={expected_active}")
                active_slot_ticks += long_cue_expected and bool(slot_page)
                if tick in expected_waits:
                    slot_page_at_boundaries[tick] = slot_page
                    wait = remote.read(slot + wait_offset, 1)[0]
                    platform.require(wait == expected_waits[tick],
                                     f"long cue wait at tick {tick}: {wait}, expected {expected_waits[tick]}")
                    slot_wait_at_boundaries[tick] = wait
            if tick in (0, 2, 576, 582, 588) or tick in expected_waits:
                platform.require(platform.pages(remote)[7] == 0x3F, f"PAR7 leaked at tick {tick}")
        platform.require(remote.read(run["FIXTURE_TICKS"], 2) == tick_count.to_bytes(2, "big"), "tick count")
        platform.require(active_slot_ticks == 257,
                         f"long cue active for {active_slot_ticks} service ticks, expected 257")

    startup = []
    tick_writes = []
    writes = []
    last_write = None
    spacing = []
    elapsed = 0
    for pc, code, accumulator, dt in platform.trace_records(log):
        elapsed += dt
        if pc == run["fixture_publish"]:
            tick_writes.append(writes)
            writes = []
        elif code == "b7ff41":
            writes.append(accumulator)
            if last_write is not None:
                spacing.append(elapsed - last_write)
            last_write = elapsed
        if not tick_writes and (code in ("b7ff40", "b7ff41", "b7ffdf", "b7ff23", "b7ff01", "b7ff03")):
            startup.append((code, accumulator))

    expected = {
        0: [0x86, 0x35, 0x95, 0xA4, 0x28, 0xB6, 0xC7, 0x13, 0xD7],
        1: [0x8A, 0x36, 0x96, 0xA2, 0x09, 0xB2, 0xC3, 0x0A, 0xD1],
        2: [0x81, 0x27, 0x98, 0xC5, 0x0C, 0xD2],
        3: [0xA4, 0x0B, 0xB3], 4: [0xA4, 0x15, 0xB4], 5: [0xC3, 0x26, 0xD3],
        577: [0x8A, 0x36, 0x96, 0xA2, 0x09, 0xB2, 0xC3, 0x0A, 0xD1],
        578: MUTE, 579: [0xC3, 0x0A, 0xD1], 580: [0xDF],
        582: [0x8C, 0x36, 0x98, 0xAD, 0x36, 0xB9, 0xCE, 0x36, 0xDA],
        583: MUTE, 584: [0x81, 0x22, 0x92], 585: [0x9F],
        588: MUTE[:3], long_cue_start: [0xA4, 0x23, 0xB4], long_cue_release: [0xBF],
        next_cue_start: [0xA5, 0x16, 0xB6], 848: [0xBF],
    }
    expected[576] = expected[587] = expected[0]
    routing = [("b7ff41", value) for value in MUTE]
    expected_start = [("b7ff23", 0x34), *routing, *[("b7ff40", value) for value in (2, 3, 1, 2, 3, 0)]]
    routing_start = next(index for index, (code, _) in enumerate(startup) if code == "b7ffdf") + 1
    platform.require(startup[routing_start - 1 - len(expected_start):routing_start - 1] == expected_start,
                     f"bootstrap PSG/bank order: {startup}")
    route = [("b7ff01", 0x34), ("b7ff23", 0x34), ("b7ff03", 0x3C),
             *routing, ("b7ff23", 0x3C), *routing]
    platform.require(startup[routing_start:routing_start + len(route)] == route, f"cold sound routing: {startup}")
    platform.require(len(tick_writes) == tick_count, f"trace expected {tick_count} ticks, found {len(tick_writes)}")
    actual_boot = tick_writes[0][:12]
    platform.require(actual_boot == MUTE * 3, f"bootstrap and resident mute writes: {actual_boot}")
    tick_writes[0] = tick_writes[0][12:]
    for tick, actual in enumerate(tick_writes):
        platform.require(actual == expected.get(tick, []), f"tick {tick}: PSG writes {actual}, expected {expected.get(tick, [])}")
    platform.require(min(spacing) >= 32, f"short PSG inter-write trace spacing: {min(spacing)}")
    return dict(verified_ticks=len(tick_writes), psg_writes={tick: tick_writes[tick] for tick in expected},
                finite_wait_chain=dict(start_tick=long_cue_start, chained_waits=[255, 2],
                                       active_after_service_ticks=active_slot_ticks, release_tick=long_cue_release,
                                       next_cue_tick=next_cue_start, next_cue_priority=4,
                                       slot_address=slot, slot_wait_offset=wait_offset,
                                       page_at_boundaries=slot_page_at_boundaries,
                                       wait_at_boundaries=slot_wait_at_boundaries),
                minimum_write_event_ticks=min(spacing), boot_bank_writes=6, post_handoff_bank_writes=0,
                cold_boot_mutes=3, default_par7=0x3F)


def verify_cycles(binary, rom, run):
    results = {}
    cases = (("one-page-admission", (0, 1, 2), 0),
             ("three-page-admission", (45, 46, 47), 0),
             ("three-page-steady", (45, 46, 47), 1))
    for name, requests, warmup in cases:
        with platform.xroar(binary, rom, name, phase=5) as (remote, log):
            remote.point(run["fixture_tick"])
            remote.stop_at(run["fixture_tick"])
            remote.write(run["FIXTURE_CUES"], bytes(requests))
            remote.point(run["fixture_break"])
            if warmup:
                remote.stop_at(run["fixture_break"])
                remote.stop_at(run["fixture_tick"])
            platform.require(remote.monitor("trace 1") == "OK", "trace enable")
            remote.stop_at(run["fixture_break"])
            platform.require(remote.monitor("trace 0") == "OK", "trace disable")
        records = platform.trace_records(log)
        platform.require(records[0][0] == run["fixture_tick"] and records[-1][0] == run["fixture_publish"],
                         f"{name}: incomplete active trace")
        count = sum(code == "b7ff41" for _, code, _, _ in records)
        event_ticks = sum(record[3] for record in records[1:]) + 5 * 8  # Last STD direct.
        platform.require(count == 9 and event_ticks % 8 == 0 and event_ticks <= 27000 * 8,
                         f"{name}: PSG write count {count}, {event_ticks} active event ticks")
        results[name] = dict(event_ticks=event_ticks, cpu_cycles=event_ticks // 8, psg_writes=count)
    return results


def verify_mame(binary, rompath, rom, boot, run):
    mirror = platform.alias_fixture(boot, rom.read_bytes(), phase=5)
    probe = OUT / "mame-probe.lua"
    probe.write_text(f"""
local machine = manager:machine()
local debug = machine:debugger()
local space = machine.devices[':maincpu'].spaces['program']
local stage = 0
local bytes = function(address, count)
    local reply = ''
    for offset = 0, count - 1 do
        reply = reply .. string.format('%02x', space:read_u8(address + offset))
    end
    return reply
end
emu.register_frame_done(function()
    if stage == 0 and space:read_u8({run['BOOT_FLAG']}) == 0xa5 and space:read_u8({run['FIXTURE_TICKS'] + 1}) >= 2 then
        print('GMC BOOT ' .. bytes(0, 8) .. ' ' .. bytes(0xc000, 16))
        debug:command('wpset ff41,1,w,1,{{printf "GMC PSG %02X",wpdata;g}}')
        space:write_u8({run['FIXTURE_CUES']}, 0)
        stage = 1
    elseif stage == 1 then
        local lines = debug.consolelog
        for index = 1, #lines do
            if lines[index]:match('^GMC PSG [%x][%x]$') then print(lines[index]) end
        end
        stage = 2
    elseif stage == 0 and space:read_u8({run['BOOT_FLAG']}) == 0 and space:read_u8({run['BOOT_ERROR']}) == 2 then
        print('GMC HALT ' .. bytes(0, 8))
        stage = 2
    end
end, 'gmc audio')
""")
    results = {}
    for name, path in (("canonical", rom), ("mirror", mirror)):
        with tempfile.TemporaryDirectory(dir=OUT, prefix="mame-config-") as config:
            process = subprocess.run([
                binary, "coco3", "-ext", "games_master", "-cart", str(path), "-ramsize", "512K",
                "-rompath", str(rompath), "-skip_gameinfo", "-video", "none", "-sound", "none",
                "-nothrottle", "-debug", "-debugger", "none", "-autoboot_delay", "0",
                "-autoboot_script", str(probe), "-cfg_directory", config, "-nvram_directory", config,
                "-seconds_to_run", "6",
            ], capture_output=True, text=True, timeout=40, cwd=OUT,
                env=dict(os.environ, SDL_AUDIODRIVER="dummy"))
        log = OUT / f"mame-{name}.log"
        output = process.stdout + process.stderr
        log.write_text(output)
        platform.require(process.returncode == 0 and "[LUA ERROR]" not in output, f"MAME {name} failed: {log}")
        if name == "canonical":
            prefix = rom.read_bytes()[BANK_BYTES:BANK_BYTES + 16].hex()
            platform.require(f"GMC BOOT a55ab202b3030003 {prefix}" in output, f"MAME live resident: {log}")
            writes = [int(value, 16) for value in re.findall(r"^GMC PSG ([\da-f]{2})$", output, re.M | re.I)]
            platform.require(writes == [0x86, 0x35, 0x95, 0xA4, 0x28, 0xB6, 0xC7, 0x13, 0xD7],
                             f"MAME $FF41 writes: {writes}, see {log}")
            results[name] = dict(bank_port="FF40", psg_port="FF41", live_resident=True, psg_writes=writes)
        else:
            platform.require(re.search(r"^GMC HALT 0000[\da-f]{8}0200$", output, re.M | re.I),
                             f"MAME $FF44 did not fail the bank 2 signature: {log}")
            results[name] = dict(bank_port="FF44", live_resident=False, boot_error=2)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--xroar", default="xroar")
    parser.add_argument("--mame", default="mame")
    parser.add_argument("--mame-rompath", type=Path, default=Path.home() / "mame/roms")
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    platform.BUILD = OUT
    receipt = OUT / "verification.json"
    result = dict(status="fail", scope="synthetic audio hardware fixture")
    try:
        result["base_commit"] = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
        rom, boot, run, raw_pages, manifest = build_fixture()
        result["capacity"] = manifest
        result["xroar_version"] = subprocess.check_output([args.xroar, "--version"], text=True).splitlines()[0]
        result["mame_version"] = subprocess.check_output([args.mame, "-version"], text=True).splitlines()[0]
        platform.require(result["xroar_version"].startswith("XRoar 1.10"), "expected XRoar 1.10")
        platform.require(result["mame_version"].startswith("0.220 "), "expected MAME 0.220")
        result["xroar"] = verify_xroar(args.xroar, rom, boot, run, raw_pages)
        result["xroar"]["active_fixture"] = verify_cycles(args.xroar, rom, run)
        result["mame"] = verify_mame(args.mame, args.mame_rompath.resolve(), rom, boot, run)
        result["status"] = "pass"
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        result["error"] = str(error)
        raise SystemExit(f"GMC audio fixture failed: {error}") from error
    finally:
        receipt.write_text(json.dumps(result, indent=2) + "\n")
    print(f"PASS: synthetic GMC audio fixture, {result['xroar']['verified_ticks']} ticks; {receipt.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
