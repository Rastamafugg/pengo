#!/usr/bin/env python3
"""Verify Phase 6 presentation, options/keybinds, 1P play flow, audio pacing, cycles, and regressions."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
from struct import Struct
import subprocess
import tempfile
from build_gmc import ASSETS_MAX, BANK_BYTES, BUILD, READABLE, RESIDENT_MAX, ROOT, sha256
from build_phase2_assets import decode_screen, packed, screen_tiles
from build_phase6_tracks import compile_tracks, expand_track, read_scene, sprite_pixels
import verify_phase1 as platform
from verify_phase1 import expected_map, pages, read_state, require, symbols, trace_records
from verify_phase2 import ACTIVE_CPU_LIMIT, rom_payloads
from verify_phase3 import Art, DIAMOND, EGG, ICE, UP, DOWN, LEFT, RIGHT, PUSH, trace_options
from verify_phase4 import ACTIVE, CARRY, CLEAR, DEATH, EMPTY, FLEE, GENERATE, HATCH, OVER, REFRESH, RETRY, REVEAL

ROM = BUILD / "pengo.rom"
RECEIPT = BUILD / "phase6-verification.json"
DEMO_SCREENS = ('attract-demo-horiz', 'attract-demo-vert')

def boot_proof(boot):
    return platform.BOOT_OK[:-1] + bytes((boot['BOOT_STREAM_COUNT'],))

platform.BUILD = BUILD
platform.ROM = ROM

SUB_TITLE = 0
SUB_CURTAIN = 1
SUB_DEMO = 2
SUB_THANKS = 3
SUB_RANK_VIEW = 4
SUB_OPTIONS = 5
SUB_KEYBINDS = 6
SUB_READY = 7
SUB_HYDRATE = 8
SUB_TALLY = 9
SUB_INTERMISSION = 10
SUB_RANK_ENTRY = 11
SUB_GAME_OVER = 12
SUB_TITLE_ATTRACT = 13
SUB_CREDITS = 14

MENU_UP = 0x01
MENU_DOWN = 0x02
MENU_LEFT = 0x04
MENU_RIGHT = 0x08
MENU_SPACE = 0x10
MENU_ENTER = 0x20
MENU_BREAK = 0x40

MUTE = [0x9F, 0xBF, 0xDF, 0xFF]


class Phase6Game:
    """XRoar GDB helper aware of Phase 6 hold-swap and presentation states."""

    def __init__(self, remote, run, p6low, page32, art, manifest):
        self.remote = remote
        self.run = run
        self.p6low = p6low
        self.page32 = page32
        self.art = art
        self.manifest = manifest
        self.count = 0

    def sym(self, name):
        for table in (self.run, self.p6low, self.page32):
            if name in table:
                return table[name]
        raise KeyError(name)

    def raw(self, name, size):
        return self.remote.read(self.sym(name), size)

    def value(self, name, size=1):
        return int.from_bytes(self.raw(name, size), "big")

    def write(self, name, value, size=1):
        data = value.to_bytes(size, "big") if isinstance(value, int) else bytes(value)
        self.remote.write(self.sym(name), data)

    def state(self, **values):
        for name, value in values.items():
            self.write(name, value)

    def live_palette(self):
        return bytes(value & 63 for value in self.remote.read(0xFFB0, 16))

    def score(self):
        return int(self.raw("SCORE_1P", 3).hex())

    def score_hi(self):
        return int(self.raw("SCORE_HI", 3).hex())

    def score_setup(self, score, hi=None):
        hi = score if hi is None else hi
        for name, val, row in (("SCORE_1P", score, 3), ("SCORE_HI", hi, 7)):
            self.write(name, bytes.fromhex(f"{val:06d}"))
            digits = bytes(v for d in f"{val:06d}" for v in (int(d), 3))
            self.remote.write(self.run["HUD"] + row * 14, digits)

    def slot_cue(self, slot):
        raw = self.raw("AUDIO_SLOTS", 24)[slot * 8:slot * 8 + 8]
        return raw[0], int.from_bytes(raw[4:6], "big")

    def expect_cue(self, slot, gid):
        entry = self.manifest["audio_cues"][str(gid)]
        got = self.slot_cue(slot)
        exp = (entry["page"], entry["address"])
        require(got == exp, f"slot {slot}: expected cue {gid} {exp!r}, got {got!r}")

    def step(self, frames=1, menu_keys=0, trace=False, key_rows=None, measure=False):
        require(frames == 1 or not trace, "trace one frame at a time")
        require(frames == 1 or not measure, "measure one frame at a time")
        self.write("INPUT_OVERRIDE", 0 if menu_keys is None else (0x80 | menu_keys))
        for _ in range(frames):
            previous_frame = self.value("FRAMES", 2)
            if key_rows is not None:
                scan = self.p6low["p6_scan_matrix_done"]
                self.remote.point(scan)
                self.remote.stop_at(scan)
                self.remote.point(scan, False)
                self.write("P6_KEY_ROWS", key_rows)
            if trace:
                require(self.remote.monitor("trace 1") == "OK", "trace enable failed")
            if measure:
                render_end = self.run["frame_render_end"]
                self.remote.point(render_end)
                self.remote.stop_at(self.run["game_active_start"])
                start = platform.monitor_cycles(self.remote)
                self.remote.stop_at(render_end)
                end = platform.monitor_cycles(self.remote)
                self.remote.point(render_end, False)
                require(start is not None and end is not None and end >= start,
                        "XRoar active-frame cycle counters unavailable")
                # The monitor truncates event ticks to units of two fast CPU cycles.
                # Include the quantization margin and the preceding calibration NOP
                # counted by the instruction-trace boundary.
                cycle_upper_bound = (end - start) * 2 + 3
            self.remote.stop_at(self.run["phase6_loop"])
            self.count += 1
            if trace:
                require(self.remote.monitor("trace 0") == "OK", "trace disable failed")
            state = read_state(self.remote, self.run)
            expected_frame = (previous_frame + 1) & 0xFFFF
            if (state["FB_COMMIT_SEQ"] != expected_frame or state["FB_SIM_SEQ"] != expected_frame
                    or state["FRAMES"] != expected_frame or state["FB_MISSED_COMMITS"]
                    or state["RUNTIME_ERROR"] or state["FB_RENDER_PENDING"]):
                modes = {name: self.value(name) for name in
                         ("ROUND_MODE", "P6_SUBMODE", "P6_NEXT_SUBMODE", "P6_LOAD_PHASE")}
                raise RuntimeError(f"frame handshake mismatch at step {self.count}: {dict(state, **modes)}")
        return cycle_upper_bound if measure else None

    def tap_menu(self, key_mask):
        self.step(1, menu_keys=key_mask)
        self.step(1, menu_keys=0)

    def wait(self, predicate, max_frames, menu_keys=0):
        for _ in range(max_frames):
            if predicate():
                return
            self.step(1, menu_keys=menu_keys)
        require(predicate(), f"timeout after {max_frames} frames (sub={self.value('P6_SUBMODE')}, round={self.value('ROUND_MODE')})")

    def front_and_back_fb(self):
        back = self.value("FB_BACK_ID")
        front = back ^ 1
        out = {}
        try:
            for bid in (0, 1):
                base = 0x28 if bid == 0 else 0x2D
                self.remote.write(0xFFA1, bytes(range(base, base + 5)))
                out[bid] = self.remote.read(0x2000, 36016)
        finally:
            self.remote.write(0xFFA1, bytes(expected_map(back, 0x3F)[1:6]))
        return front, back, out

    def front_rows(self, top, bottom):
        back = self.value("FB_BACK_ID")
        try:
            self.remote.write(0xFFA1, bytes(expected_map(back ^ 1, 0x3F)[1:6]))
            return self.remote.read(0x2000 + top * 160, (bottom - top) * 160)
        finally:
            self.remote.write(0xFFA1, bytes(expected_map(back, 0x3F)[1:6]))


@contextmanager
def live_game(args, art, manifest, name, psg_trap=False, setup=None):
    boot = symbols("bootstrap")
    run = symbols("resident")
    p6low = symbols("p6low")
    page32 = symbols("page32")
    opts = trace_options(boot) + ("-no-ratelimit",)
    if psg_trap:
        opts += ("-trap", "write=0xff41", "-trap-trace-n", "1",
                 "-trap", f"write={run['FRAMES']:#x}", "-trap-trace-n", "1")
    with platform.xroar(args.xroar, ROM, name, opts, phase=6) as (remote, log):
        game = Phase6Game(remote, run, p6low, page32, art, manifest)
        halt = boot["LOADER_RAM"] + boot["boot_halt"] - boot["loader_start"]
        loop = run["phase6_loop"]
        for addr in (halt, run["runtime_fault_halt"], loop):
            remote.point(addr)
        remote.stop_at(loop)
        require(remote.read(0, 8) == boot_proof(boot), f"XRoar Phase 6 boot proof mismatch: {remote.read(0, 8).hex()}")
        require(pages(remote) == expected_map(game.value("FB_BACK_ID"), 0x3F), "boot MMU mismatch")
        require(game.raw('P6_TRACK_OUT', game.sym('P6_CACHE_SLICE') - game.sym('P6_TRACK_OUT')) ==
                bytes(game.sym('P6_CACHE_SLICE') - game.sym('P6_TRACK_OUT')),
                'cold boot track state was not initialized')
        require(game.raw('P6_EVENT_A', game.sym('P6_LOGO_B') + 1 - game.sym('P6_EVENT_A')) ==
                bytes(game.sym('P6_LOGO_B') + 1 - game.sym('P6_EVENT_A')),
                'cold boot event state was not initialized')
        require(game.raw('P6_ACTORS', 72) == bytes(72), 'cold boot actor history was not initialized')
        if setup:
            setup(game)
        remote.point(0xFF40, kind=2)
        yield game
    game.log = log
    game.boot = boot


def inspect_trace_cycles(log, boot, run, expected_handoff_banks=None):
    if expected_handoff_banks is None:
        expected_handoff_banks = boot['BOOT_STREAM_COUNT'] + 2
    records = trace_records(log)
    handoff = boot["LOADER_RAM"] + boot["boot_allram"] - boot["loader_start"]
    at = next((i for i, (pc, op, _, _) in enumerate(records) if pc == handoff and op == "b7ffdf"), None)
    banks = [i for i, (_, op, _, _) in enumerate(records) if op == "b7ff40"]
    require(at is not None and len(banks) == expected_handoff_banks and all(i < at for i in banks),
            f"unexpected $FF40 bank writes: count={len(banks)}, at={at}")

    frame_cycles = []
    cur = None
    for pc, code, _, dt in records:
        if pc == run["game_active_start"]:
            cur = 0
        if cur is not None:
            require(pc != run["vbord_irq"], "Vbord interrupted active frame work")
            cur += dt
            if pc == run["frame_render_end"]:
                require(cur % 8 == 0, f"unaligned event ticks: {cur}")
                cycles = cur // 8
                require(cycles <= ACTIVE_CPU_LIMIT, f"active frame exceeded 27000 cycles: {cycles}")
                frame_cycles.append(cycles)
                cur = None
    require(frame_cycles, "no active frames traced")
    return max(frame_cycles), frame_cycles


def verify_boot_stream_table(rom, segments, payloads):
    entry = Struct('>BBHHHH')
    boot = symbols('bootstrap')
    table_start = boot['boot_stream_table'] - 0xC000
    bootstrap = next(segment for segment in segments if segment['name'] == 'bootstrap')
    streams = {(segment.get('boot_page', segment.get('physical_page')), segment['destination']): segment
               for segment in segments if 'expanded_size' in segment}
    table_end = table_start + boot['BOOT_STREAM_COUNT'] * entry.size
    require(bootstrap['bank'] == 0 and bootstrap['start'] <= table_start <= table_end <= bootstrap['end'],
            'boot table exceeds bootstrap')
    for record in entry.iter_unpack(rom[table_start:table_end]):
        bank, page, start, end, destination, finish = record
        segment = streams.pop((page, destination))
        expected = (segment['bank'], page, 0xC000 + segment['start'], 0xC000 + segment['end'],
                    destination, destination + segment['expanded_size'])
        require(record == expected, 'boot source or destination differs from verified manifest')
    require(not streams, 'boot table omits compressed payloads')


def verify_offline(rom, manifest):
    require(manifest.get("game_phase") == 6, f"expected game_phase=6, got {manifest.get('game_phase')}")
    bank_count = 4
    require(len(rom) == bank_count * BANK_BYTES and manifest["rom_size"] == len(rom), "ROM size mismatch")
    require(manifest["bank_size"] == BANK_BYTES and manifest["readable_bank_bytes"] == READABLE,
            "GMC bank geometry differs from the loader window")
    payloads = rom_payloads(rom, manifest)
    require(len(payloads[0x3E]) <= RESIDENT_MAX, "resident > 8192 B")

    segments = manifest["segments"]
    bank_occupied = [0] * bank_count
    for segment in segments:
        bank_occupied[segment["bank"]] += segment["size"]
    bank_free = [READABLE - used for used in bank_occupied]
    require(bank_occupied == manifest["bank_occupied_bytes"] and bank_free == manifest["bank_free_bytes"]
            and sum(bank_free) == manifest["rom_readable_free_bytes"],
            "GMC capacity totals differ from the verified ROM segments")

    low_seg = next(segment for segment in segments if segment["name"] == "low-module")
    bank_start = low_seg["bank"] * BANK_BYTES
    from gmc_zx0 import decompress as unpack_boot
    low_mod = unpack_boot(rom[bank_start + low_seg["start"]:bank_start + low_seg["end"]], low_seg["expanded_size"])
    require(low_seg["destination"] == 0xA800 and len(low_mod) <= 0x1000,
            "low module does not fit at $0800-$17FF")
    require(low_mod == (BUILD / "pengo-low-module.bin").read_bytes(),
            "low module in ROM differs from the assembled module")

    p6_seg = next(segment for segment in segments if segment["name"] == "phase6-low-ram")
    p6_low = payloads[0x38]
    require(p6_seg["physical_page"] == 0x38 and len(p6_low) <= 0x0500,
            "Phase 6 low module does not fit at $1900-$1DFF")
    require(p6_low == (BUILD / "pengo-p6low.bin").read_bytes(),
            "Phase 6 low module in ROM differs from the assembled module")
    verify_boot_stream_table(rom, segments, payloads)

    track_pages, _, _, tracks, expanded_sprites = compile_tracks(tuple(manifest['phase6_tracks']), native=True)
    require(not (payloads.keys() & expanded_sprites.keys()), 'boot-expanded sprite page overlaps a ROM payload')
    scoped_sizes = {page: len(data) for page, data in {**payloads, **expanded_sprites}.items()
                    if page not in (0x38, 0x3E)}
    for page, size in scoped_sizes.items():
        require(size <= ASSETS_MAX, f'scoped page ${page:02X} exceeds {ASSETS_MAX} B')
    require(tracks == manifest['phase6_tracks'], 'native tracks differ from the current TMX compilation')
    for page, expected in track_pages.items():
        require(payloads[page] == expected, f'native track data page ${page:02X} differs')
    require(manifest['phase6_track_sprite_pages'] == {f'{page:02x}': dict(bytes=len(data), sha256=sha256(data))
                                                      for page, data in expanded_sprites.items()},
            'native sprite reconstruction hashes differ')
    all_tracks = tracks
    _, title_palette, _, _, _ = read_scene('attract-title')
    title_background = screen_tiles('attract-title', title_palette)[2]
    for top in (88, 112):
        require(not any(title_background[row * 160 + 52:row * 160 + 60]
                        != bytes(8) for row in range(top, top + 16)),
                'title legend fast erase requires black 16x16 underlays')
    page32 = symbols("page32")
    vectors = ("p6_main_tick", "p6_enter_unused", "p6_init_game", "p6_enter_ready",
               "p6_enter_tally", "p6_enter_over", "p6_boot_title")
    for offset, target in zip(range(0, 3 * len(vectors), 3), vectors):
        address = 0xE000 + offset
        displacement = page32[target] - (address + 3)
        expected = bytes((0x16,)) + displacement.to_bytes(2, "big", signed=True)
        require(payloads[0x32][offset:offset + 3] == expected,
                f"page $32 entry at ${address:04X} does not branch to {target}")
    page20 = symbols("page20")
    for offset, target in ((0, 'p6_polish_glyph'), (3, 'p6_aurora_tick'), (6, 'p6_event_tile'), (9, 'p6_event_tick')):
        displacement = page20[target] - (0xE000 + offset + 3)
        require(payloads[0x20][offset:offset+3] == b'\x16' + displacement.to_bytes(2, 'big', signed=True),
                'page $20 vector differs')
    from build_phase6_events import compile_events
    event_pages, _, event_meta = compile_events()
    for page, expected in event_pages.items():
        require(payloads[page] == expected, 'demo event page differs')
    require(sum(v['event_frames'] for v in event_meta.values()) == 1183, 'demo event coverage differs')
    sprite_meta = manifest['phase6_sprites']
    # Verify negative guards remain intact
    from build_gmc import Cartridge, checked_payload
    try:
        checked_payload("bad-low", b"\x00" * 1281, 0x0500)
        raise RuntimeError("expected low limit error")
    except ValueError:
        pass
    try:
        Cartridge().put("bad-bank", 0, READABLE - 4, b"\x00" * 8)
        raise RuntimeError("expected cartridge bank bound error")
    except ValueError:
        pass

    return dict(
        rom_bytes=len(rom),
        resident_bytes=len(payloads[0x3E]),
        low_module_bytes=len(low_mod),
        phase6_low_bytes=len(p6_low),
        page20_bytes=len(payloads[0x20]),
        page32_bytes=len(payloads[0x32]),
        page33_bytes=len(payloads[0x33]),
        scoped_page_bytes={f'{page:02X}': size for page, size in sorted(scoped_sizes.items())},
        unique_sprite_streams=sprite_meta["unique_streams"],
        bank_occupied_bytes=bank_occupied,
        bank_free_bytes=bank_free,
        rom_readable_free_bytes=sum(bank_free),
        track_frames={name: scene['frames'] for name, scene in all_tracks.items()},
        native_track_scenes=list(tracks),
    )


def verify_frame_guards(buffers, label):
    for bid, frame in buffers.items():
        guard = bytes(range(0xA0 + bid * 16, 0xB0 + bid * 16))
        require(frame[-176:-16] == bytes(160) and frame[-16:] == guard,
                f"{label} buffer {bid} black row or guard corrupted")


def verify_native_tracks(args, art, manifest):
    results = {}
    with live_game(args, art, manifest, 'tmx-act-end') as game:
        for page, record in manifest['phase6_track_sprite_pages'].items():
            game.remote.write(0xFFA7, bytes((int(page, 16),)))
            require(sha256(game.remote.read(0xE000, record['bytes'])) == record['sha256'],
                    f'boot-expanded sprite page ${page} differs from the offline stream')
        game.remote.write(0xFFA7, b'\x3f')
        game.tap_menu(MENU_ENTER)
        game.wait(lambda: game.value('ROUND_MODE') == ACTIVE, 700)
        for name, scene in manifest['phase6_tracks'].items():
            if name != 'act-clear-odd' and not name.startswith('intermission-act-'):
                continue
            root, palette, tracks, first, last = read_scene(name)
            act = 1 if name == 'act-clear-odd' else int(name.rsplit('-', 1)[1])
            band = (act // 2) % 6
            expected_frames = list(zip(*(expand_track(track, first, last) for track in tracks)))
            costs = {(sprite['gid'], sprite['flip_x'], sprite['flip_y']): sprite['versions'] for sprite in scene['sprites']}
            complexity = [sum(costs[gid, fx, fy][x & 1]['bytes'] + 100 + (x & 1) * 50
                              for x, _, gid, fx, fy in (*frame, *expected_frames[max(0, index - 2)]) if gid)
                          for index, frame in enumerate(expected_frames)]
            samples = {0, len(expected_frames) // 2, len(expected_frames) - 1}
            samples.update(sorted(range(len(expected_frames)), key=complexity.__getitem__, reverse=True)[:6])
            if act >= 10:
                cabinet = {(gid, fx, fy) for _, _, gid, fx, fy in expected_frames[0][1:5]}
                require(len(cabinet) == 4 and all(gid for gid, _, _ in cabinet), f'{name}: cabinet must have four distinct poses')
            game.state(ACT_NUMBER=act, LIVES=3, ROUND_MODE=CLEAR, ROUND_DELAY=0)
            game.write('ROUND_TICKS', (600, 1500, 2100, 2700, 3300, 3900)[band], 2)
            game.write('CLEAR_AWARD', 0, 2)
            game.write('AUDIO_SLOTS', bytes(24))
            game.step()
            game.wait(lambda: game.value('P6_SUBMODE') == SUB_TALLY and not game.value('P6_LOAD_PHASE'), 120)
            require(game.live_palette() == palette, f'{name}: live GIME palette differs from the map')
            front, _, buffers = game.front_and_back_fb()
            verify_frame_guards(buffers, name + ' tally')
            tally = buffers[front][:36000]
            _, _, base = screen_tiles(name, palette)
            reference = bytearray(base)
            white = palette.index(0x3F)
            paint_expected_text(reference, art, 0, 9, f'{game.score():6d}', white)
            paint_expected_text(reference, art, 0, 18, f'{game.score_hi():6d}', white)
            for row in (1, 2):
                paint_expected_text(reference, art, row, 10, '    ', white)
            for row in range(6, 17, 2):
                color = 2 if row == band * 2 + 6 else 1
                for line in range(8):
                    offset = (row * 8 + line) * 160 + 32
                    source = base[offset:offset + 96]
                    reference[offset:offset + 96] = packed(
                        color if nibble else 0 for byte in source for nibble in (byte >> 4, byte & 15))
            digits = game.value('P6_TALLY_MIN'), game.value('P6_TALLY_SEC')
            paint_expected_text(reference, art, 4, 19, str(digits[0]), white)
            paint_expected_text(reference, art, 4, 25, f'{digits[1]:02d}', white)
            paint_expected_text(reference, art, 27, 10, f'{act:2d}', white)
            for owner, framebuffer in buffers.items():
                difference = next((offset for offset, (actual, expected) in
                                   enumerate(zip(framebuffer, reference)) if actual != expected), None)
                require(difference is None, f'{name}: tally buffer {owner} differs at byte {difference}')
            if act % 2 == 0:
                game.wait(lambda: game.value('P6_SUBMODE') == SUB_INTERMISSION, 75)
            all_poses = {(gid, fx, fy) for frame in expected_frames for _, _, gid, fx, fy in frame if gid}
            pixels = {pose: sprite_pixels(root, palette, pose) for pose in all_poses}
            rows = [y for frame in expected_frames for _, y, gid, _, _ in frame if gid]
            top, bottom = min(rows), max(rows) + 16
            peak_bound = 0
            game.remote.point(game.run["game_active_start"])
            for index, expected in enumerate(expected_frames):
                bound = game.step(trace=index in samples, measure=True)
                peak_bound = max(peak_bound, bound)
                require(bound <= ACTIVE_CPU_LIMIT, f'{name}: frame {first + index} may exceed 27000 cycles ({bound})')
                require(game.value('P6_TIMER', 2) == index + 1, f'{name}: animation timer skipped frame {index}')
                actual = []
                states = game.raw('P6_TRACK_STATE', 90)
                for slot in range(6):
                    state = states[slot * 15 + 6:slot * 15 + 10]
                    if state[3]:
                        pose = scene['sprites'][state[3] - 1]
                        actual.append((int.from_bytes(state[:2], 'big'), state[2],
                                       pose['gid'], pose['flip_x'], pose['flip_y']))
                    else:
                        actual.append((0, 0, 0, 0, 0))
                require(tuple(actual) == expected, f'{name}: native sprite tuple differs at TMX frame {first + index}')
                frame = bytearray(tally[top * 160:bottom * 160])
                for x, y, gid, flip_x, flip_y in expected:
                    if not gid:
                        continue
                    for row, scan in enumerate(pixels[gid, flip_x, flip_y]):
                        for col, color in enumerate(scan):
                            if color:
                                offset = (row + y - top) * 160 + (col + x) // 2
                                shift = 0 if (col + x) & 1 else 4
                                frame[offset] = (frame[offset] & ~(15 << shift)) | (color << shift)
                if index in samples:
                    front, _, buffers = game.front_and_back_fb()
                    verify_frame_guards(buffers, name + f' sprite frame {index}')
                    actual = buffers[front][:36000]
                    require(actual[:top * 160] == tally[:top * 160]
                            and actual[bottom * 160:] == tally[bottom * 160:],
                            f'{name}: pixels outside actor band changed at TMX frame {first + index}')
                    actual = actual[top * 160:bottom * 160]
                else:
                    actual = game.front_rows(top, bottom)
                require(frame == actual, f'{name}: wrong published actor pixels at TMX frame {first + index}')
            game.remote.point(game.run["game_active_start"], False)
            results[name] = dict(live_actor_frames=len(expected_frames), live_actor_band_checks=len(expected_frames),
                                 full_frame_samples=len(samples), all_frame_cycle_upper_bound=peak_bound,
                                 missed_commits=0)
            print(f'{name}: {len(expected_frames)} live actor frames, peak cycle bound {peak_bound}', flush=True)
            game.write('AUDIO_SLOTS', bytes(24))
            game.wait(lambda: game.value('ROUND_MODE') == GENERATE, 560)
            game.write('AUDIO_SLOTS', bytes(24))
            game.wait(lambda: game.value('ROUND_MODE') == REVEAL, 150)
            game.write('AUDIO_SLOTS', bytes(24))
            game.write('ROUND_DELAY', 1)
            game.wait(lambda: game.value('ROUND_MODE') == ACTIVE, 5)
    peak, _ = inspect_trace_cycles(game.log, game.boot, game.run)
    return dict(scenes=results, sampled_peak_cycles=peak, post_handoff_ff40_writes=0)


def verify_thanks_reveal(game, expected):
    # Locate each message span in the reference framebuffer. The score strip is dynamic.
    spans = []
    for row in range(2, 28):
        cells = []
        for col in range(40):
            offset = row * 1280 + col * 4
            if any(any(expected[offset + y * 160:offset + y * 160 + 4]) for y in range(8)):
                cells.append(offset)
        if cells:
            spans.extend(range(min(cells), max(cells) + 4, 4))

    def check(buffers, count):
        frame = bytearray(expected)
        for offset in spans[count:]:
            for y in range(8):
                start = offset + y * 160
                frame[start:start + 4] = bytes(4)
        verify_frame_guards(buffers, f"thanks reveal step {count}")
        for bid, actual in buffers.items():
            require(actual[16 * 160:-16] == frame[16 * 160:],
                    f"thanks reveal step {count}, buffer {bid}: pixels differ")

    _, _, buffers = game.front_and_back_fb()
    check(buffers, 0)
    visible_cells = 0
    for count, offset in enumerate(spans, 1):
        game.step()
        front, _, buffers = game.front_and_back_fb()
        check({front: buffers[front]}, count)
        game.step()
        _, _, buffers = game.front_and_back_fb()
        check(buffers, count)
        if any(any(expected[offset + y * 160:offset + y * 160 + 4]) for y in range(8)):
            visible_cells += 1
        game.step(2)
    return dict(cells=len(spans), visible_glyphs=visible_cells, frames_per_cell=4,
                first_glyph_frame=1, final_glyph_frame=1 + (len(spans) - 1) * 4)


def paint_expected_text(frame, art, row, col, text, color):
    for column, letter in enumerate(text):
        pixels = art.glyphs[letter if letter != " " else "SPACE"]
        for scan in range(8):
            start = row * 1280 + (col + column) * 4 + scan * 160
            frame[start:start + 4] = packed(color * value for value in pixels[scan * 8:(scan + 1) * 8])


def verify_options_and_keybinds(args, art, manifest):
    with live_game(args, art, manifest, "options-keybinds") as game:
        require(game.value("OPT_DIFFICULTY") == 1 and game.value("OPT_EXTRA_LIFE") == 0,
                "default options should be Medium (1) and 30,000 (0)")
        require(list(game.raw("KEY_BIND", 5)) == [27, 35, 43, 51, 59], "default keybinds mismatch")

        # Title -> Options (Down, Space)
        game.tap_menu(MENU_DOWN)
        game.tap_menu(MENU_SPACE)
        game.wait(lambda: game.value("P6_SUBMODE") == SUB_OPTIONS and game.value("P6_LOAD_PHASE") == 0, 180)

        # Toggle Difficulty: 1 -> 2 -> 3 -> 0 -> 2
        for expected in (2, 3, 0, 1, 2):
            game.tap_menu(MENU_RIGHT)
            require(game.value("OPT_DIFFICULTY") == expected, f"difficulty expected {expected}")
        # Toggle Extra Life: 0 -> 1 (50,000)
        game.tap_menu(MENU_DOWN)
        game.tap_menu(MENU_RIGHT)
        require(game.value("OPT_EXTRA_LIFE") == 1, "extra life expected 1 (50000)")

        # Enter Keybinds: Down -> Space
        game.tap_menu(MENU_DOWN)
        game.tap_menu(MENU_SPACE)
        game.wait(lambda: game.value("P6_SUBMODE") == SUB_KEYBINDS and game.value("P6_LOAD_PHASE") == 0, 180)

        # Substitute the matrix immediately after the PIA read, before runtime key decoding.
        game.tap_menu(MENU_SPACE)
        require(game.value("P6_CAPTURE_STATE") == 2, "did not enter capture state")
        game.step(menu_keys=None, key_rows=bytes((0, 0, 0, 0, 1 << 3, 0, 0, 0)))
        require(game.value("P6_CAPTURE_STATE") == 1 and game.value("KEY_BIND") == 27,
                "duplicate Down binding was accepted")
        game.step()
        w_key = bytes((0, 0, 0, 0, 0, 0, 0, 1 << 2))
        game.step(menu_keys=None, key_rows=w_key)
        require(game.value("P6_CAPTURE_STATE") == 3 and game.value("KEY_BIND") == 58,
                "Up was not rebound to W")
        game.step()
        require(game.value("P6_CAPTURE_STATE") == 0, "capture did not finish after release")

        # Exit Keybinds -> Options -> Title -> Start 1P Game with Difficulty=2 (Hard), Extra Life=1 (50k)
        game.tap_menu(MENU_BREAK)
        game.wait(lambda: game.value("P6_SUBMODE") == SUB_OPTIONS and game.value("P6_LOAD_PHASE") == 0, 180)
        game.tap_menu(MENU_BREAK)
        game.wait(lambda: game.value("P6_SUBMODE") == SUB_TITLE and game.value("P6_LOAD_PHASE") == 0, 180)
        require(game.value("OPT_DIFFICULTY") == 2 and game.value("OPT_EXTRA_LIFE") == 1,
                "options did not persist returning to Title")

        game.tap_menu(MENU_UP)
        game.tap_menu(MENU_ENTER)
        game.wait(lambda: game.value("ROUND_MODE") == ACTIVE, 700)
        require(game.value("ACT_NUMBER") == 1 and game.value("BEE_PERIOD") == 10,
                f"Act 1 Hard bee period expected 10, got {game.value('BEE_PERIOD')}")
        require(game.value("KEY_BIND") == 58, "key binding did not persist entering gameplay")
        game.step(menu_keys=None, key_rows=w_key)
        require(game.value("REQUEST_DIR") == UP, "remapped W did not request Up in gameplay")
    return dict(default_diff=1, tested_diff=2, act1_hard_bee_period=10, up_switch=58)


def verify_extra_life_and_keybind_gameplay(args, art, manifest):
    """Test real Extra-Life thresholds (30k vs 50k) and difficulty formula across acts in live gameplay."""
    periods = {}
    for act, diff in ((1, 0), (1, 1), (1, 2), (1, 3), (5, 2), (13, 3)):
        with live_game(args, art, manifest, f"rules-act{act}-diff{diff}") as game:
            game.tap_menu(MENU_ENTER)
            game.state(OPT_DIFFICULTY=diff, ACT_NUMBER=act)
            game.wait(lambda: game.value("ROUND_MODE") == GENERATE, 180)
            exp = 12 - ((act - 1) // 4) - diff
            got = game.value("BEE_PERIOD")
            require(got == exp, f"act={act} diff={diff}: expected BEE_PERIOD={exp}, got {got}")
            periods[f"act{act}_d{diff}"] = got

    with live_game(args, art, manifest, "rules-thresholds") as game:
        game.tap_menu(MENU_ENTER)
        game.wait(lambda: game.value("ROUND_MODE") == ACTIVE, 700)
        for opt_extra, start_score, expect_life in ((1, 29000, 3), (1, 49000, 4), (0, 29000, 4)):
            game.state(OPT_EXTRA_LIFE=opt_extra, ACT_NUMBER=1, LIVES=3, EXTRA_LIFE=0,
                       BEES_ALIVE=0, RESERVE_EGGS=0, ROUND_MODE=ACTIVE)
            game.score_setup(start_score)
            game.write("ROUND_TICKS", 500, 2)
            game.step(1)
            require(game.value("ROUND_MODE") == CLEAR, "did not enter CLEAR")
            # Wait for CLEAR + TALLY entry (where score_add awards 5,000)
            game.wait(lambda: game.value("ROUND_MODE") >= 8 and game.value("P6_SUBMODE") == SUB_TALLY
                      and game.value("P6_LOAD_PHASE") == 0 and game.value("P6_TALLY_PAID") == 1, 360)
            require(game.score() == start_score + 5000, f"expected {start_score + 5000}, got {game.score()}")
            require(game.value("LIVES") == expect_life,
                    f"opt_extra={opt_extra} score={start_score}: expected LIVES={expect_life}, got {game.value('LIVES')}")
            if expect_life == 4:
                require(game.value("EXTRA_LIFE") == 1, "EXTRA_LIFE flag not set")
    return dict(bee_periods=periods, threshold_30k_and_50k="verified")


def verify_gameplay_hud(game, label):
    """Compare the full gameplay HUD with glyph masks on both framebuffers."""
    game.step(2)  # Both owners must have consumed the latest HUD updates.
    hud = game.raw("HUD", game.run["HUD_SIZE"] * 2)
    masks_start = game.run["TEXT_MASKS"] - 0xE000
    core = (BUILD / "pengo-page-3f.bin").read_bytes()
    _, _, buffers = game.front_and_back_fb()
    for cell in range(game.run["HUD_SIZE"]):
        glyph, color = hud[cell * 2:cell * 2 + 2]
        row, col = divmod(cell, 7)
        start = row * 1280 + 132 + col * 4
        for scan in range(8):
            mask = core[masks_start + glyph * 8 + scan]
            pixels = [color if mask & (0x80 >> x) else 0 for x in range(8)]
            expected = bytes(a * 16 + b for a, b in zip(pixels[::2], pixels[1::2]))
            offset = start + scan * 160
            for owner, frame in buffers.items():
                require(frame[offset:offset + 4] == expected,
                        f"{label} HUD buffer {owner} cell ({row},{col}) line {scan}: "
                        f"{frame[offset:offset + 4].hex()} != {expected.hex()}")


def verify_gameplay_tempo(game):
    """Check the opening and late-round rates against the same live cue."""
    game.write("BEES", bytes(4 * game.run["BEE_BYTES"]))
    game.state(BEES_ALIVE=1, RESERVE_EGGS=0)
    wait = game.run["AUDIO_SLOTS"] + game.run["AS_WAIT"]
    rates = {}
    for label, ticks, expected_wait, expected_loop in (
        ("opening", 100, 2, 1152),
        ("late_round", game.run["ROUND_HURRY_TICKS"] - 1, 4, 576),
        ("flee_active", 100, 4, 576),
    ):
        if label == "flee_active":
            game.write("BEES", bytes((128, 96, FLEE, DOWN, 255)) + bytes(35))
            game.state(ROUND_MODE=8, P6_SUBMODE=SUB_HYDRATE, P6_NEXT_SUBMODE=SUB_HYDRATE, P6_LOAD_PHASE=0)
        game.write("ROUND_TICKS", ticks, 2)
        saved_wait = game.remote.read(wait, 1)
        game.remote.write(wait, b"\x08")
        game.step(4)
        game.expect_cue(0, 8)
        ticks_elapsed = 8 - game.remote.read(wait, 1)[0]
        require(ticks_elapsed == expected_wait, f"{label}: advanced {ticks_elapsed} music ticks over four frames")
        game.remote.write(wait, saved_wait)

        # Compare slot state on the same four-frame scheduler phase.
        game.step(4)
        expected_slot = game.raw("AUDIO_SLOTS", 8)
        for loop_frames in range(4, expected_loop + 1, 4):
            game.step(4)
            if game.raw("AUDIO_SLOTS", 8) == expected_slot:
                break
        else:
            raise RuntimeError(f"{label}: gameplay cue did not loop within {expected_loop} frames")
        require(loop_frames == expected_loop, f"{label}: gameplay cue repeated after {loop_frames} frames")
        rates[label] = dict(music_ticks_per_four_video_frames=ticks_elapsed, coco_loop_frames=loop_frames)
        if label == "flee_active":
            rates[label]["fixture"] = "Foreground parked; live VBlank/audio, flee flag active, round clock below hurry"
    return rates


def wait_game_over_thanks(game, palette):
    game.wait(lambda: game.value("ROUND_MODE") == OVER, 220)
    game.wait(lambda: game.value("P6_SUBMODE") == SUB_THANKS and game.value("P6_LOAD_PHASE") == 0, 200)
    require(game.live_palette() == palette, "closing screen palette mismatch")


def verify_complete_flow_and_pacing(args, art, manifest, payloads):
    """Verify full 1P progression, all audio cue lengths, tally bands, all 8 intermissions, Game Over + Ranking."""
    # 1. Start -> music-00 (15) -> Ready -> Hydrate -> music-01 (271) -> music-02 (161) -> music-08
    with live_game(args, art, manifest, "flow-start-death-retry", psg_trap=True) as game:
        game.tap_menu(MENU_SPACE)
        game.expect_cue(0, 0)  # music-00 start!
        # Verify 2P 000000 HUD label/score initialized during gameplay boot
        game.wait(lambda: game.value("ROUND_MODE") == GENERATE, 180)
        game.expect_cue(0, 1)  # music-01
        t_gen_start = game.count
        game.wait(lambda: game.value("ROUND_MODE") == REVEAL, 320)
        gen_frames = game.count - t_gen_start
        require(gen_frames >= 250, f"music-01 cut short at {gen_frames} frames")
        game.expect_cue(0, 2)  # music-02
        t_rev_start = game.count
        game.wait(lambda: game.value("ROUND_MODE") == ACTIVE, 220)
        rev_frames = game.count - t_rev_start
        require(rev_frames >= 161, f"music-02 cut short at {rev_frames} frames before music-08")
        game.expect_cue(0, 8)  # music-08 after music-02 finished
        # Verify right-hand 56px HUD retains 2P 000000 geometry
        hud = game.raw("HUD", game.run["HUD_SIZE"] * 2)
        hud_row10 = [hud[(10 * 7 + c) * 2] for c in range(7)]
        hud_row11 = [hud[(11 * 7 + c) * 2] for c in range(7)]
        require(hud_row10[0:2] == [2, 25] and hud_row11[:6] == [0] * 6,
                f"HUD 2P geometry corrupted: row10={hud_row10} row11={hud_row11}")
        verify_gameplay_hud(game, "opening")

        # 2. Death -> music-05 (161 ticks) -> Retry player-ready -> hydrate -> music-02 (161 ticks) -> music-08
        game.state(LIVES=2, ROUND_MODE=ACTIVE)
        px, py = game.raw("PLAYER_X", 2)
        game.raw("BEES", 10)
        game.remote.write(game.run["BEES"], bytes((px, py, 1, 0, 0, 0, 16, 0, 1, 0)))
        game.step(1)
        require(game.value("ROUND_MODE") == DEATH, "did not enter DEATH")
        game.expect_cue(0, 5)  # music-05
        t_d_start = game.count
        game.wait(lambda: game.value("P6_SUBMODE") == SUB_READY and game.value("ROUND_MODE") >= 8, 220)
        death_frames = game.count - t_d_start
        require(death_frames >= 161, f"music-05 truncated at {death_frames} frames")
        game.wait(lambda: game.value("ROUND_MODE") == RETRY, 160)
        game.expect_cue(0, 2)  # music-02 retry
        t_ret_start = game.count
        game.wait(lambda: game.value("ROUND_MODE") == ACTIVE, 220)
        ret_frames = game.count - t_ret_start
        require(ret_frames >= 161, f"retry music-02 truncated at {ret_frames} frames")
        game.expect_cue(0, 8)
        verify_gameplay_hud(game, "retry")
        tempo = verify_gameplay_tempo(game)

    # 3. Diamond Bonus pacing: music-03 (121 ticks) + effect-b-07 (> 120 ticks) before SFX_B_STOP
    with live_game(args, art, manifest, "flow-diamond") as game:
        game.tap_menu(MENU_ENTER)
        game.wait(lambda: game.value("ROUND_MODE") == ACTIVE, 700)
        # Keep the fixture in active play throughout the finite bonus cues.
        game.write("BEES", bytes(4 * game.run["BEE_BYTES"]))
        game.state(BEES_ALIVE=1, RESERVE_EGGS=0)
        grid = bytearray(195)
        for col, row, kind in ((4, 3, DIAMOND), (5, 3, DIAMOND), (6, 4, DIAMOND), (6, 2, ICE)):
            grid[row * 15 + col] = kind
        game.write("GRID", grid)
        game.write("PLAYER_X", bytes((96, 80)))
        game.state(PLAYER_DIR=UP, PLAYER_WALK=0, PLAYER_PUSH=0, BONUS_PAID=0)
        game.step(1, menu_keys=MENU_SPACE | MENU_UP)
        game.wait(lambda: game.value("BONUS_TICKS") > 0, 15)
        game.expect_cue(0, 3)  # music-03 (121 ticks)
        game.wait(lambda: game.value("BONUS_PHASE") == 1, 140)
        game.expect_cue(2, 23)  # effect-b-07 count-up starts AFTER music-03!
        t_cnt = game.count
        game.wait(lambda: game.value("BONUS_TICKS") == 0 and game.value("BONUS_PHASE") == 0, 420)
        cnt_frames = game.count - t_cnt
        require(cnt_frames >= 370, f"effect-b-07 cut short at {cnt_frames} frames")
        require(game.raw("AUDIO_SLOTS", 24)[16] == 0, "effect-b-08 did not clean SFX_B slot")

    # 4. All 6 Time-Bonus Tally bands + Round Clear (209 ticks) + All 8 Even-Act Intermissions (music-07 763 ticks)
    tally_bands = {}
    with live_game(args, art, manifest, "flow-tally-intermissions", psg_trap=True) as game:
        game.tap_menu(MENU_ENTER)
        game.wait(lambda: game.value("ROUND_MODE") == ACTIVE, 700)

        # Verify all 6 time-bonus bands directly
        for rticks, exp_award in ((1199, 5000), (1200, 2000), (1800, 1000), (2400, 500), (3000, 10), (3600, 0)):
            game.state(ROUND_MODE=ACTIVE, BEES_ALIVE=0, RESERVE_EGGS=0, ACT_NUMBER=1)
            game.write("BEES", bytes(4 * game.run["BEE_BYTES"]))
            game.score_setup(10000)
            game.write("ROUND_TICKS", rticks - 1, 2)
            game.step(1)
            require(game.value("ROUND_MODE") == CLEAR, "did not enter CLEAR")
            if rticks == 1199:
                game.expect_cue(0, 4)  # music-04
                t_clr = game.count
                game.wait(lambda: game.value("P6_SUBMODE") == SUB_TALLY and game.value("P6_LOAD_PHASE") == 0, 320)
                require(game.count - t_clr >= 209, "music-04 truncated < 209 frames")
            else:
                game.wait(lambda: game.value("P6_SUBMODE") == SUB_TALLY and game.value("P6_LOAD_PHASE") == 0, 320)
            game.wait(lambda: game.value("P6_TALLY_PAID") == 1, 5)
            require(game.score() == 10000 + exp_award, f"rticks={rticks}: expected {10000 + exp_award}, got {game.score()}")
            tally_bands[str(rticks)] = exp_award
            # Step until next act board hydrate completes
            game.wait(lambda: game.value("ROUND_MODE") == GENERATE, 540)
            game.write("AUDIO_SLOTS", bytes(24))
            game.write("ROUND_DELAY", 1)
            game.wait(lambda: game.value("ROUND_MODE") == REVEAL, 130)
            game.write("AUDIO_SLOTS", bytes(24))
            game.write("ROUND_DELAY", 1)
            game.wait(lambda: game.value("ROUND_MODE") == ACTIVE, 5)

        # Verify ALL 8 even-act intermissions (2, 4, 6, 8, 10, 12, 14, 16)
        intermissions = {}
        for act in (2, 4, 6, 8, 10, 12, 14, 16):
            game.state(ACT_NUMBER=act, ROUND_MODE=ACTIVE, BEES_ALIVE=0, RESERVE_EGGS=0)
            game.write("BEES", bytes(4 * game.run["BEE_BYTES"]))
            game.score_setup(20000)
            game.write("ROUND_TICKS", 500, 2)
            game.step(1)
            game.wait(lambda: game.value("P6_SUBMODE") == SUB_INTERMISSION and game.value("P6_LOAD_PHASE") == 0, 400)
            exp_pal = (ROOT / f"assets/coco/screens/intermission-act-{act}.pal").read_bytes()
            require(game.live_palette() == exp_pal, f"act {act} intermission palette mismatch")
            game.expect_cue(0, 7)  # music-07 (763 ticks)
            t_int = game.count
            # Step 60 frames during intermission to verify animated multi-actor frames cleanly flip A/B
            game.step(60)
            if act == 2:
                # Let Act 2 intermission finish music-07 naturally (~763 ticks) to verify non-truncation
                game.wait(lambda: game.value("ROUND_MODE") == GENERATE or game.value("P6_SUBMODE") == SUB_HYDRATE, 780)
                int_frames = game.count - t_int
                require(int_frames >= 760, f"act 2 intermission music-07 truncated at {int_frames} frames")
                intermissions[str(act)] = dict(frames=int_frames, palette_ok=True)
            else:
                intermissions[str(act)] = dict(frames=60, palette_ok=True)
            # Advance cleanly to next act ready for next loop iteration
            if game.value("P6_SUBMODE") == SUB_INTERMISSION:
                game.write("AUDIO_SLOTS", bytes(24))
            game.wait(lambda: game.value("ROUND_MODE") == GENERATE, 180)
            game.write("AUDIO_SLOTS", bytes(24))
            game.write("ROUND_DELAY", 1)
            game.wait(lambda: game.value("ROUND_MODE") == REVEAL, 130)
            game.write("AUDIO_SLOTS", bytes(24))
            game.write("ROUND_DELAY", 1)
            game.wait(lambda: game.value("ROUND_MODE") == ACTIVE, 5)

        # 5. Game Over -> closing reveal -> qualifying ranking and initials entry.
        recipe = manifest["assets"]["screens"]["attract-thanks"]
        thanks_palette, thanks_frame = decode_screen(payloads[recipe["page"]], recipe["address"],
                                                      recipe["recipe_bytes"])
        game.state(LIVES=1, ACT_NUMBER=3, ROUND_MODE=ACTIVE)
        game.score_setup(55000, hi=50000)
        game.raw("BEES", 10)
        px, py = game.raw("PLAYER_X", 2)
        game.remote.write(game.run["BEES"], bytes((px, py, 1, 0, 0, 0, 16, 0, 1, 0)))
        game.step(1)
        require(game.value("ROUND_MODE") == DEATH, "death not triggered")
        wait_game_over_thanks(game, thanks_palette)
        thanks_reveal = verify_thanks_reveal(game, thanks_frame)
        game.wait(lambda: game.value("P6_SUBMODE") == SUB_RANK_ENTRY and game.value("P6_LOAD_PHASE") == 0, 180)
        game.expect_cue(0, 9)  # music-09 (1,561 ticks)
        require(game.value("P6_RANK_IDX") == 0, f"score 55000 should rank #0, got {game.value('P6_RANK_IDX')}")
        require(game.score_hi() == 55000, f"SCORE_HI not synced to 55000, got {game.score_hi()}")
        # Enter custom initials 'B' 'C' 'D' (starts at A=10: +1='B', Space->col1, +2='C', Space->col2, +3='D', Enter)
        game.tap_menu(MENU_UP)       # A->B
        game.tap_menu(MENU_SPACE)    # move cursor 0->1
        game.tap_menu(MENU_UP)       # A->B
        game.tap_menu(MENU_UP)       # B->C
        game.tap_menu(MENU_SPACE)    # move cursor 1->2
        game.tap_menu(MENU_UP)       # A->B
        game.tap_menu(MENU_UP)       # B->C
        game.tap_menu(MENU_UP)       # C->D
        game.tap_menu(MENU_ENTER)    # confirm!
        require(game.value("P6_RANK_CONFIRMED") == 1, "ranking initials not confirmed")
        row0 = game.raw("P6_RANK_TABLE", 7)
        require(row0[0:3] == bytes.fromhex("055000") and row0[3] == 3 and list(row0[4:7]) == [11, 12, 13],
                f"updated rank row 0 mismatch: {row0.hex()}")
        # Step 65 frames and confirm music-09 stays playing until user exits or ends, then press Space to return to Title
        game.step(65)
        game.expect_cue(0, 9)
        game.tap_menu(MENU_SPACE)
        game.wait(lambda: game.value("P6_SUBMODE") == SUB_TITLE and game.value("P6_LOAD_PHASE") == 0, 120)
        require(game.score_hi() == 55000, "SCORE_HI did not persist back to Title")

        # A non-qualifying Game Over still shows the closing screen and skips initials.
        game.tap_menu(MENU_ENTER)
        game.wait(lambda: game.value("ROUND_MODE") == ACTIVE, 700)
        game.state(LIVES=1)
        px, py = game.raw("PLAYER_X", 2)
        game.remote.write(game.run["BEES"], bytes((px, py, 1, 0, 0, 0, 16, 0, 1, 0)))
        game.step()
        require(game.value("ROUND_MODE") == DEATH, "non-qualifying death did not trigger")
        wait_game_over_thanks(game, thanks_palette)
        game.wait(lambda: game.value("P6_SUBMODE") == SUB_RANK_VIEW and game.value("P6_LOAD_PHASE") == 0, 320)
        require(game.value("P6_RANK_IDX") == 0xFF and game.raw("P6_RANK_TABLE", 7) == row0,
                "closing a non-qualifying game changed the rank")

    return dict(
        tally_bands=tally_bands,
        gameplay_hud="both buffers at opening and retry",
        gameplay_tempo=tempo,
        intermissions=intermissions,
        thanks_after_game_over=thanks_reveal,
        thanks_before_qualifying_and_nonqualifying_ranking=True,
        rank_entry_verified=True,
        hi_score_persisted=55000,
    )


def verify_cycles(args, art, manifest):
    boot, run = symbols("bootstrap"), symbols("resident")
    peaks = {}

    # 1. Cold-screen sliced loading (Title -> Curtain)
    with live_game(args, art, manifest, "cyc-cold-slice") as game:
        game.wait(lambda: game.value("P6_NEXT_SUBMODE") == SUB_TITLE_ATTRACT and game.value("P6_LOAD_PHASE") == 1, 400)
        for _ in range(15):
            if game.value("P6_LOAD_PHASE") == 0:
                break
            game.step(1, trace=True)
    peaks["cold_slice"], _ = inspect_trace_cycles(game.log, boot, run)

    # 2. Board hydration sliced loading (Title -> Start -> Hydrate)
    with live_game(args, art, manifest, "cyc-hydrate") as game:
        game.tap_menu(MENU_ENTER)
        game.wait(lambda: game.value("P6_SUBMODE") == SUB_HYDRATE and game.value("P6_LOAD_PHASE") == 2, 120)
        for _ in range(45):
            if game.value("ROUND_MODE") == GENERATE:
                break
            game.step(1, trace=True)
    peaks["board_hydrate"], _ = inspect_trace_cycles(game.log, boot, run)

    # 3. Intermission multi-actor animation (Act 2: 6 marching penguins + music-07!)
    with live_game(args, art, manifest, "cyc-intermission") as game:
        game.tap_menu(MENU_ENTER)
        game.wait(lambda: game.value("ROUND_MODE") == ACTIVE, 700)
        game.state(ACT_NUMBER=2, BEES_ALIVE=0, RESERVE_EGGS=0, ROUND_MODE=ACTIVE)
        game.step(1)
        game.wait(lambda: game.value("P6_SUBMODE") == SUB_INTERMISSION and game.value("P6_LOAD_PHASE") == 0, 400)
        game.step(160)  # all 6 penguins active!
        for _ in range(4):
            game.step(1, trace=True)
    peaks["intermission_6_actors"], _ = inspect_trace_cycles(game.log, boot, run)

    with live_game(args, art, manifest, "cyc-curtain") as game:
        game.write("P6_TIMER", 359, 2)
        game.wait(lambda: game.value("P6_SUBMODE") == SUB_TITLE_ATTRACT and not game.value("P6_LOAD_PHASE"), 180)
        game.write("P6_TIMER", 957, 2)
        game.wait(lambda: game.value("P6_NEXT_SUBMODE") == SUB_CURTAIN and game.value("P6_LOAD_PHASE") == 4, 180)
        while game.value("P6_LOAD_PHASE"):
            game.step(trace=game.value("P6_LOAD_PHASE") == 4)
        for _ in range(16):
            game.step(trace=True)
    _, curtain_frames = inspect_trace_cycles(game.log, boot, run)
    require(len(curtain_frames) == 18, f"expected two curtain paint and 16 animation traces, got {len(curtain_frames)}")
    peaks["curtain_paint"] = max(curtain_frames[:2])
    peaks["curtain_animation"] = max(curtain_frames[2:])
    with live_game(args, art, manifest, "cyc-ranking-rows") as game:
        game.tap_menu(MENU_ENTER)
        game.wait(lambda: game.value('ROUND_MODE') == ACTIVE, 700)
        game.score_setup(999999)
        game.state(ROUND_MODE=OVER, ROUND_DELAY=0, ACT_NUMBER=16)
        game.wait(lambda: game.value('P6_SUBMODE') == SUB_THANKS and not game.value('P6_LOAD_PHASE'), 180)
        game.write('P6_TIMER', 239, 2)
        game.step(trace=True)
        for _ in range(180):
            if game.value('P6_SUBMODE') == SUB_RANK_ENTRY and not game.value('P6_LOAD_PHASE'):
                break
            game.step(trace=True)
        require(game.value('P6_SUBMODE') == SUB_RANK_ENTRY and not game.value('P6_LOAD_PHASE'),
                'sliced ranking rows did not finish')
        _, _, buffers = game.front_and_back_fb()
        verify_frame_guards(buffers, 'ranking rows')
    peaks['ranking_rows'], _ = inspect_trace_cycles(game.log, boot, run)
    peaks.update(verify_thanks_cycles(args, art, manifest, boot, run))
    peaks.update(verify_polish_cycles(args, art, manifest, boot, run))
    return dict(peaks=peaks, limit=ACTIVE_CPU_LIMIT, headroom={k: ACTIVE_CPU_LIMIT - v for k, v in peaks.items()})


def verify_thanks_cycles(args, art, manifest, boot, run):
    with live_game(args, art, manifest, "cyc-game-over-thanks") as game:
        game.tap_menu(MENU_ENTER)
        game.wait(lambda: game.value("ROUND_MODE") == ACTIVE, 700)
        game.state(ROUND_MODE=OVER, ROUND_DELAY=0)
        game.wait(lambda: game.value("P6_NEXT_SUBMODE") == SUB_THANKS and game.value("P6_LOAD_PHASE") == 4,
                  40)
        while game.value("P6_LOAD_PHASE"):
            game.step(trace=game.value("P6_LOAD_PHASE") == 4)
        second_line = game.sym("P6_THANKS_LENGTH_1") * 4 + 1
        # Exercise glyph draws on both buffers, no-draw frames and the first space.
        samples = {1, 2, 3, 4, 25, second_line, second_line + 1}
        for frame in range(1, max(samples) + 1):
            game.step(trace=frame in samples)
    _, thanks_frames = inspect_trace_cycles(game.log, boot, run)
    require(len(thanks_frames) == 2 + len(samples),
            f"expected two thanks paint and {len(samples)} reveal traces, got {len(thanks_frames)}")
    return dict(thanks_paint=max(thanks_frames[:2]), thanks_reveal=max(thanks_frames[2:]))


def verify_gameplay_cycles(args, art, manifest, payloads):
    from verify_phase4 import Game as LegacyGame, board, WALK
    peaks = {}
    positions = ((2, 1), (6, 2), (9, 8), (11, 9))
    for owner in (0, 1):
        with live_game(args, art, manifest, f"cyc-gameplay-integrated-{owner}") as game:
            require(game.remote.read(0xC000, len(payloads[0x3E])) == payloads[0x3E],
                    "integrated stress resident differs from cartridge")
            low = (BUILD / "pengo-low-module.bin").read_bytes()
            require(game.remote.read(0x0800, len(low)) == low,
                    "integrated stress low module differs from cartridge")
            game.tap_menu(MENU_ENTER)
            game.wait(lambda: game.value("P6_SUBMODE") == SUB_HYDRATE and game.value("P6_LOAD_PHASE") == 2, 130)
            game.state(GRID=board((10, 7, 10)), PLAYER_X=bytes((63, 48)), BEES_ALIVE=9, RESERVE_EGGS=1,
                       BEE_LIMIT=4, ACT_NUMBER=13, BEE_PERIOD=8, EXTRA_LIFE=1, P6_RETRY_FLAG=1)
            game.score_setup(99500)
            for slot, (col, row) in enumerate(positions):
                LegacyGame.bee(game, slot, col, row, phase=4, xpos=col * 16 + 1, ypos=row * 16)
            game.wait(lambda: not game.value("P6_LOAD_PHASE") and game.value("ROUND_MODE") == RETRY, 160)
            game.state(ROUND_MODE=ACTIVE, AUDIO_PENDING_MUSIC=0, AUDIO_PENDING_SFX_A=0, AUDIO_PENDING_SFX_B=0)
            game.write("AUDIO_SLOTS", bytes(24))
            game.step(2)
            if game.value("FB_BACK_ID") != owner:
                game.step()
            game.state(PLAYER_X=bytes((64, 48)), SLIDE_KIND=ICE, SLIDE_X=bytes((48, 64)), SLIDE_DIR=RIGHT,
                       WALL_SIDE=1, WALL_TICKS=21, WALL_STATE=bytes((0, 1, 0, 0)), BREAK_TICKS=1,
                       BREAK_KIND=EGG, BREAK_CELL=115, AUDIO_PENDING_MUSIC=8,
                       AUDIO_PENDING_SFX_A=1, AUDIO_PENDING_SFX_B=1)
            for slot, (col, row) in enumerate(positions):
                LegacyGame.bee(game, slot, col, row, phase=6, xpos=col * 16 + 1, ypos=row * 16)
            before = game.raw("BEES", 40)
            game.step(menu_keys=MENU_RIGHT, trace=True)
            after = game.raw("BEES", 40)
            require(game.score() == 100000 and game.raw("PLAYER_X", 2) == bytes((65, 48))
                    and game.raw("SLIDE_X", 2) == bytes((51, 64)) and game.value("WALL_TICKS") == 20
                    and all(after[slot * 10:slot * 10 + 2] != before[slot * 10:slot * 10 + 2]
                            and after[slot * 10] & 1 and after[slot * 10 + 2] == WALK for slot in range(4)),
                    "integrated fixture did not combine score carry, four bees, player, slide, wall and break")
            _, _, buffers = game.front_and_back_fb()
            verify_frame_guards(buffers, "integrated gameplay")
        records = trace_records(game.log)
        require(sum(code == "b7ff41" for _, code, _, _ in records) == 9,
                "integrated fixture did not emit all nine three-track PSG register bytes")
        peak, _ = inspect_trace_cycles(game.log, symbols("bootstrap"), game.run)
        peaks["AB"[owner]] = peak
    return dict(peaks=peaks, limit=ACTIVE_CPU_LIMIT, psg_writes_per_frame=9,
                workload="Four odd-X bees, moving Pengo/block, wall, egg break, score carry, three-track admission",
                missed_commits=0, post_handoff_ff40_writes=0)

def enter_demo_fixture(game, trace_paint=False):
    game.write("P6_TIMER", 359, 2)
    game.wait(lambda: game.value("P6_SUBMODE") == SUB_TITLE_ATTRACT and game.value("P6_LOAD_PHASE") == 0, 180)
    game.write("P6_TIMER", 957, 2)
    game.wait(lambda: game.value("P6_SUBMODE") == SUB_CURTAIN and game.value("P6_LOAD_PHASE") == 0, 180)
    game.write("P6_TIMER", 800, 2)
    if trace_paint:
        game.wait(lambda: game.value("P6_NEXT_SUBMODE") == SUB_DEMO and game.value("P6_LOAD_PHASE") == 4, 180)
        while game.value("P6_LOAD_PHASE"):
            game.step(trace=game.value("P6_LOAD_PHASE") == 4)
        return
    game.wait(lambda: game.value("P6_SUBMODE") == SUB_DEMO and game.value("P6_LOAD_PHASE") == 0, 180)


def verify_polish_cycles(args, art, manifest, boot, run):
    peaks = {}
    with live_game(args, art, manifest, "cyc-main-credit") as game:
        for _ in range(18):
            game.step(trace=True)
        game.tap_menu(MENU_DOWN)
        game.tap_menu(MENU_ENTER)
        game.wait(lambda: game.value("P6_SUBMODE") == SUB_OPTIONS and not game.value("P6_LOAD_PHASE"), 180)
        game.tap_menu(MENU_BREAK)
        for _ in range(80):
            game.step(trace=game.value("P6_LOAD_PHASE") in (4, 8))
            if game.value("P6_SUBMODE") == SUB_TITLE and not game.value("P6_LOAD_PHASE"):
                break
    peaks["main_credit_paint_push"], _ = inspect_trace_cycles(game.log, boot, run)
    with live_game(args, art, manifest, "cyc-animated-title") as game:
        game.write("P6_TIMER", 359, 2)
        game.wait(lambda: game.value("P6_SUBMODE") == SUB_TITLE_ATTRACT and not game.value("P6_LOAD_PHASE"), 180)
        for sample in (1, 2, 8, 9, 10, 128, 129, 130, 264, 266, 272, 274, 280, 282,
                       320, 321, 322, 328, 330, 456, 458, 464, 466, 472, 474, 552, 554):
            game.step(sample - 1 - game.value("P6_TIMER", 2))
            game.step(trace=True)
    peaks["title_choreography"], _ = inspect_trace_cycles(game.log, boot, run)
    with live_game(args, art, manifest, "cyc-native-demos") as game:
        enter_demo_fixture(game, trace_paint=True)
        for name in DEMO_SCREENS:
            screen = game.run["SCREEN_" + name.upper().replace("-", "_")]
            game.wait(lambda: game.value("P6_SCREEN_ID") == screen and not game.value("P6_LOAD_PHASE"), 180)
            from build_phase6_events import events
            root, _, _, first, last = read_scene(name)
            changes = events(root)
            heavy = sorted(changes, key=lambda event: len(json.loads(event['changes'])), reverse=True)[:8]
            samples = {1, 2, last - first + 1}
            samples.update(int(event['frame']) - first + 1 for event in heavy)
            while game.value('P6_TRACK_TIME', 2) < last - first + 1 or game.value('P6_EVENT_PENDING'):
                source = game.value('P6_TRACK_TIME', 2) + (not game.value('P6_EVENT_PENDING'))
                game.step(trace=source in samples)
    peaks["demo_native_actor_tile_slices"], _ = inspect_trace_cycles(game.log, boot, run)
    return peaks

def measure_arcade_tempo(args):
    """Read runtime music timing from the original Z80 driver in MAME 0.220."""
    probe = r'''
local machine = manager:machine()
local cpu = machine.devices[":maincpu"]
local ram = cpu.spaces.program
local frame = 0
local first_frame = nil
local late = LATE_PROBE
local function input(port, mask)
    for _, field in pairs(machine:ioport().ports[port].fields) do
        if field.mask == mask then return field end
    end
    error(port)
end
local coin, start = input(":IN0", 0x10), input(":IN1", 0x20)
if late then dofile(FLEE_PROBE) end

emu.register_frame_done(function()
    frame = frame + 1
    if not late then
        if frame == 4800 then coin:set_value(1) end
        if frame == 4803 then coin:set_value(0) end
        if frame == 4830 then start:set_value(1) end
        if frame == 4835 then start:set_value(0) end
    end
    local tempo = ram:read_u8(0x8cbb)
    local target = late and 3 or 6
    if tempo == target and (not late or frame > 5500) then
        local key = {}
        for slot = 0x8c60, 0x8c80, 0x10 do
            if ram:read_u8(slot) ~= 0x0f or ram:read_u8(slot + 1) ~= 8 then return end
            for offset = 2, 11 do
                -- The whole-song repeat count changes once per loop.
                if offset ~= 7 then key[#key + 1] = string.format("%02x", ram:read_u8(slot + offset)) end
            end
        end
        print(string.format("TEMPO %d %d %s", frame, tempo, table.concat(key)))
        if not first_frame then
            -- Freeze play after the live transition. The original IRQ and
            -- its cue state continue, independently of deaths and escapes.
            cpu.state.PC.value = 0x1866
            first_frame = frame
        end
    end
    if not late and frame == 7700 then machine:exit() end
end)
'''
    audio = json.loads((ROOT / "assets/arcade/audio/gmc-runtime-cues.json").read_text())
    cue = next(cue for cue in audio["cues"] if cue["label"] == "music-08")
    results = {}
    for mode, expected_register, expected_period in (
        ("opening", 6, 1152), ("flee", 3, 576),
    ):
        script = BUILD / f"phase6-arcade-tempo-{mode}.lua"
        script.write_text(probe.replace("LATE_PROBE", "true" if mode == "flee" else "false")
                          .replace("FLEE_PROBE", json.dumps(str(ROOT / "scripts/probe_final_bee.lua"))))
        with tempfile.TemporaryDirectory(dir=BUILD, prefix="phase6-arcade-") as settings:
            run = subprocess.run([
                args.mame, "pengo", "-rompath", str(args.mame_rompath), "-skip_gameinfo", "-nothrottle",
                "-video", "none", "-sound", "none", "-debug", "-debugger", "none", "-autoboot_delay", "0",
                "-autoboot_script", str(script), "-cfg_directory", settings, "-nvram_directory", settings,
                "-seconds_to_run", "140",
            ], capture_output=True, text=True, timeout=40, cwd=BUILD,
               env=dict(os.environ, SDL_AUDIODRIVER="dummy"))
        log = run.stdout + run.stderr
        script.with_suffix(".log").write_text(log)
        require(run.returncode == 0 and "[LUA ERROR]" not in log, f"arcade {mode} tempo probe failed")
        samples = [(int(frame), int(tempo), key) for frame, tempo, key in
                   re.findall(r"^TEMPO (\d+) (\d+) ([0-9a-f]+)$", run.stdout, re.M)]
        require(samples, f"arcade {mode} never activated all three music-08 slots")
        first_frame, register, _ = samples[0]
        require(register == expected_register and all(
            frame == first_frame + index and tempo == register
            for index, (frame, tempo, _) in enumerate(samples)), f"arcade {mode} sample discontinuity")
        keys = [key for _, _, key in samples]
        # Require a long match to distinguish a repeated phrase from the loop.
        window = 384
        matches = ((stride, index) for stride in range(1, len(keys) - window + 1)
                   for index in range(len(keys) - stride - window + 1)
                   if keys[index] == keys[index + stride]
                   and keys[index:index + window] == keys[index + stride:index + stride + window])
        period, seam = next(matches, (None, None))
        require(period == expected_period, f"arcade {mode} loop mismatch: {period=}")
        matched_frames = len(keys) - period - seam
        require(keys[seam:seam + matched_frames] == keys[seam + period:],
                f"arcade {mode} sequencer states diverged after the first repeat")
        results[mode] = dict(tempo_register=register, first_music_frame=first_frame,
                             reference_frame=first_frame + seam,
                             first_repeated_frame=first_frame + seam + period, arcade_loop_frames=period,
                             matching_frames=matched_frames)
    require(results["flee"]["arcade_loop_frames"] == cue["loop_period_ticks"] == cue["duration_ticks"],
            "runtime flee loop and isolated cue export disagree")
    return dict(driver="pengo set 1 rev c", register_address="8CBB", cue="music-08",
                arcade_frames_per_second="2000/33", coco_nominal_frames_per_second=60,
                isolated_capture_loop_ticks=cue["loop_period_ticks"],
                capture_setup="Natural start and Phase 4 wall-stun fixture; gameplay parked after each cue starts",
                **results)


def verify_mame(args, rom, manifest):
    """Verify MAME 0.220 $FF40/$FF44 boot, PIA1 Enter input, and PSG output."""
    boot, run = symbols("bootstrap"), symbols("resident")
    p6low = symbols("p6low")
    alias = platform.alias_fixture(boot, rom, phase=6)
    probe = BUILD / "phase6-mame-probe.lua"
    # Test canonical: observe BOOT_OK, drive real MAME keyboard input ports to start 1P game & emit music-00 PSG writes!
    probe.write_text(f"""
