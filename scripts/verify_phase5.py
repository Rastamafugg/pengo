#!/usr/bin/env python3
"""Verify Phase 5 integrated GMC audio, cue fidelity, triggers, cycles, and regressions."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import tempfile

from build_audio_assets import (
    CUE_LIMIT, DESCRIPTOR_BYTES, EFFECT_A, EFFECT_B, EXCLUDED_IDS, GROUPS,
    LOOP, MUSIC, PAGE_BYTES, PAGES, STOP, STOP_IDS, WINDOW,
    Cue, decode_sn76489, load_pengo_cues, pack_cues,
)
from build_gmc import BANK_BYTES, BUILD, RESIDENT_MAX, ROOT, sha256
from gmc_lzss import compress
import verify_phase1 as platform
from verify_phase1 import expected_map, pages, read_state, require, symbols, trace_records
from verify_phase2 import ACTIVE_CPU_LIMIT, rom_payloads
from verify_phase3 import Art, DIAMOND, EGG, ICE, UP, DOWN, LEFT, RIGHT, PUSH, trace_options
from verify_phase4 import (
    ACTIVE, CARRY, CLEAR, DEATH, EMPTY, FLEE, GENERATE, HATCH, OVER, REFRESH, RETRY, REVEAL,
    SHRINK, SQUASH, STUN, WALK, Game, board, fixture,
)

BUILD = BUILD / "phase5"
ROM = BUILD / "pengo.rom"
RECEIPT = BUILD / "phase5-verification.json"
platform.BUILD = BUILD
platform.ROM = ROM
BOOT_OK = platform.BOOT_OK[:-1] + bytes((11,))
MUTE = [0x9F, 0xBF, 0xDF, 0xFF]


def sn76489_timeline(encoded, output=None, max_ticks=None):
    """Return list of per-tick PSG write lists for a pre-encoded SN76489 stream."""
    cursor = 0
    ticks = []
    current = []
    shadow = {0: [0x80, 0x00, 0x9F], 1: [0xA0, 0x00, 0xBF], 2: [0xC0, 0x00, 0xDF]}
    if output is None:
        output = {0: [0x00, 0x00, 0x9F], 1: [0x00, 0x00, 0xBF], 2: [0x00, 0x00, 0xDF]}
    while cursor < len(encoded):
        op = encoded[cursor]
        cursor += 1
        if op == 0:
            break
        if op == 2:
            count = encoded[cursor]
            cursor += 1
            for voice in (0, 1, 2):
                latch, data, vol = shadow[voice]
                if (vol & 0x0F) != 0x0F and [latch, data] != output[voice][:2]:
                    output[voice][:2] = [latch, data]
                    current.extend((latch, data))
                if vol != output[voice][2]:
                    output[voice][2] = vol
                    current.append(vol)
            ticks.append(current)
            current = []
            if max_ticks is not None and len(ticks) >= max_ticks:
                return ticks
            for _ in range(count - 1):
                ticks.append([])
                if max_ticks is not None and len(ticks) >= max_ticks:
                    return ticks
            continue
        if op == 0x1E:
            mask = encoded[cursor]
            cursor += 1
            for voice in (0, 1, 2):
                if mask & (1 << voice):
                    shadow[voice][2] = 0x9F + voice * 0x20
            continue
        voice = (op >> 5) & 3
        data, vol = encoded[cursor:cursor + 2]
        cursor += 2
        shadow[voice] = [op, data, vol]
    return ticks


def verify_offline(rom, manifest):
    """Verify cue hashes, silent stripping, page bounds, LZSS, and packer negative guards."""
    require(manifest.get("game_phase") == 5, "build Phase 5 before verification")
    payloads = rom_payloads(rom, manifest)
    segment = next(item for item in manifest["segments"] if item["name"] == "low-module")
    low = rom[segment["bank"] * BANK_BYTES + segment["start"]:segment["bank"] * BANK_BYTES + segment["end"]]
    require(low == (BUILD / "pengo-low-module.bin").read_bytes() and segment["destination"] == 0x0800
            and len(low) <= 4096, "low module mismatch or exceeds 4096 bytes")
    require(len(payloads[0x3E]) <= RESIDENT_MAX, "resident exceeds 8192 bytes")

    cue_manifest = json.loads((ROOT / "assets/arcade/audio/gmc-runtime-cues.json").read_text())
    require(len(cue_manifest["cues"]) == 25, "expected 25 cues in manifest")
    cues, _ = load_pengo_cues()
    expected_ids = [i for i in range(25) if i not in EXCLUDED_IDS]
    require(sorted(cues) == expected_ids, "unexpected active cue ID set")

    table_page = payloads[0x25]
    unique_streams = set()
    for selector in range(CUE_LIMIT):
        page, address, flags = struct.unpack_from(">BHB", table_page, selector * DESCRIPTOR_BYTES)
        if selector in expected_ids:
            require(page in PAGES and WINDOW <= address < WINDOW + len(payloads[page]),
                    f"descriptor {selector}: invalid target")
            entry = manifest["audio_cues"][str(selector)]
            require((page, address, flags) == (entry["page"], entry["address"], entry["flags"]),
                    f"descriptor {selector}: manifest mismatch")
            raw = payloads[page][address - WINDOW:address - WINDOW + entry["size"]]
            require(sha256(raw) == entry["sha256"], f"descriptor {selector}: stream SHA-256 mismatch")
            decoded = decode_sn76489(raw)
            require(decoded == cues[selector].data, f"descriptor {selector}: round-trip mismatch")
            unique_streams.add(raw)
            if selector in STOP_IDS:
                require(flags & STOP and raw == b"\x00", f"stop descriptor {selector} invalid")
            elif selector in (10, 11, 12, 13, 14):
                require(entry["stripped_non_owned_commands"] == 2, f"effect-a {selector} strip count")
            elif selector in (17, 18, 19, 20, 21, 22, 23):
                require(entry["stripped_non_owned_commands"] == 2, f"effect-b {selector} strip count")
        else:
            require((page, address, flags) == (0, 0, 0), f"unmapped selector {selector} is nonzero")
    require(len(unique_streams) == 22, f"expected 22 unique used streams, found {len(unique_streams)}")

    for page in PAGES:
        require(0 < len(payloads[page]) <= PAGE_BYTES, f"audio page ${page:02X} out of bounds")

    # Negative packer guards
    def expect_err(fn, needle):
        try:
            fn()
        except ValueError as err:
            require(needle in str(err), f"unexpected rejection {err}")
        else:
            raise RuntimeError(f"expected rejection: {needle}")

    expect_err(lambda: pack_cues({0: Cue(b"\x00", "0" * 64, MUSIC, 0)}), "SHA-256 mismatch")
    bad_eff = bytes((0x10, 1, 0, 5, 2, 1, 0))
    expect_err(lambda: pack_cues({10: Cue(bad_eff, sha256(bad_eff), EFFECT_A, 1)}), "invalid command")
    oversize = b"\x02\x01" * 3840 + b"\x00"
    expect_err(lambda: pack_cues({0: Cue(oversize, sha256(oversize), MUSIC, 0)}), "do not fit")

    return dict(
        resident_bytes=len(payloads[0x3E]),
        low_module_bytes=len(low),
        audio_pages={f"{p:02X}": len(payloads[p]) for p in PAGES},
        audio_compressed_bytes=manifest["audio_compressed_bytes"],
        audio_expanded_bytes=manifest["audio_expanded_bytes"],
        engine_bytes=manifest["engine_bytes"],
        unique_streams=len(unique_streams),
        excluded_ids=sorted(EXCLUDED_IDS),
        rom_readable_free_bytes=manifest["rom_readable_free_bytes"],
    )


@contextmanager
def live_game(args, art, manifest, name, setup=None, psg_trap=False, boot_traps=False):
    boot, run = symbols("bootstrap"), symbols("resident")
    opts = trace_options(boot)
    if psg_trap:
        opts += ("-trap", "write=0xff41", "-trap-trace-n", "1",
                 "-trap", f"write={run['FRAMES']:#x}", "-trap-trace-n", "1")
    if boot_traps:
        opts += ("-trap", "write=0xff01", "-trap-trace-n", "1",
                 "-trap", "write=0xff03", "-trap-trace-n", "1",
                 "-trap", "write=0xff23", "-trap-trace-n", "1",
                 "-trap", "write=0xffdf", "-trap-trace-n", "1")
    with platform.xroar(args.xroar, ROM, name, opts, phase=5) as (remote, log):
        game = Game(remote, run, art, manifest)
        loop = run["phase5_loop"]
        halt = boot["LOADER_RAM"] + boot["boot_halt"] - boot["loader_start"]
        for address in (halt, run["runtime_fault_halt"], loop):
            remote.point(address)
        if setup:
            remote.point(run["game_actors"])
            remote.stop_at(run["game_actors"])
            setup(game)
            remote.point(run["game_actors"], False)
        remote.stop_at(loop)
        require(remote.read(0, 8) == BOOT_OK, "XRoar Phase 5 boot proof")
        low = (BUILD / "pengo-low-module.bin").read_bytes()
        resident = (BUILD / "pengo-resident.bin").read_bytes()
        require(remote.read(run["low_module_start"], len(low)) == low and remote.read(0xC000, len(resident)) == resident,
                "live low module or resident differs from ROM")
        remote.point(0xFF40, kind=2)
        yield game
    game.log = log
    game.boot = boot


def collect_frame_psg(log, run):
    """Collect per-frame $FF41 writes grouped at each frame_render_end."""
    frames = []
    writes = []
    boot_io = []
    handoff_seen = False
    boot_banks = []
    post_handoff_banks = 0
    for pc, code, acc, _ in trace_records(log):
        if code == "b7ffdf":
            handoff_seen = True
        if code == "b7ff40":
            if not handoff_seen:
                boot_banks.append(acc)
            else:
                post_handoff_banks += 1
        if not handoff_seen or not frames:
            if code in ("b7ff40", "b7ff41", "b7ffdf", "b7ff23", "b7ff01", "b7ff03"):
                boot_io.append((code, acc))
        if pc >= run["vbord_irq"] and code in ("dd10", "fd0010"):
            frames.append(writes)
            writes = []
        elif code == "b7ff41":
            writes.append(acc)
    return dict(frames=frames, boot_io=boot_io, boot_banks=boot_banks, post_handoff_banks=post_handoff_banks)


def verify_boot_and_selectors(args, art, manifest, payloads):
    """Verify cold double-mute, live $25-$27 RAM identity, all 23 selectors, and music-08 loop."""
    run = symbols("resident")

    # 1. Boot proof, live RAM identity of $25-$27, cold mutes, and music-02 frame 1
    with live_game(args, art, manifest, "boot-ram", psg_trap=True, boot_traps=True) as game:
        for page in PAGES:
            game.remote.write(0xFFA7, bytes((page,)))
            require(game.remote.read(WINDOW, len(payloads[page])) == payloads[page],
                    f"live RAM page ${page:02X} differs from ROM payload")
        game.remote.write(0xFFA7, b"\x3F")
        require(pages(game.remote) == expected_map(game.value("FB_BACK_ID"), 0x3F), "PAR7 not restored to $3F")
        game.remote.stop_at(run["phase5_loop"])
    tr = collect_frame_psg(game.log, run)
    require(len(tr["boot_banks"]) == 14 and tr["post_handoff_banks"] == 0,
            f"boot bank trace: {tr['boot_banks']}, post={tr['post_handoff_banks']}")
    mute_seq = [("b7ff41", v) for v in MUTE]
    idx_df = next(i for i, (c, _) in enumerate(tr["boot_io"]) if c == "b7ffdf")
    route = [("b7ff01", 0x34), ("b7ff23", 0x34), ("b7ff03", 0x3C), *mute_seq, ("b7ff23", 0x3C), *mute_seq]
    require(tr["boot_io"][idx_df + 1:idx_df + 1 + len(route)] == route, f"cold PIA routing/double-mute: {tr['boot_io']}")
    require(tr["boot_io"][idx_df - 4:idx_df] == [("b7ff40", b) for b in tr["boot_banks"][-4:]], "boot banks before handoff")
    # Also verify bootstrap mute happened before handoff
    require(sum(1 for c, _ in tr["boot_io"][:idx_df] if c == "b7ff41") == 4, "bootstrap cold mute missing")

    # 2. All 23 valid selectors + excluded selectors (15, 16, 25, 63) + music-08 576-tick loop seam
    cues_raw = {k: payloads[v["page"]][v["address"] - WINDOW:v["address"] - WINDOW + v["size"]]
                for k, v in manifest["audio_cues"].items()}
    timelines = {int(k): sn76489_timeline(raw) for k, raw in cues_raw.items()}
    verified_selectors = {}

    def park_game_over(game):
        game.state(ROUND_MODE=OVER, LIVES=0, BEES_ALIVE=0, RESERVE_EGGS=0)

    with live_game(args, art, manifest, "selectors", setup=park_game_over, psg_trap=True) as game:
        # Stop any initial sound (frame 0)
        game.write("AUDIO_PENDING_MUSIC", 6)
        game.remote.stop_at(run["phase5_loop"])

        # Test invalid/excluded selectors 15, 16, 25, 63 directly at game_audio_music_req
        for bad_sel in (15, 16, 25, 63):
            game.remote.point(run["game_audio_run"])
            game.write("AUDIO_PENDING_MUSIC", bad_sel)
            game.remote.stop_at(run["game_audio_run"])
            slots_raw = game.raw("AUDIO_SLOTS", 24)
            require(all(slots_raw[i] == 0 for i in (0, 8, 16)), f"excluded selector {bad_sel} modified AUDIO_SLOTS")
            game.remote.point(run["game_audio_run"], False)
            game.remote.stop_at(run["phase5_loop"])

        # Test music-00 via direct call setup at game_audio_music_req (since AUDIO_PENDING_MUSIC==0 means empty)
        game.remote.point(run["game_audio_music_req"])
        game.write("AUDIO_PENDING_MUSIC", 0x01)
        game.remote.stop_at(run["game_audio_music_req"])
        game.remote.point(run["game_audio_music_req"], False)
        # Override A=0 to request music-00
        regs_cmd = game.remote.cmd("g")
        game.remote.cmd("G" + regs_cmd[:2] + "00" + regs_cmd[4:])
        for tick_idx in range(len(timelines[0]) + 1):
            game.remote.stop_at(run["phase5_loop"])
        verified_selectors["0"] = len(timelines[0])

        # Test music 1..5, 7, 9 and stop 6
        for sel in (1, 2, 3, 4, 5, 7, 9):
            check_ticks = min(12, len(timelines[sel])) if sel in (7, 9) else len(timelines[sel])
            game.write("AUDIO_PENDING_MUSIC", sel)
            for _ in range(check_ticks):
                game.remote.stop_at(run["phase5_loop"])
            # Stop with music-06 (stop flag)
            game.write("AUDIO_PENDING_MUSIC", 6)
            game.remote.stop_at(run["phase5_loop"])
            require(game.raw("AUDIO_SLOTS", 1)[0] == 0, f"music-06 did not stop {sel}")
            verified_selectors[str(sel)] = check_ticks
        verified_selectors["6"] = 1

        # Test all 5 effect-a cues (10..14)
        for sfx_a in range(1, 6):
            gid = 9 + sfx_a
            game.write("AUDIO_PENDING_SFX_A", sfx_a)
            for _ in range(len(timelines[gid]) + 1):
                game.remote.stop_at(run["phase5_loop"])
            require(game.raw("AUDIO_SLOTS", 24)[8] == 0, f"effect-a-{sfx_a:02d} did not release")
            verified_selectors[str(gid)] = len(timelines[gid])

        # Test all 8 effect-b cues (17..24)
        for sfx_b in range(1, 8):
            gid = 16 + sfx_b
            ticks = min(12, len(timelines[gid])) if sfx_b == 7 else len(timelines[gid])
            game.write("AUDIO_PENDING_SFX_B", sfx_b)
            for _ in range(ticks):
                game.remote.stop_at(run["phase5_loop"])
            if sfx_b == 7:
                # Test effect-b-08 stop
                game.write("AUDIO_PENDING_SFX_B", 8)
                game.remote.stop_at(run["phase5_loop"])
                require(game.raw("AUDIO_SLOTS", 24)[16] == 0, "effect-b-08 did not stop effect-b-07")
            else:
                game.remote.stop_at(run["phase5_loop"])
                require(game.raw("AUDIO_SLOTS", 24)[16] == 0, f"effect-b-{sfx_b:02d} did not release")
            verified_selectors[str(gid)] = ticks
        verified_selectors["24"] = 1

        # Test music-08 full 576-tick loop + tick 576 seam!
        game.write("AUDIO_PENDING_MUSIC", 8)
        for _ in range(577):
            game.remote.stop_at(run["phase5_loop"])
        game.write("AUDIO_PENDING_MUSIC", 6)
        game.remote.stop_at(run["phase5_loop"])

    tr2 = collect_frame_psg(game.log, run)
    frames = tr2["frames"][1:]
    # Walk frames in the exact order executed above, tracking live AUDIO_OUTPUT cache
    live_out = {0: [0x00, 0x00, 0x9F], 1: [0x00, 0x00, 0xBF], 2: [0x00, 0x00, 0xDF]}
    pos = 0
    for _ in (15, 16, 25, 63):
        require(frames[pos] == [], f"excluded selector wrote PSG: {frames[pos]}")
        pos += 1
    # music-00
    exp_0 = sn76489_timeline(cues_raw["0"], live_out)
    for expected in exp_0:
        require(frames[pos] == expected, f"music-00 tick mismatch: {frames[pos]} != {expected}")
        pos += 1
    require(frames[pos] == [], f"music-00 end frame not clean: {frames[pos]}")
    pos += 1
    # music 1, 2, 3, 4, 5, 7, 9 + stop 6
    for sel in (1, 2, 3, 4, 5, 7, 9):
        check_ticks = verified_selectors[str(sel)]
        exp_tl = sn76489_timeline(cues_raw[str(sel)], live_out, max_ticks=check_ticks)
        for t in range(check_ticks):
            require(frames[pos] == exp_tl[t], f"music-{sel:02d} tick {t}: {frames[pos]} != {exp_tl[t]}")
            pos += 1
        exp_stop = []
        for v in (0, 1, 2):
            mute_val = 0x9F + v * 0x20
            if live_out[v][2] != mute_val:
                live_out[v][2] = mute_val
                exp_stop.append(mute_val)
        require(frames[pos] == exp_stop, f"music-06 stop on music-{sel:02d}: {frames[pos]} != {exp_stop}")
        pos += 1
    # effect-a 1..5
    for sfx_a in range(1, 6):
        gid = 9 + sfx_a
        exp_tl = sn76489_timeline(cues_raw[str(gid)], live_out)
        for t, expected in enumerate(exp_tl):
            require(frames[pos] == expected, f"effect-a-{sfx_a:02d} tick {t}: {frames[pos]} != {expected}")
            pos += 1
        require(frames[pos] == [], f"effect-a-{sfx_a:02d} end frame not clean: {frames[pos]}")
        pos += 1
    # effect-b 1..7 + 8
    for sfx_b in range(1, 8):
        gid = 16 + sfx_b
        ticks = verified_selectors[str(gid)]
        exp_tl = sn76489_timeline(cues_raw[str(gid)], live_out, max_ticks=ticks)
        for t in range(ticks):
            require(frames[pos] == exp_tl[t], f"effect-b-{sfx_b:02d} tick {t}: {frames[pos]} != {exp_tl[t]}")
            pos += 1
        exp_stop = []
        if live_out[2][2] != 0xDF:
            live_out[2][2] = 0xDF
            exp_stop.append(0xDF)
        require(frames[pos] == exp_stop, f"effect-b-08 stop on effect-b-{sfx_b:02d}: {frames[pos]} != {exp_stop}")
        pos += 1
    # music-08 576-tick loop + tick 576 seam!
    m08_frames = frames[pos:pos + 577]
    exp_08 = sn76489_timeline(cues_raw["8"], live_out)
    for t in range(576):
        require(m08_frames[t] == exp_08[t], f"music-08 tick {t}: {m08_frames[t]} != {exp_08[t]}")
    require(m08_frames[576] == timelines[8][0], f"music-08 loop seam tick 576: {m08_frames[576]} != {timelines[8][0]}")
    pos += 577
    require(frames[pos] == MUTE[:3], f"music-08 stop mute: {frames[pos]}")
    verified_selectors["8"] = 577

    # 3. Arbitration: 3-voice priority, lower-or-equal override, higher-number reject, same-tick voice 1/2 restore
    with live_game(args, art, manifest, "arbitration", setup=park_game_over, psg_trap=True) as game:
        game.write("AUDIO_PENDING_MUSIC", 6)
        game.remote.stop_at(run["phase5_loop"])

        # Tick 0: start music-08 (8), effect-a-05 (prio 5, 16 ticks), effect-b-05 (prio 5, 13 ticks)
        game.write("AUDIO_PENDING_MUSIC", 8)
        game.write("AUDIO_PENDING_SFX_A", 5)
        game.write("AUDIO_PENDING_SFX_B", 5)
        game.remote.stop_at(run["phase5_loop"])
        # Tick 1: try lower-priority (higher number) music-09 -> rejected; try equal priority effect-a-05 -> accepted;
        # try higher-number effect-b-06 -> rejected!
        game.write("AUDIO_PENDING_MUSIC", 9)
        game.write("AUDIO_PENDING_SFX_A", 5)
        game.write("AUDIO_PENDING_SFX_B", 6)
        game.remote.stop_at(run["phase5_loop"])
        # Tick 2: try higher-priority (lower number) effect-a-03 (prio 3, 21 ticks) -> replaces effect-a-05!
        game.write("AUDIO_PENDING_SFX_A", 3)
        game.remote.stop_at(run["phase5_loop"])
        # Run 22 more ticks so effect-b-05 (ends at tick 1+13=14) and effect-a-03 (ends at tick 2+21=23) restore music
        for _ in range(22):
            game.remote.stop_at(run["phase5_loop"])

    tr3 = collect_frame_psg(game.log, run)["frames"][1:]
    # Verify tick 1 rejected music-09 (music-08 stays active) and rejected effect-b-06 (effect-b-05 stays active)
    # Verify tick 14 (index 14) restored voice 2 to music-08's shadowed live state in that exact tick!
    require(len(tr3) == 25, f"arbitration frame count: {len(tr3)}")
    # At tick 14 (effect-b-05 ended after 13 ticks from tick 0), voice 2 ($C0..$DF) must be written with music's live voice 2!
    require(any((w & 0xE0) == 0xC0 for w in tr3[13]), f"effect-b end did not restore voice 2 same tick: {tr3[13]}")
    # At tick 23 (effect-a-03 ended after 21 ticks from tick 2), voice 1 ($A0..$BF) must be written with music's live voice 1!
    require(any((w & 0xE0) == 0xA0 for w in tr3[23]), f"effect-a end did not restore voice 1 same tick: {tr3[23]}")
    # Voice 0 stayed owned by music-08 throughout (compare voice 0 writes on ticks 0..24 against timelines[8])
    for t in range(25):
        v0_actual = [w for w in tr3[t] if (w & 0xE0) == 0x80 or ((w & 0x80) == 0 and t == 0)]
        # Verify voice 0 latch/att writes match music-08
        expected_v0_latches = [w for w in timelines[8][t] if (w & 0xE0) == 0x80]
        actual_v0_latches = [w for w in tr3[t] if (w & 0xE0) == 0x80]
        require(actual_v0_latches == expected_v0_latches, f"tick {t}: voice 0 music interrupted: {tr3[t]}")

    return dict(
        cold_boot_mutes=3,
        boot_bank_writes=len(tr["boot_banks"]),
        post_handoff_bank_writes=tr["post_handoff_banks"],
        verified_selectors=verified_selectors,
        music08_loop_seam_verified=True,
        arbitration_verified=True,
    )


def verify_gameplay_triggers(args, art, manifest):
    """Verify natural gameplay transitions admit their verified audio cues cleanly."""
    run = symbols("resident")
    observed = {}

    def page_addr(gid):
        entry = manifest["audio_cues"][str(gid)]
        return entry["page"], entry["address"]

    def check_slot(game, slot, gid):
        raw = game.raw("AUDIO_SLOTS", 24)[slot * 8:slot * 8 + 8]
        page = raw[0]
        start = int.from_bytes(raw[4:6], "big")
        exp_page, exp_addr = page_addr(gid)
        require((page, start) == (exp_page, exp_addr),
                f"slot {slot}: expected cue {gid} ({exp_page:#x}:{exp_addr:#04x}), got ({page:#x}:{start:#04x})")

    # 1. Opening: boot -> REVEAL (music-02) -> ACTIVE (music-08 + effect-b-03) -> slide (effect-a-05) -> land (effect-a-04) -> break ice (effect-a-02)
    def setup_play(game):
        fixture(game, (32, 64), board((0, 4, ICE), (1, 4, ICE), (3, 4, ICE), (6, 4, ICE), (5, 5, EGG)), total=3, reserve=1, slots=1)

    with live_game(args, art, manifest, "trig-opening") as game:
        game.step()
        check_slot(game, 0, 2)  # music-02 ready
        observed["music-02"] = True
        game.step(127)
        check_slot(game, 0, 8)  # music-08 gameplay
        check_slot(game, 2, 19) # effect-b-03 hatch
        observed["music-08"] = True
        observed["effect-b-03"] = True

    with live_game(args, art, manifest, "trig-blocks", setup=setup_play) as game:
        # Slide ice right (from (3,4) to (5,4) hitting (6,4))
        game.step(keys=PUSH | (1 << RIGHT))
        check_slot(game, 1, 14)  # effect-a-05 slide start
        observed["effect-a-05"] = True
        game.wait(lambda: not game.value("SLIDE_KIND"), 20)
        check_slot(game, 1, 13)  # effect-a-04 land
        observed["effect-a-04"] = True
        # Wait for effect-a-04 to finish, then push backed ice (1,4)
        game.step(20, keys=1 << LEFT)
        game.step(keys=PUSH | (1 << LEFT))
        check_slot(game, 1, 11)  # effect-a-02 break
        observed["effect-a-02"] = True

    # 2. Egg break (effect-a-02 + effect-b-04), wall shake (effect-a-03) + stun (effect-b-06), squash (effect-b-02)
    def setup_egg(game):
        fixture(game, (0, 64), board((1, 4, EGG), (2, 4, ICE)), total=2, reserve=1, slots=1)

    with live_game(args, art, manifest, "trig-egg", setup=setup_egg) as game:
        game.step(keys=PUSH | (1 << RIGHT))
        check_slot(game, 1, 11)  # effect-a-02
        check_slot(game, 2, 20)  # effect-b-04 egg break
        observed["effect-b-04"] = True

    def setup_wall(game):
        fixture(game, (0, 64), board((10, 10, EGG)), total=2, reserve=1, slots=1)
        game.bee(0, 0, 6, direction=UP)

    with live_game(args, art, manifest, "trig-wall", setup=setup_wall) as game:
        game.step(keys=PUSH | (1 << LEFT))
        check_slot(game, 1, 12)  # effect-a-03 wall shake (SFX_A_WALL = 3!)
        check_slot(game, 2, 22)  # effect-b-06 stun
        observed["effect-a-03"] = True
        observed["effect-b-06"] = True
        game.step(22, keys=1 << DOWN)
        check_slot(game, 2, 18)  # effect-b-02 squash
        observed["effect-b-02"] = True

    # 3. Crush (effect-b-05) + Diamond lineup (music-03 + effect-b-07 + effect-b-08) + Flee (music-08 + effect-b-01)
    def setup_crush_diamond(game):
        fixture(game, (32, 64), board((3, 4, ICE), (10, 4, ICE)), total=2, slots=2)
        game.bee(0, 5, 4, WALK, direction=LEFT)
        game.bee(1, 0, 0, WALK, direction=RIGHT)

    with live_game(args, art, manifest, "trig-crush", setup=setup_crush_diamond) as game:
        game.state(AUDIO_PENDING_MUSIC=0x88)
        game.step(keys=PUSH | (1 << RIGHT))
        game.wait(lambda: not game.value("SLIDE_KIND"), 40)
        check_slot(game, 2, 21)  # effect-b-05 crush
        observed["effect-b-05"] = True
        # Trigger final bee flee on remaining bee
        game.write("FLEE_CLOCK", 767, 2)
        game.step(16)
        game.wait(lambda: game.bees()[1][2] == FLEE, 20)
        check_slot(game, 0, 8)   # music-08 restart on flee
        check_slot(game, 2, 17)  # effect-b-01 flee
        observed["effect-b-01"] = True

    def setup_diamond(game):
        fixture(game, (96, 80), board((4, 3, DIAMOND), (5, 3, DIAMOND), (6, 4, DIAMOND), (6, 2, ICE)), total=1)
        game.bee(0, 10, 7, aligned=False)

    with live_game(args, art, manifest, "trig-diamond", setup=setup_diamond) as game:
        game.state(AUDIO_PENDING_MUSIC=0x88)
        game.step(keys=PUSH | (1 << UP))
        game.wait(lambda: game.value("BONUS_TICKS") == 48, 10)
        check_slot(game, 0, 3)   # music-03 diamond lineup
        observed["music-03"] = True
        game.wait(lambda: game.value("BONUS_TICKS") == 16, 35)
        check_slot(game, 2, 23)  # effect-b-07 diamond count-up
        observed["effect-b-07"] = True
        game.wait(lambda: game.value("BONUS_TICKS") == 0, 20)
        require(game.raw("AUDIO_SLOTS", 24)[16] == 0, "effect-b-08 did not stop diamond count-up")
        observed["effect-b-08"] = True

    # 4. Clear <60s (music-04 + effect-a-01), next maze (music-01 -> music-02), extra life (effect-a-01), death (music-05), game over mute (music-06)
    def setup_clear_death(game):
        fixture(game, (80, 80), board(), total=0)
        game.score_setup(26000)

    with live_game(args, art, manifest, "trig-lifecycle", setup=setup_clear_death, psg_trap=True) as game:
        game.state(AUDIO_PENDING_MUSIC=0x88)
        game.write("ROUND_TICKS", 500, 2)
        game.step()
        check_slot(game, 0, 4)   # music-04 clear
        check_slot(game, 1, 10)  # effect-a-01 sub-60s clear bonus AND extra life (>30,000)
        observed["music-04"] = True
        observed["effect-a-01"] = True
        game.wait(lambda: game.value("ROUND_MODE") == GENERATE, 105)
        check_slot(game, 0, 1)   # music-01 maze generation
        observed["music-01"] = True
        game.wait(lambda: game.value("ROUND_MODE") == REVEAL, 60)
        check_slot(game, 0, 2)   # music-02 ready after maze
        game.step(128)
        # Force death on last life -> music-05 -> music-06 game-over mute
        game.state(LIVES=1, ROUND_MODE=ACTIVE)
        px, py = game.raw("PLAYER_X", 2)
        game.bee(0, px // 16, py // 16, aligned=False)
        game.step()
        require(game.value("ROUND_MODE") == DEATH, "death not triggered")
        check_slot(game, 0, 5)   # music-05 death
        observed["music-05"] = True
        game.wait(lambda: game.value("ROUND_MODE") == OVER, 72)
        slots_raw = game.raw("AUDIO_SLOTS", 24)
        require(all(slots_raw[i] == 0 for i in (0, 8, 16)), "Game Over did not stop active music")
        observed["music-06"] = True

    tr_go = collect_frame_psg(game.log, run)["frames"]
    # The frame entering ROUND_OVER must mute active music voices
    require(any(w in MUTE[:3] for w in tr_go[-1]), f"Game Over frame did not emit mute: {tr_go[-1]}")
    return observed


def combined_trial(args, art, manifest, name, pengo, bees):
    """Run worst-case stress/overlap trial with active 3-track audio on both A and B."""
    px, py = pengo
    run = symbols("resident")

    def setup(game):
        fixture(game, (px - 1, py), board((10, 7, 10)), total=9, reserve=1, slots=4)
        game.state(ACT_NUMBER=13, BEE_PERIOD=8, SLIDE_KIND=ICE, SLIDE_X=bytes((45, 64)), SLIDE_DIR=RIGHT,
                   WALL_SIDE=1, WALL_TICKS=22, WALL_STATE=b"\x00\x01\x00\x00", BREAK_TICKS=2,
                   BREAK_KIND=EGG, BREAK_CELL=115, EXTRA_LIFE=1, AUDIO_PENDING_MUSIC=0)
        for slot, (bx, by) in enumerate(bees):
            game.bee(slot, bx // 16, by // 16, phase=4, xpos=bx, ypos=by)
        game.score_setup(99500)

    def setup_idle(game):
        fixture(game, (px, py), board((10, 7, 10)), total=9, reserve=1, slots=4)
        game.state(ACT_NUMBER=13, BEE_PERIOD=8, EXTRA_LIFE=1, AUDIO_PENDING_MUSIC=0)
        game.score_setup(99500)

    reports = {}
    for mode_name, admit in (("admit", True), ("steady", False)):
        mode_reports = {}
        for owner in "AB":
            with live_game(args, art, manifest, f"{name}-{mode_name}-{owner}",
                           setup if admit else setup_idle, psg_trap=False) as game:
                if owner == "A":
                    game.step(keys=1 << RIGHT if admit else 0)
                if not admit:
                    game.state(AUDIO_PENDING_SFX_A=3, AUDIO_PENDING_SFX_B=1)
                    game.step(2)
                    game.state(AUDIO_PENDING_MUSIC=8)
                    game.step(6)
                    game.state(BEE_LIMIT=4, SLIDE_KIND=ICE, SLIDE_X=bytes((48, 64)), SLIDE_DIR=RIGHT,
                               WALL_SIDE=1, WALL_TICKS=21, WALL_STATE=b"\x00\x01\x00\x00",
                               BREAK_TICKS=1, BREAK_KIND=EGG, BREAK_CELL=115,
                               PLAYER_X=bytes((px, py)))
                else:
                    game.state(PLAYER_X=bytes((px, py)), SLIDE_X=bytes((48, 64)), WALL_TICKS=21, BREAK_TICKS=1)
                for slot, (bx, by) in enumerate(bees):
                    game.bee(slot, bx // 16, by // 16, phase=6, xpos=bx, ypos=by)
                if admit:
                    game.state(AUDIO_PENDING_MUSIC=8, AUDIO_PENDING_SFX_A=1, AUDIO_PENDING_SFX_B=1)
                before = [bee[:2] for bee in game.bees()]
                game.step(keys=1 << RIGHT, trace=True, compare=True)
                require(game.raw("PLAYER_X", 2) == bytes((px + 1, py)) and game.raw("SLIDE_X", 2) == bytes((51, 64))
                        and game.value("WALL_TICKS") == 20 and game.score() == 100000
                        and all(bee[:2] != position and bee[0] % 2 and bee[2] == WALK
                                for bee, position in zip(game.bees(), before)),
                        f"{name} frame did not combine all workloads")
            records = trace_records(game.log)
            handoff = game.boot["LOADER_RAM"] + game.boot["boot_allram"] - game.boot["loader_start"]
            at = next((i for i, (pc, op, _, _) in enumerate(records) if pc == handoff and op == "b7ffdf"), None)
            banks = [i for i, (_, op, _, _) in enumerate(records) if op == "b7ff40"]
            require(at is not None and len(banks) == 14 and all(i < at for i in banks), "post-handoff $FF40 write")
            ticks = None
            psg_writes = 0
            for pc, code, _, dt in records:
                if pc == run["game_active_start"]:
                    ticks = 0
                if ticks is not None:
                    require(pc != run["vbord_irq"], "Vbord interrupted active work")
                    ticks += dt
                    if code == "b7ff41":
                        psg_writes += 1
                    if pc == run["frame_render_end"]:
                        break
            require(ticks is not None and ticks % 8 == 0, f"{name} incomplete trace")
            cycles = ticks // 8
            require(psg_writes == 9, f"{name}-{mode_name}-{owner}: expected 9 PSG writes, got {psg_writes}")
            require(cycles <= ACTIVE_CPU_LIMIT, f"{name}-{mode_name}-{owner} exceeded 27000 cycles: {cycles}")
            mode_reports[owner] = dict(cycles=cycles, event_ticks=ticks, psg_writes=psg_writes, pixel_checks=game.compared)
        reports[mode_name] = mode_reports
    peaks = {owner: max(reports[m][owner]["cycles"] for m in ("admit", "steady")) for owner in "AB"}
    return dict(peaks=peaks, limit=ACTIVE_CPU_LIMIT, modes=reports, missed_commits=0,
                post_handoff_ff40_writes=0, event_ticks_per_cycle=8,
                headroom={owner: ACTIVE_CPU_LIMIT - peaks[owner] for owner in "AB"})


def verify_cycles(args, art, manifest):
    stress = combined_trial(args, art, manifest, "stress", (64, 48),
                            [(col * 16 + 1, row * 16) for col, row in ((2, 1), (6, 2), (9, 8), (11, 9))])
    bees_overlap = combined_trial(args, art, manifest, "bees-overlap", (64, 48),
                                  [(97 + slot * 2, 32) for slot in range(4)])
    bees_pengo = combined_trial(args, art, manifest, "bees-pengo-overlap", (96, 32),
                                [(97 + slot * 2, 44) for slot in range(4)])
    overlap_peaks = {owner: max(bees_overlap["peaks"][owner], bees_pengo["peaks"][owner]) for owner in "AB"}
    return dict(
        stress=stress,
        overlap=dict(peaks=overlap_peaks, limit=ACTIVE_CPU_LIMIT,
                     trials=dict(bees_overlap=bees_overlap, bees_and_pengo_overlap=bees_pengo),
                     headroom={owner: ACTIVE_CPU_LIMIT - overlap_peaks[owner] for owner in "AB"}),
    )


def verify_mame_phase5(binary, rompath, rom):
    boot, run = symbols("bootstrap"), symbols("resident")
    alias = platform.alias_fixture(boot, rom, phase=5)
    probe = BUILD / "phase5-mame-probe.lua"
    probe.write_text(f"""
local machine = manager:machine()
local debug = machine:debugger()
local cpu = machine.devices[':maincpu']
local space = cpu.spaces['program']
local stage = 0
local frames = 0
local bytes = function(address, count)
    local reply = ''
    for offset = 0, count - 1 do
        reply = reply .. string.format('%02x', space:read_u8(address + offset))
    end
    return reply
end
emu.register_frame_done(function()
    if stage == 0 and space:read_u8({run['BOOT_FLAG']}) == 0xa5 and space:read_u8({run['RUNTIME_READY']}) == 0xa5 and space:read_u16({run['FB_COMMIT_SEQ']}) >= 2 then
        print('PENGO BOOT ' .. bytes(0, 8) .. ' ' .. bytes(0xc000, 16) .. ' ' .. string.format('%04x', cpu.state['PC'].value))
        debug:command('wpset ff41,1,w,1,{{printf "PENGO PSG %02X",wpdata;g}}')
        space:write_u8({run['AUDIO_PENDING_MUSIC']}, 0x88)
        stage = 1
    elseif stage == 1 then
        frames = frames + 1
        if frames >= 3 then
            local lines = debug.consolelog
            for index = 1, #lines do
                if lines[index]:match('^PENGO PSG [%x][%x]$') then print(lines[index]) end
            end
            stage = 2
            machine:exit()
        end
    elseif stage == 0 and space:read_u8({run['BOOT_FLAG']}) == 0 and space:read_u8({run['BOOT_ERROR']}) == 2 then
        print('PENGO HALT ' .. bytes(0, 8))
        stage = 2
        machine:exit()
    end
end, 'phase5')
""")
    results = {}
    for name, path in (("canonical", ROM), ("mirror", alias)):
        with tempfile.TemporaryDirectory(dir=BUILD, prefix="phase5-mame-") as config:
            process = subprocess.run([
                binary, "coco3", "-ext", "games_master", "-cart", str(path), "-ramsize", "512K",
                "-rompath", str(rompath), "-skip_gameinfo", "-video", "none", "-sound", "none",
                "-nothrottle", "-debug", "-debugger", "none", "-autoboot_delay", "0",
                "-autoboot_script", str(probe), "-cfg_directory", config, "-nvram_directory", config,
                "-seconds_to_run", "6",
            ], capture_output=True, text=True, timeout=40, cwd=BUILD,
                env=dict(os.environ, SDL_AUDIODRIVER="dummy"))
        log = BUILD / f"phase5-mame-{name}.log"
        output = process.stdout + process.stderr
        log.write_text(output)
        require(process.returncode == 0 and "[LUA ERROR]" not in output, f"MAME {name} failed: {log}")
        if name == "canonical":
            prefix = rom[BANK_BYTES:BANK_BYTES + 16].hex()
            require(f"PENGO BOOT {BOOT_OK.hex()} {prefix}" in output, f"MAME live resident mismatch: {log}")
            writes = [int(v, 16) for v in re.findall(r"^PENGO PSG ([\da-f]{2})$", output, re.M | re.I)]
            expected_m08 = (
                [0x81, 0x06, 0x94, 0xA8, 0x20, 0xB6, 0xCF, 0x3F, 0xD6],
                [0x81, 0x06, 0x94, 0xB6, 0xCF, 0x3F, 0xD6],
            )
            require(any(writes[i:i + len(seq)] == seq for seq in expected_m08
                        for i in range(len(writes) - len(seq) + 1)),
                    f"MAME did not observe music-08 $FF41 writes {[hex(x) for x in writes]}")
            results[name] = dict(port="FF40", psg_port="FF41", boot_proof=BOOT_OK.hex(),
                                 live_resident=True, observed_psg_writes=writes)
        else:
            require(re.search(r"^PENGO HALT 0000[\da-f]{8}0200$", output, re.M | re.I),
                    f"MAME $FF44 mirror did not fail bank 2 signature: {log}")
            results[name] = dict(port="FF44", live_resident=False, boot_error=2)
    return results


def run_regressions(args):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    subprocess.run(["bash", "scripts/build.sh", "verify-gmc-audio", "--xroar", args.xroar,
                    "--mame", args.mame, "--mame-rompath", str(args.mame_rompath)],
                   cwd=ROOT, env=env, check=True)
    gmc_audio = json.loads((BUILD.parent / "gmc-audio/verification.json").read_text())
    require(gmc_audio["status"] == "pass", "verify-gmc-audio failed")
    subprocess.run(["bash", "scripts/build.sh", "verify-phase4", "--xroar", args.xroar,
                    "--mame", args.mame, "--mame-rompath", str(args.mame_rompath)],
                   cwd=ROOT, env=env, check=True)
    phase4 = json.loads((BUILD.parent / "phase4/phase4-verification.json").read_text())
    require(phase4["status"] == "pass", "verify-phase4 failed")
    return dict(verify_gmc_audio="pass", verify_phase4="pass", **phase4["regressions"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--xroar", default="xroar")
    parser.add_argument("--mame", default="mame")
    parser.add_argument("--mame-rompath", type=Path, default=Path.home() / "mame/roms")
    parser.add_argument("--case", choices=("offline", "audio", "triggers", "cycles", "mame", "regressions"))
    args = parser.parse_args()
    args.mame_rompath = args.mame_rompath.resolve()
    result = dict(status="fail")
    try:
        rom = ROM.read_bytes()
        manifest = json.loads((BUILD / "pengo-gmc-manifest.json").read_text())
        payloads = rom_payloads(rom, manifest)
        art = Art(payloads, manifest)
        result["rom_sha256"] = sha256(rom)
        result["base_commit"] = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, cwd=ROOT).strip()
        if args.case in (None, "offline"):
            result["capacity"] = verify_offline(rom, manifest)
            print("PASS: offline cue hashes, stripping, page bounds, LZSS, negative guards", flush=True)
        if args.case in (None, "audio"):
            result["audio"] = verify_boot_and_selectors(args, art, manifest, payloads)
            print("PASS: cold double-mute, $25-$27 RAM identity, all 23 selectors, music-08 loop seam, arbitration", flush=True)
        if args.case in (None, "triggers"):
            result["gameplay_triggers"] = verify_gameplay_triggers(args, art, manifest)
            print("PASS: natural gameplay triggers (maze/ready/gameplay/sfx/diamond/clear/death/game-over)", flush=True)
        if args.case in (None, "cycles"):
            result["cycles"] = verify_cycles(args, art, manifest)
            print(f"PASS: combined cycles stress={result['cycles']['stress']['peaks']} overlap={result['cycles']['overlap']['peaks']}", flush=True)
        if args.case in (None, "mame"):
            result["xroar"] = subprocess.check_output([args.xroar, "--version"], text=True).splitlines()[0]
            result["mame"] = subprocess.check_output([args.mame, "-version"], text=True).splitlines()[0]
            require(result["xroar"].startswith("XRoar 1.10") and result["mame"].startswith("0.220 "), "emulator version")
            result["mame_gmc"] = verify_mame_phase5(args.mame, args.mame_rompath, rom)
            print("PASS: MAME $FF40 boot, live $FF41 writes, $FF44 mirror rejection", flush=True)
        if args.case in (None, "regressions"):
            result["regressions"] = run_regressions(args)
            print("PASS: all legacy regressions", flush=True)
        result["status"] = "pass" if args.case is None else "case-pass"
    except (AssertionError, OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        result["error"] = str(error)
        raise SystemExit(f"Phase 5 verification failed: {error}") from error
    finally:
        out = RECEIPT if args.case is None else BUILD / f"phase5-{args.case}-verification.json"
        out.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