local machine = manager:machine()
local debug = machine:debugger()
local cpu = machine.devices[':maincpu']
local space = cpu.spaces['program']
local enter = machine:ioport().ports[':row6'].fields['ENTER']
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
    if stage == 0 and space:read_u8({run['BOOT_FLAG']}) == 0xa5 and space:read_u8({run['RUNTIME_READY']}) == 0xa5 and space:read_u16({run['FB_COMMIT_SEQ']}) >= 4 then
        print('PENGO6 BOOT ' .. bytes(0, 8) .. ' ' .. bytes(0xc000, 16) .. ' SUB=' .. space:read_u8({p6low['P6_SUBMODE']}))
        debug:command('wpset ff41,1,w,1,{{printf "PENGO6 PSG %02X",wpdata;g}}')
        enter:set_value(1)
        stage = 1
    elseif stage == 1 then
        frames = frames + 1
        if frames == 3 then
            enter:set_value(0)
        end
        if (frames >= 3 and space:read_u8({p6low['P6_SUBMODE']}) == {SUB_READY}) or frames >= 90 then
            print('PENGO6 AFTER SUB=' .. space:read_u8({p6low['P6_SUBMODE']}))
            local lines = debug.consolelog
            for index = 1, #lines do
                if lines[index]:match('^PENGO6 PSG [%x][%x]$') then print(lines[index]) end
            end
            stage = 2
            machine:exit()
        end
    elseif stage == 0 and space:read_u8({run['BOOT_FLAG']}) == 0 and space:read_u8({run['BOOT_ERROR']}) == 2 then
        print('PENGO6 HALT ' .. bytes(0, 8))
        stage = 2
        machine:exit()
    end
end, 'phase6')
""")
    results = {}
    for name, path in (("canonical", ROM), ("mirror", alias)):
        with tempfile.TemporaryDirectory(dir=BUILD, prefix="phase6-mame-") as config:
            process = subprocess.run([
                args.mame, "coco3", "-ext", "games_master", "-cart", str(path), "-ramsize", "512K",
                "-rompath", str(args.mame_rompath), "-skip_gameinfo", "-video", "none", "-sound", "none",
                "-nothrottle", "-debug", "-debugger", "none", "-autoboot_delay", "0",
                "-autoboot_script", str(probe), "-cfg_directory", config, "-nvram_directory", config,
                # Cold boot reconstructs the track sprites before the menu starts.
                "-seconds_to_run", "20",
            ], capture_output=True, text=True, timeout=45, cwd=BUILD,
                env=dict(os.environ, SDL_AUDIODRIVER="dummy"))
        log = BUILD / f"phase6-mame-{name}.log"
        output = process.stdout + process.stderr
        log.write_text(output)
        require(process.returncode == 0 and "[LUA ERROR]" not in output, f"MAME {name} failed: {log}")
        if name == "canonical":
            prefix = rom_payloads(rom,manifest)[0x3E][:16].hex()
            require(f"PENGO6 BOOT {boot_proof(boot).hex()} {prefix} SUB=0" in output,
                    f"MAME live boot or Title submode mismatch: {log}")
            require(f"PENGO6 AFTER SUB={SUB_READY}" in output,
                    f"MAME real PIA1 ENTER key did not transition Title -> Player Ready: {output}")
            writes = [int(v, 16) for v in re.findall(r"^PENGO6 PSG ([\da-f]{2})$", output, re.M | re.I)]
            require(len(writes) >= 3, f"MAME did not capture music-00 PSG writes on ENTER: {writes}")
            results[name] = dict(port="FF40", boot_proof=boot_proof(boot).hex(), pia_enter_submode=SUB_READY,
                                 observed_psg_writes=writes)
        else:
            require(re.search(r"^PENGO6 HALT 0000[\da-f]{8}0200$", output, re.M | re.I),
                    f"MAME $FF44 mirror did not fail cleanly: {log}")
            results[name] = dict(port="FF44", boot_error=2)
    return results


def run_regressions(args):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    subprocess.run(["bash", "scripts/build.sh", "verify-phase5", "--xroar", args.xroar,
                    "--mame", args.mame, "--mame-rompath", str(args.mame_rompath)],
                   cwd=ROOT, env=env, check=True)
    phase5 = json.loads((BUILD / "phase5/phase5-verification.json").read_text())
    require(phase5["status"] == "pass", "verify-phase5 failed")
    subprocess.run(["python3", "scripts/verify_assets.py"], cwd=ROOT, env=env, check=True)
    subprocess.run(["python3", "scripts/verify_coco_screens.py"], cwd=ROOT, env=env, check=True)
    subprocess.run(["python3", "scripts/smoke_tester.py"], cwd=ROOT, env=env, check=True)
    return dict(verify_phase5="pass", verify_assets="pass", verify_coco_screens="pass",
                smoke_tester="pass", **phase5["regressions"])


def stage2_reference_actor_frame(terrain, expected, root, palette):
    frame = bytearray(terrain)
    for x, y, gid, fx, fy in expected:
        if not gid:
            continue
        for row, scan in enumerate(sprite_pixels(root, palette, (gid, fx, fy))):
            if y + row >= 224:
                break
            for col, color in enumerate(scan):
                if color:
                    offset = (y + row) * 160 + (x + col) // 2
                    shift = 0 if (x + col) & 1 else 4
                    frame[offset] = (frame[offset] & ~(15 << shift)) | (color << shift)
    return frame


def verify_stage2_scene(game, art, manifest, payloads, name):
    from build_phase6_events import events, cell_address, tile_pixels
    root, palette, tracks, first, last = read_scene(name)
    scene = manifest['phase6_tracks'][name]
    expanded = list(zip(*(list(expand_track(t, first, last)) for t in tracks)))
    recipe = manifest['assets']['screens'][name]
    _, terrain = decode_screen(payloads[recipe['page']], recipe['address'], recipe['recipe_bytes'])
    terrain = bytearray(terrain)
    source_events = events(root) if name.startswith('attract-demo-') else []
    event_index = 0
    samples = {0, len(expanded)-1, *range(0,len(expanded),64)}
    samples.update(int(event['frame'])-first for event in source_events
                   if event['flash_observation'] != '{}')
    complexity = [sum(bool(state[2]) for state in frame) for frame in expanded]
    samples.update(sorted(range(len(expanded)), key=complexity.__getitem__, reverse=True)[:12])
    peak = holds = 0
    logo = [0,0]
    title_frame = screen_tiles(name, palette)[2] if name == 'attract-title' else None
    game.remote.point(game.run['game_active_start'])
    for index, expected in enumerate(expanded):
        elapsed = 0
        while True:
            bound = game.step(measure=True, trace=(index in (0,len(expanded)-1) or
                              name == 'attract-title' and 426 <= index <= 434) and elapsed==0)
            peak = max(peak,bound)
            require(bound <= ACTIVE_CPU_LIMIT, f'{name} source {first+index}: {bound} active cycles')
            elapsed += 1
            require(elapsed < 90, f'{name}: bounded event work did not finish')
            if not game.value('P6_EVENT_PENDING'):
                break
        holds += elapsed-1
        require(game.value('P6_TRACK_TIME',2) == index+1, f'{name}: source clock skipped {index}')
        states = game.raw('P6_TRACK_STATE',90)
        actual = []
        for slot in range(6):
            state = states[slot*15+6:slot*15+10]
            if state[3]:
                pose = scene['sprites'][state[3]-1]
                actual.append((int.from_bytes(state[:2],'big'),state[2],pose['gid'],pose['flip_x'],pose['flip_y']))
            else:
                actual.append((0,0,0,0,0))
        require(tuple(actual)==expected, f'{name}: TMX actor tuple differs at {first+index}')
        while event_index < len(source_events) and int(source_events[event_index]['frame']) <= first+index:
            event = source_events[event_index]
            for change in json.loads(event['changes']):
                tile = tile_pixels(change[5],tuple(palette))
                offset = cell_address(change)-0x2000
                for row in range(8):
                    terrain[offset+row*160:offset+row*160+4] = tile[row*4:row*4+4]
            event_index += 1
        front = game.value('FB_BACK_ID')^1
        if name == 'attract-title' and first+index>=1077:
            target=max(0,min(18,(expected[0][0]-88)//8)) if expected[0][2] else 0
            if target>logo[front]:
                logo[front]+=1
        if index in samples:
            background = bytearray(terrain)
            if name=='attract-title':
                for col in range(11,11+logo[front]):
                    for row in range(16,80):
                        offset=row*160+col*4
                        background[offset:offset+4]=title_frame[offset:offset+4]
            if name=='attract-menu':
                paint_expected_text(background,art,12,16,'1ST START',2)
                paint_expected_text(background,art,15,16,'OPTIONS',4)
                paint_expected_text(background,art,18,16,'CREDITS',4)
                paint_expected_text(background,art,12,24,' ',4)
                paint_expected_text(background,art,13,24,' ',4)
                down=expected[4][2]==66955
                paint_expected_text(background,art,13 if down else 12,24,'T',2)
            reference=stage2_reference_actor_frame(background,expected,root,palette)
            front,_,buffers=game.front_and_back_fb()
            verify_frame_guards(buffers,name)
            actual_frame=buffers[front][:36000]
            mismatch=next((i for i,(a,b) in enumerate(zip(actual_frame,reference))if a!=b),None)
            require(mismatch is None,f'{name} source {first+index}: framebuffer differs at {mismatch}')
        if name=='attract-curtain':
            from build_phase6_tracks import properties
            cycle=json.loads(properties(root)['northern_lights_palette_cycle'])
            step=next(e for e in reversed(cycle['steps'])if e['frame']<=first+index)
            colors=list(palette)
            for slot,value in zip((2,3,1),step['gime_rgb_codes'][1:]):colors[slot]=value
            colors[4]=step['gime_rgb_codes'][2]
            require(game.live_palette()==bytes(colors),f'aurora palette differs at {first+index}')
    game.remote.point(game.run['game_active_start'],False)
    require(event_index==len(source_events),name+': demo event stream incomplete')
    print(f'{name}: {len(expanded)} source frames, {holds} held video frames, peak {peak}',flush=True)
    return dict(source_frames=len(expanded),live_actor_frames=len(expanded),full_pixel_samples=len(samples),
                block_event_frames=len(source_events),held_video_frames=holds,peak_cycle_upper_bound=peak,
                missed_commits=0)


def verify_attract_key_returns(game):
    screens = (
        (SUB_TITLE_ATTRACT, 'SCREEN_ATTRACT_TITLE', 359),
        (SUB_CURTAIN, 'SCREEN_ATTRACT_CURTAIN', 957),
        (SUB_DEMO, 'SCREEN_ATTRACT_DEMO_HORIZ', 800),
        (SUB_DEMO, 'SCREEN_ATTRACT_DEMO_VERT', 2767),
        (SUB_RANK_VIEW, 'SCREEN_HIGHSCORE_ENTRY', 3266),
    )
    w_key = bytes((0, 0, 0, 0, 0, 0, 0, 1 << 2))
    for end in range(1, len(screens) + 1):
        for mode, screen, timer in screens[:end]:
            game.write('P6_TIMER', timer, 2)
            game.wait(lambda: game.value('P6_SUBMODE') == mode and not game.value('P6_LOAD_PHASE')
                      and game.value('P6_SCREEN_ID') == game.run[screen], 500)
        # Bit 7 selects INPUT_OVERRIDE, so it cannot also inject the ANY key.
        game.step(menu_keys=None, key_rows=w_key)
        require(game.value('P6_MENU_EDGE') == 0x80, f'{screen}: W did not produce an ANY edge')
        require(game.value('P6_LOAD_PHASE') and game.value('P6_NEXT_SUBMODE') == SUB_TITLE,
                f'{screen}: W did not request the attract menu')
        game.wait(lambda: game.value('P6_SUBMODE') == SUB_TITLE and not game.value('P6_LOAD_PHASE'), 500)


def verify_attract(args, art, manifest, payloads):
    results={}
    with live_game(args,art,manifest,'stage2-attract') as game:
        # Cold sound routing writes PIA_CRA after all-RAM handoff, before the frame loop.
        game.remote.point(game.run['PIA_CRA'], kind=2)
        for page in (0x0B,0x20,0x32,0x33):
            game.remote.write(0xFFA7,bytes((page,)))
            require(game.remote.read(0xE000,len(payloads[page]))==payloads[page],f'page {page:02X} identity')
        for page,record in manifest['phase6_track_sprite_pages'].items():
            game.remote.write(0xFFA7,bytes((int(page,16),)))
            require(sha256(game.remote.read(0xE000,record['bytes']))==record['sha256'],f'sprite page {page} identity')
        game.remote.write(0xFFA7,b'\x3F')
        require(game.remote.read(0xC000, len(payloads[0x3E])) == payloads[0x3E], 'resident identity')
        low = (BUILD / 'pengo-low-module.bin').read_bytes()
        require(game.remote.read(0x0800, len(low)) == low, 'low-module identity')
        fixed = (BUILD / 'pengo-p6low.bin').read_bytes()
        code = game.sym('p6_frame_step_impl') - 0x1900
        require(game.remote.read(0x1900, 21) == fixed[:21] and
                game.remote.read(0x1900 + code, len(fixed) - code) == fixed[code:], 'presentation bridge identity')
        require(game.value('P6_SCREEN_ID')==game.run['SCREEN_ATTRACT_MENU'],'boot did not enter attract-menu')
        for name in ('attract-menu', 'attract-title', 'attract-curtain', *DEMO_SCREENS):
            screen=game.run['SCREEN_'+name.upper().replace('-','_')]
            game.wait(lambda:game.value('P6_SCREEN_ID')==screen and not game.value('P6_LOAD_PHASE'),500)
            results[name]=verify_stage2_scene(game,art,manifest,payloads,name)
            if name=='attract-menu':game.write('P6_TIMER',359,2)
        game.wait(lambda: game.value('P6_SUBMODE') == SUB_RANK_VIEW and not game.value('P6_LOAD_PHASE'), 180)
        game.wait(lambda: game.value('P6_SUBMODE') == SUB_TITLE and not game.value('P6_LOAD_PHASE'), 500)
        # Real navigation includes the new Credits item and clean return.
        game.tap_menu(MENU_DOWN);game.tap_menu(MENU_DOWN);game.tap_menu(MENU_ENTER)
        game.wait(lambda: game.value('P6_SUBMODE') == SUB_CREDITS and not game.value('P6_LOAD_PHASE'), 180)
        game.tap_menu(MENU_ENTER)
        game.wait(lambda: game.value('P6_SUBMODE') == SUB_TITLE and not game.value('P6_LOAD_PHASE'), 180)
        verify_attract_key_returns(game)
    peak,_=inspect_trace_cycles(game.log,game.boot,game.run)
    return dict(boot_submode='attract-menu',scenes=results,credits_navigation=True,any_key_return=True,
                sampled_peak_cycles=peak,post_handoff_ff40_writes=0,frame_loop_ff01_writes=0,
                timing='Each TMX source frame is published intact; heavy demo tile updates hold FRONT across bounded work slices')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--xroar", default="xroar")
    parser.add_argument("--mame", default="mame")
    parser.add_argument("--mame-rompath", type=Path, default=Path.home() / "mame/roms")
    cases = ('offline', 'attract', 'options', 'flow', 'tracks', 'cycles', 'gameplay-cycles', 'mame', 'regressions')
    parser.add_argument('--case', choices=cases)
    parser.add_argument("--collect-cases", action="store_true")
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
        if args.collect_cases:
            require(args.case is None, "--collect-cases cannot be combined with --case")
            for case in cases:
                saved = json.loads((BUILD / f"phase6-{case}-verification.json").read_text())
                require(saved["status"] == "case-pass", f"{case} evidence does not pass")
                require(saved["rom_sha256"] == result["rom_sha256"],
                        f"{case} evidence does not match the current ROM")
                if case == "regressions":
                    fixtures = {}
                    for phase in range(1, 6):
                        folder = BUILD / f"phase{phase}"
                        evidence = json.loads((folder / f"phase{phase}-verification.json").read_text())
                        fingerprint = sha256((folder / "pengo.rom").read_bytes())
                        require(evidence["status"] == "pass" and evidence["rom_sha256"] == fingerprint,
                                f"legacy Phase {phase} evidence does not match its isolated fixture")
                        fixtures[f"phase{phase}"] = fingerprint
                    audio = json.loads((BUILD / "gmc-audio/verification.json").read_text())
                    fingerprint = sha256((BUILD / "gmc-audio/fixture.rom").read_bytes())
                    require(audio["status"] == "pass" and audio["capacity"]["rom_sha256"] == fingerprint,
                            "legacy audio evidence does not match its isolated fixture")
                    result["legacy_fixture_hashes"] = dict(fixtures, gmc_audio=fingerprint)
                    result["legacy_phase6_launch_sha256"] = saved["rom_sha256"]
                result.update({key: value for key, value in saved.items()
                               if key not in ("status", "rom_sha256", "base_commit")})
            result["verification_mode"] = "Phase 6 cases matched to current ROM; legacy cases matched to isolated fixture hashes"
            result["physical_coco3"] = "Unverified: boot, video, keyboard and listening"
            result["status"] = "pass"
            print("PASS: current Phase 6 ROM and hash-matched isolated legacy fixtures", flush=True)
            return
        if args.case in (None, "offline"):
            result["capacity"] = verify_offline(rom, manifest)
            print("PASS: offline Phase 6 budgets, hashes, sparse sprites, negative guards", flush=True)
        if args.case in (None, "attract"):
            result["attract"] = verify_attract(args, art, manifest, payloads)
            print("PASS: native attract scenes, Credits and matrix key returns, live payload identity", flush=True)
        if args.case in (None, "options"):
            result["options"] = verify_options_and_keybinds(args, art, manifest)
            result["rules"] = verify_extra_life_and_keybind_gameplay(args, art, manifest)
            print("PASS: Options/Keybinds menus, Difficulty formula, Extra Life 30k/50k", flush=True)
        if args.case in (None, "flow"):
            result["flow"] = verify_complete_flow_and_pacing(args, art, manifest, payloads)
            print("PASS: Start, Ready, Death, Retry, Diamond, Tally, 8 Intermissions, Game Over reveal and Ranking",
                  flush=True)
        if args.case in (None, 'tracks'):
            result['native_tracks'] = verify_native_tracks(args, art, manifest)
            print('PASS: native act-end tracks, palette, full highlight, sprite pages and every frame cycle bound', flush=True)
        if args.case in (None, "cycles"):
            result["cycles"] = verify_cycles(args, art, manifest)
            print(f"PASS: Phase 6 cycles <= 27000: {result['cycles']['peaks']}", flush=True)
        if args.case in (None, "gameplay-cycles"):
            result["gameplay_cycles"] = verify_gameplay_cycles(args, art, manifest, payloads)
            print(f"PASS: integrated gameplay cycles <= 27000: {result['gameplay_cycles']['peaks']}", flush=True)
        if args.case in (None, "mame"):
            result["xroar"] = subprocess.check_output([args.xroar, "--version"], text=True).splitlines()[0]
            result["mame"] = subprocess.check_output([args.mame, "-version"], text=True).splitlines()[0]
            require(result["xroar"].startswith("XRoar 1.10") and result["mame"].startswith("0.220 "), "emulator version")
            result["mame_gmc"] = verify_mame(args, rom, manifest)
            print("PASS: MAME 0.220 $FF40/$FF44 + live PIA1 ENTER key + music-00 PSG writes", flush=True)
            result["arcade_tempo"] = measure_arcade_tempo(args)
            print("PASS: MAME 0.220 arcade opening/flee tempo observations", flush=True)
        if args.case in (None, "regressions"):
            result["regressions"] = run_regressions(args)
            print("PASS: all legacy Phase 1-5, audio, asset, coco-screen, smoke regressions", flush=True)
        require(ROM.read_bytes() == rom, 'ROM changed during verification')
        result["status"] = "pass" if args.case is None else "case-pass"
    except (AssertionError, OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        result["error"] = str(error)
        raise SystemExit(f"Phase 6 verification failed: {error}") from error
    finally:
        out = RECEIPT if args.case is None else BUILD / f"phase6-{args.case}-verification.json"
        out.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
