#!/usr/bin/env python3
"""Verify the live Phase 4 cartridge, not a host simulation of its state machine."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from build_gmc import BANK_BYTES, BUILD, ROOT, sha256
import verify_phase1 as platform
from verify_phase1 import expected_map, pages, read_state, require, symbols, trace_records
import verify_phase2
from verify_phase2 import ACTIVE_CPU_LIMIT, rom_payloads
from verify_phase3 import Art, DIAMOND, EGG, ICE, UP, DOWN, LEFT, RIGHT, PUSH, trace_options

BUILD = BUILD / "phase4"
ROM = BUILD / "pengo.rom"
RECEIPT = BUILD / "phase4-verification.json"
BOOT_OK = platform.BOOT_OK[:-1] + bytes((8,))
TOTALS = (6, 6, 8, 8, 8, 8, 8, 10, 10, 10, 10, 12, 12, 12, 12, 12)
BODY = bytes.fromhex("12 24 36 3d 34 37 19 30") * 2
EMPTY, WALK, HATCH, DIG, STUN, SQUASH, CARRY, FLEE, SHRINK = range(9)
ACTIVE, REVEAL, DEATH, CLEAR, REFRESH, OVER, RETRY, GENERATE = range(8)


def arcade_flee(binary, rompath):
    with tempfile.TemporaryDirectory(dir=BUILD, prefix="phase4-arcade-") as settings:
        result = subprocess.run([
            binary, "pengo", "-rompath", str(rompath), "-video", "none", "-sound", "none",
            "-skip_gameinfo", "-nothrottle", "-debug", "-debugger", "none", "-autoboot_delay", "0",
            "-autoboot_script", str(ROOT / "scripts/probe_final_bee.lua"), "-cfg_directory", settings,
            "-nvram_directory", settings, "-seconds_to_run", "140",
        ], capture_output=True, text=True, timeout=40, cwd=BUILD,
           env=dict(os.environ, SDL_AUDIODRIVER="dummy"))
    (BUILD / "phase4-arcade-flee.log").write_text(result.stdout + result.stderr)
    require(result.returncode == 0 and "[LUA ERROR]" not in result.stdout + result.stderr,
            "arcade flee probe did not complete")
    events = [(int(frame), int(pc, 16), int(clock, 16)) for frame, pc, clock in
              re.findall(r"^(\d+) FLEE ([0-9A-F]+) ([0-9A-F]+) ", result.stdout, re.M)]

    def first(pc):
        return next(((frame, clock) for frame, address, clock in events if address == pc), (None, None))

    kill, kill_clock = first(0x3AAB)
    flee, flee_clock = first(0x340A)
    shrink, _ = first(0x34F3)
    escape, _ = first(0x3D66)
    require((kill, flee, shrink, escape) == (5617, 6608, 6870, 6992)
            and (kill_clock, flee_clock) == (0x00EE, 0x04CD), "arcade kill/flee timestamps changed")
    require(all(first(pc)[0] is not None for pc in (0x33E6, 0x3403, 0x348C, 0x3D2C)),
            "arcade alignment and shrink dispatch not observed")
    return dict(kill_frame=kill, flee_frame=flee, shrink_frame=shrink, escape_frame=escape,
                kill_to_flee=flee - kill, travel_frames=shrink - flee, shrink_frames=escape - shrink,
                kill_clock=kill_clock, flee_clock=flee_clock, threshold_clock=768,
                fixture="One setup write group at frame 5400; original Z80 performs wall stun and squash from inputs")


def board(*blocks):
    result = bytearray(195)
    for col, row, kind in blocks:
        result[row * 15 + col] = kind
    return result


class Game:
    def __init__(self, remote, run, art, manifest):
        self.remote, self.run, self.art = remote, run, art
        self.glyphs = [art.glyphs[name] for name in manifest["assets"]["glyphs"]]
        self.sprites = [art.sprites[name] for name in manifest["assets"]["sprites"]]
        self.count = 0
        self.compared = 0
        self.owners = []

    def raw(self, name, size):
        return self.remote.read(self.run[name], size)

    def value(self, name, size=1):
        return int.from_bytes(self.raw(name, size), "big")

    def write(self, name, value, size=1):
        self.remote.write(self.run[name], value.to_bytes(size, "big") if isinstance(value, int) else bytes(value))

    def bees(self):
        raw = self.raw("BEES", self.run["BEE_BYTES"] * 4)
        return [raw[index:index + self.run["BEE_BYTES"]] for index in range(0, len(raw), self.run["BEE_BYTES"])]

    def bee(self, slot, col, row, mode=WALK, direction=RIGHT, intent=0, ticks=0, phase=3, aligned=True,
            xpos=None, ypos=None):
        if xpos is None:
            xpos = col * 16 + (0 if aligned else 1)
        if ypos is None:
            ypos = row * 16
        art = {WALK: 16 + direction * 2, STUN: 52, DIG: 24 + direction * 2, CARRY: 40,
               FLEE: 16 + direction * 2}[mode]
        if mode == DIG:
            phase = 0
        raw = bytes((xpos, ypos, mode, direction, ticks, phase, art, intent, WALK, row * 15 + col + 1))
        self.remote.write(self.run["BEES"] + self.run["BEE_BYTES"] * slot, raw)

    def state(self, **values):
        for name, value in values.items():
            self.write(name, value)

    def score(self):
        return int(self.raw("SCORE_1P", 3).hex())

    def score_setup(self, score):
        for name, row in (("SCORE_1P", 3), ("SCORE_HI", 7)):
            self.write(name, bytes.fromhex(f"{score:06d}"))
            digits = bytes(value for digit in f"{score:06d}" for value in (int(digit), 3))
            self.remote.write(self.run["HUD"] + row * 14, digits)

    def step(self, frames=1, keys=0, compare=False, trace=False):
        require(frames == 1 or not trace, "trace one frame at a time")
        self.write("INPUT_OVERRIDE", 0 if keys is None else 0x80 | keys)
        for _ in range(frames):
            if trace:
                self.owners.append("AB"[self.count % 2 ^ 1])
                require(self.remote.monitor("trace 1") == "OK", "trace enable failed")
            self.remote.stop_at(self.run["phase4_loop"])
            self.count += 1
            if trace:
                require(self.remote.monitor("trace 0") == "OK", "trace disable failed")
            if compare:
                self.pixels(self.count % 2)
        state = read_state(self.remote, self.run)
        require(state["FRAMES"] == state["FB_COMMIT_SEQ"] == state["FB_SIM_SEQ"] == self.count
                and state["FB_BACK_ID"] == 1 ^ (self.count % 2) and not state["FB_MISSED_COMMITS"]
                and not state["RUNTIME_ERROR"] and not state["FB_RENDER_PENDING"], f"frame handshake: {state}")

    def wait(self, predicate, frames):
        for _ in range(frames):
            if predicate():
                return
            self.step()
        require(predicate(), f"timeout at frame {self.count}, mode {self.value('ROUND_MODE')}")

    def pixels(self, owner):
        game = self.run
        art = self.art
        frame = bytearray(320 * 225)

        def tile(xpos, ypos, width, height, pixels, transparent=False):
            for row in range(height):
                start = (ypos + row) * 320 + xpos
                source = pixels[row * width:(row + 1) * width]
                frame[start:start + width] = (bytes(new or old for new, old in
                                                        zip(source, frame[start:start + width]))
                                              if transparent else source)

        reveal = self.value("REVEAL_VISIBLE")
        flash = self.value("BONUS_TICKS") & 8
        for index, kind in enumerate(self.raw("GRID", 195)):
            if kind == EGG and not reveal:
                kind = ICE
            if kind == DIAMOND and flash:
                kind += 1
            tile(16 + index % 15 * 16, 8 + index // 15 * 16, 16, 16, art.blocks[art.block_names[kind]])
        variants = ("", "_shaken", "_shaken_reverse")
        for side, phase in enumerate(self.raw("WALL_STATE", 4)):
            if side < 2:
                for row in range(13):
                    tile((8, 256)[side], 8 + row * 16, *art.walls["vertical" + variants[phase]])
            else:
                for col in range(15):
                    tile(16 + col * 16, (0, 216)[side - 2], *art.walls["horizontal" + variants[phase]])
        for xpos, ypos in ((8, 0), (256, 0), (8, 216), (256, 216)):
            tile(xpos, ypos, *art.walls["corner"])
        hud = self.raw("HUD", game["HUD_SIZE"] * 2)
        for index in range(game["HUD_SIZE"]):
            glyph, color = hud[index * 2:index * 2 + 2]
            tile(264 + index % 7 * 8, index // 7 * 8, 8, 8, bytes(color * bit for bit in self.glyphs[glyph]))
        for xpos, ypos, mode, _, _, _, sprite, *_ in self.bees():
            if mode not in (EMPTY, CARRY):
                tile(16 + xpos, 8 + ypos, 16, 16, self.sprites[sprite], True)
        slide = self.value("SLIDE_KIND")
        if slide:
            xpos, ypos = self.raw("SLIDE_X", 2)
            tile(16 + xpos, 8 + ypos, 16, 16, art.blocks["diamond" if slide == DIAMOND else "ice"])
        mode = self.value("ROUND_MODE")
        if mode not in (OVER, GENERATE, REFRESH):
            xpos, ypos = self.raw("PLAYER_X", 2)
            direction = self.value("PLAYER_DIR")
            timer = self.value("ROUND_DELAY")
            if mode in (CLEAR, DEATH):
                sprite = (48 + ((timer // 8) % 2)) if mode == DEATH else (50 + ((timer // 4) % 2))
            else:
                push = self.value("PLAYER_PUSH")
                sprite = (8 if push else 0) + direction * 2 + ((push or self.value("PLAYER_WALK")) // 4) % 2
            tile(16 + xpos, 8 + ypos, 16, 16, self.sprites[sprite], True)
        if self.value("POPUP_TICKS") and not self.value("POPUP_DELAY"):
            index = self.value("POPUP_CELL")
            tile(16 + index % 15 * 16, 8 + index // 15 * 16, 16, 16,
                 self.sprites[self.value("POPUP_SPRITE")], True)
        expected = bytes(hi * 16 + lo for hi, lo in zip(frame[::2], frame[1::2]))
        back = self.value("FB_BACK_ID")
        require(pages(self.remote) == expected_map(back, 0x3F), "unexpected MMU state")
        try:
            base = 0x28 if owner == 0 else 0x2D
            self.remote.write(0xFFA1, bytes(range(base, base + 5)))
            actual = self.remote.read(0x2000, 36016)
        finally:
            self.remote.write(0xFFA1, bytes(expected_map(back, 0x3F)[1:6]))
        require(actual[-176:-16] == bytes(160) and actual[-16:] == bytes(range(0xA0 + owner * 16,
                                                                                0xB0 + owner * 16)),
                f"owner {owner}: black row or guard changed")
        if actual[:-16] != expected:
            diff = next(i for i, pair in enumerate(zip(actual[:-16], expected)) if pair[0] != pair[1])
            (BUILD / "phase4-actual.4bpp").write_bytes(actual[:-16])
            (BUILD / "phase4-expected.4bpp").write_bytes(expected)
            raise RuntimeError(f"owner {owner}, frame {self.count}: pixel mismatch at {diff // 160}, {diff % 160 * 2}")
        self.compared += 1


@contextmanager
def scene(args, art, manifest, name, setup=None):
    boot, run = symbols("bootstrap"), symbols("resident")
    with platform.xroar(args.xroar, ROM, name, trace_options(boot), phase=4) as (remote, log):
        game = Game(remote, run, art, manifest)
        loop = run["phase4_loop"]
        halt = boot["LOADER_RAM"] + boot["boot_halt"] - boot["loader_start"]
        for address in (halt, run["runtime_fault_halt"], loop):
            remote.point(address)
        if setup:
            remote.point(run["game_actors"])
            remote.stop_at(run["game_actors"])
            setup(game)
            remote.point(run["game_actors"], False)
        remote.stop_at(loop)
        require(remote.read(0, 8) == BOOT_OK, "XRoar boot proof")
        low = (BUILD / "pengo-low-module.bin").read_bytes()
        resident = (BUILD / "pengo-resident.bin").read_bytes()
        require(remote.read(run["low_module_start"], len(low)) == low and remote.read(0xC000, len(resident)) == resident,
                "live low module or resident differs from assembled ROM bytes")
        remote.point(0xFF40, kind=2)
        yield game
    game.timing = timing(log, boot, run, game.owners)


def timing(log, boot, run, owners):
    records = trace_records(log)
    handoff = boot["LOADER_RAM"] + boot["boot_allram"] - boot["loader_start"]
    at = next((i for i, (pc, opcode, _, _) in enumerate(records) if pc == handoff and opcode == "b7ffdf"), None)
    banks = [i for i, (_, opcode, _, _) in enumerate(records) if opcode == "b7ff40"]
    require(at is not None and len(banks) == 11 and all(i < at for i in banks), "GMC boot bank trace")
    nops = [ticks for pc, opcode, _, ticks in records
            if run["calibration_start"] < pc < run["calibration_end"] and opcode == "12"]
    require(nops == [16] * (3 * len(owners)), "two-cycle NOP calibration changed")
    samples, ticks = [], None
    for pc, _, _, elapsed in records:
        if pc == run["game_active_start"]:
            require(ticks is None, "overlapping traces")
            ticks = 0
        if ticks is not None:
            require(pc != run["vbord_irq"], "Vbord interrupted active work")
            ticks += elapsed
            if pc == run["frame_render_end"]:
                require(ticks % 8 == 0, "non-integral fast cycles")
                samples.append(dict(owner=owners[len(samples)], event_ticks=ticks, cycles=ticks // 8))
                ticks = None
    require(len(samples) == len(owners) and ticks is None, "missing active timing samples")
    return samples


def fixture(game, player, grid, total=6, reserve=0, slots=1):
    game.state(GRID=grid, PLAYER_X=bytes(player), BEES_ALIVE=total, RESERVE_EGGS=reserve,
               BEE_LIMIT=slots, ROUND_MODE=ACTIVE, REVEAL_TICKS=0, ROUND_DELAY=0)


def opening(args, art, manifest):
    with scene(args, art, manifest, "natural") as game:
        game.pixels(0)
        game.pixels(1)
        game.step(compare=True, keys=None)
        require(game.value("REVEAL_VISIBLE") == 1 and game.raw("GRID", 195).count(EGG) == 6,
                "initial egg reveal did not expose six blocks")
        game.step(127)
        require([bee[2] for bee in game.bees()] == [HATCH, HATCH, HATCH, EMPTY]
                and game.value("RESERVE_EGGS") == 3 and game.raw("GRID", 195).count(EGG) == 3,
                "Act 1 initial hatch")
        for shape in range(54, 60):
            require([bee[6] for bee in game.bees()[:3]] == [shape] * 3, "missing hatch shape")
            game.step(compare=True)
            game.step(19)
        require([bee[2] for bee in game.bees()[:3]] == [WALK] * 3, "hatch did not become a walker")
        start = game.raw("PLAYER_X", 2)
        game.step(4, keys=1 << UP, compare=True)
        require(game.raw("PLAYER_X", 2) != start, "Pengo did not respond to normal input")
    return dict(frames=game.count, pixel_checks=game.compared, hatch_shapes=6, initial_bees=3)


def behavior(args, art, manifest):
    def setup(game):
        fixture(game, (192, 64), board((5, 1, EGG), (5, 3, DIAMOND), (4, 2, DIAMOND), (6, 2, ICE)), slots=3)
        game.bee(0, 2, 6)
        game.bee(1, 9, 4, intent=4)
        game.bee(2, 5, 2, intent=4)

    with scene(args, art, manifest, "ai", setup) as game:
        before = game.bees()
        game.step(compare=True)
        roam, chase, dig, _ = game.bees()
        require(roam[:2] != before[0][:2] and chase[:2] == bytes((145, 64)) and dig[2] == DIG,
                f"roaming, pursuit or protected-cell dig selection failed: {game.bees()}")
        game.step(36)
        grid = game.raw("GRID", 195)
        require(grid[36] == 0 and grid[20] == EGG and grid[50] == grid[34] == DIAMOND,
                "chew must clear ordinary ice without changing eggs or diamonds")
        game.pixels(game.count % 2)
    return dict(frames=game.count, pixel_checks=game.compared, ordinary_ice_cleared=True, protected_blocks_preserved=True)


def stun_checks(args, art, manifest):
    def wall_setup(game):
        fixture(game, (0, 64), board((10, 10, EGG)), total=2, reserve=1)
        game.bee(0, 0, 6, direction=UP)

    with scene(args, art, manifest, "wall-squash", wall_setup) as wall:
        wall.step(keys=PUSH | (1 << LEFT), compare=True)
        require(wall.bees()[0][2] == STUN and wall.value("WALL_TICKS") == 24, "wall contact did not stun")
        wall.step(22, keys=1 << DOWN)
        require(wall.score() == 100 and wall.value("POPUP_SPRITE") == 60 and wall.value("BEES_ALIVE") == 1,
                "stunned contact did not award 100 points")
        wall.pixels(wall.count % 2)
        wall.wait(lambda: wall.bees()[0][2] == HATCH, 24)
        require(wall.value("RESERVE_EGGS") == 0 and wall.raw("GRID", 195)[160] == 0,
                "replacement hatch did not consume the egg block")
        wall.step(2, compare=True)

    def diamond_setup(game):
        fixture(game, (96, 80), board((4, 3, DIAMOND), (5, 3, DIAMOND), (6, 4, DIAMOND), (6, 2, ICE)))
        game.bee(0, 10, 7, aligned=False)

    with scene(args, art, manifest, "diamond-stun", diamond_setup) as diamond:
        diamond.step(keys=PUSH | (1 << UP))
        diamond.wait(lambda: diamond.value("BONUS_TICKS") != 0, 10)
        require(diamond.bees()[0][2] == STUN and diamond.score() == 10000, "diamond lineup did not stun")
        diamond.step(2, compare=True)
    return dict(wall_squash=100, replacement_hatched=True, diamond_stun=True,
                pixel_checks=wall.compared + diamond.compared)


def crush_checks(args, art, manifest):
    results = []
    for count, score in enumerate((400, 1600, 3200, 6400), 1):
        kind = ICE if count % 2 else DIAMOND

        def setup(game):
            fixture(game, (32, 64), board((3, 4, kind), (10, 4, ICE)), total=count, slots=count)
            for slot in range(count):
                mode = (WALK, DIG, STUN, STUN)[slot]
                game.bee(slot, 5 + slot, 4, mode, direction=LEFT, aligned=mode != WALK, ticks=80)

        with scene(args, art, manifest, f"crush-{count}", setup) as game:
            game.step(keys=PUSH | (1 << RIGHT))
            game.wait(lambda: sum(bee[2] == CARRY for bee in game.bees()) == count, 35)
            require(all(bee[:2] == game.raw("SLIDE_X", 2) for bee in game.bees()[:count]), "carry position differs")
            game.wait(lambda: not game.value("SLIDE_KIND"), 30)
            require(game.score() == score + 5000 and game.value("CLEAR_AWARD", 2) == 0x5000
                    and game.value("BEE_CRUSH_COUNT") == count and game.value("BEES_ALIVE") == 0
                    and game.value("POPUP_SPRITE") == 60 + count and game.value("POPUP_CELL") == 69
                    and all(bee[2] == SQUASH for bee in game.bees()[:count]), f"{count}-bee crush score or landing")
            game.step(2, compare=True)
        results.append(dict(bees=count, points=score, block="diamond" if kind == DIAMOND else "ice",
                            pixel_checks=game.compared))
    return results


def flee_checks(args, art, manifest):
    def setup(game):
        fixture(game, (112, 96), board(), total=1)
        game.bee(0, 2, 0)
        game.write("FLEE_CLOCK", 767, 2)

    with scene(args, art, manifest, "final-flee", setup) as game:
        game.step(compare=True)
        require(game.bees()[0][2] == FLEE and game.value("AUDIO_PENDING_SFX_B") == 1, "final flee threshold")
        game.wait(lambda: game.bees()[0][2] == SHRINK, 320)
        shrink_at = game.count
        bee = game.bees()[0]
        require(bee[0] in (0, 224) and bee[1] in (0, 192), "bee did not flee to a corner")
        game.step(119)
        require(game.bees()[0][2] == SHRINK and game.value("BEES_ALIVE") == 1, "shrink ended early")
        game.step(compare=True)
        require(game.value("ROUND_MODE") == CLEAR and game.value("BEES_ALIVE") == 0, "escape did not clear round")

    def timeout_setup(game):
        fixture(game, (112, 96), board(), total=3, slots=3)
        for slot in range(3):
            game.bee(slot, slot + 2, 0)
        game.write("ROUND_TICKS", 7199, 2)

    with scene(args, art, manifest, "two-minute-flee", timeout_setup) as timeout:
        timeout.step(compare=True)
        require(all(bee[2] == FLEE for bee in timeout.bees()[:3]), "two-minute flee with three remaining")
    return dict(corner_frame=shrink_at, shrink_frames=120, last_escape_cleared_round=True, two_minute_flee=True,
                pixel_checks=game.compared + timeout.compared)


def retry_checks(args, art, manifest):
    original = board((2, 3, ICE), (3, 3, DIAMOND), (4, 3, EGG), (5, 3, DIAMOND), (6, 3, DIAMOND))

    def setup(game):
        fixture(game, (80, 80), original, total=3, reserve=1, slots=2)
        game.bee(0, 5, 5, aligned=False)
        game.bee(1, 11, 10)
        game.score_setup(3150)
        game.write("ROUND_TICKS", 1030, 2)

    with scene(args, art, manifest, "retry-game-over", setup) as game:
        game.step(compare=True)
        require(game.value("ROUND_MODE") == DEATH and game.value("LIVES") == 2, "contact did not deduct a life")
        game.wait(lambda: game.value("ROUND_MODE") == RETRY, 72)
        game.step(2, compare=True)
        require(game.raw("GRID", 195) == original and game.value("BEES_ALIVE") == 3
                and game.value("RESERVE_EGGS") == 1 and game.score() == 3150
                and game.value("ROUND_TICKS", 2) == 1031, "retry changed board, reserves, score or time")
        game.wait(lambda: game.value("ROUND_MODE") == ACTIVE, 55)
        require([bee[2] for bee in game.bees()] == [WALK, WALK, EMPTY, EMPTY], "retry actor reset")
        game.step(2, compare=True)
        xpos, ypos = game.raw("PLAYER_X", 2)
        game.bee(0, xpos // 16, ypos // 16, aligned=False)
        game.write("LIVES", 1)
        game.step()
        game.wait(lambda: game.value("ROUND_MODE") == OVER, 72)
        game.step(2, compare=True)
        require(game.value("LIVES") == 0 and game.raw("HUD", 392)[154:162:2] == bytes((16, 10, 22, 14)),
                "last life did not display Game Over")
        game.step(keys=PUSH)
        require(game.value("ROUND_MODE") == GENERATE and game.value("LIVES") == 3
                and game.score() == 0 and int(game.raw("SCORE_HI", 3).hex()) == 3150, "restart or high score retention")
    return dict(same_board=True, score_retained=True, clock_retained=True, game_over_restart=True,
                pixel_checks=game.compared)


def progress_checks(args, art, manifest):
    def setup(game):
        fixture(game, (80, 80), board(), total=0)
        game.score_setup(25000)

    bonuses = []
    acts = []
    with scene(args, art, manifest, "bonuses-acts", setup) as game:
        for prior, award in ((0, 5000), (1199, 2000), (1799, 1000), (2399, 500), (2999, 10), (3599, 0)):
            points = game.score()
            game.state(ROUND_MODE=ACTIVE, BEES_ALIVE=0)
            game.write("ROUND_TICKS", prior, 2)
            game.step(compare=True)
            require(game.score() - points == award and game.value("LIVES") == 4 and game.value("EXTRA_LIFE") == 1,
                    f"bonus band {prior + 1} or one-time extra life")
            bonuses.append(award)

        def check_act(act):
            expected = (act, TOTALS[act - 1], 3 if act <= 4 else 4, 11 - (act - 1) // 4)
            live = tuple(game.value(name) for name in ("ACT_NUMBER", "BEES_ALIVE", "BEE_LIMIT", "BEE_PERIOD"))
            require(live == expected and game.raw("GRID", 195).count(EGG) == expected[1], f"Act {act} configuration")
            require(game.remote.read(0xFFBF, 1)[0] & 63 == BODY[act - 1], f"Act {act} GIME shade")
            hud = game.raw("HUD", 392)
            for row, col, text in ((24, 4, f"{act:2d}"), (21, 0, f"{expected[1]:2d}"),
                                   (3, 0, f"{game.score():06d}"), (7, 0, f"{game.score():06d}")):
                offset = (row * 7 + col) * 2
                wanted = bytes(36 if char == " " else int(char) for char in text)
                require(hud[offset:offset + len(text) * 2:2] == wanted, f"Act {act}: HUD row {row}")
            acts.append(dict(act=act, total=expected[1], initial=expected[2], medium=expected[3], body=BODY[act - 1]))

        for act in (*range(2, 17), 1):
            game.write("ROUND_DELAY", 1)
            game.step()
            game.wait(lambda: game.value("ROUND_MODE") == REVEAL, 60)
            check_act(act)
            if act in (5, 7, 8, 15, 16, 1):
                game.step(2, compare=True)
            if act == 5:
                game.step(game.value("ROUND_DELAY"))
                require([bee[2] for bee in game.bees()] == [HATCH] * 4 and game.value("RESERVE_EGGS") == 4,
                        "Act 5 did not hatch four bees")
                game.step(2, compare=True)
            if act != 1:
                game.state(ROUND_MODE=ACTIVE, RESERVE_EGGS=0, BEES_ALIVE=0, REVEAL_TICKS=0)
                game.write("BEES", bytes(game.run["BEE_BYTES"] * 4))
                game.write("ROUND_TICKS", 3600, 2)
                game.step()
                require(game.value("ROUND_MODE") == CLEAR, "empty round did not clear")
    return dict(bonus_points=bonuses, extra_lives=1, acts=acts, initial_act5_bees=4, pixel_checks=game.compared)


def stress_trial(args, art, manifest, name, pengo, bees):
    px, py = pengo

    def setup(game):
        fixture(game, (px - 1, py), board((10, 7, 10)), total=9, reserve=1, slots=4)
        game.state(ACT_NUMBER=13, BEE_PERIOD=8, SLIDE_KIND=ICE, SLIDE_X=bytes((45, 64)), SLIDE_DIR=RIGHT,
                   WALL_SIDE=1, WALL_TICKS=22, WALL_STATE=b"\x00\x01\x00\x00", BREAK_TICKS=2,
                   BREAK_KIND=EGG, BREAK_CELL=115, EXTRA_LIFE=1)
        for slot, (bx, by) in enumerate(bees):
            game.bee(slot, bx // 16, by // 16, phase=4, xpos=bx, ypos=by)
        game.score_setup(99500)

    reports = {}
    for owner in "AB":
        with scene(args, art, manifest, f"{name}-{owner}", setup) as game:
            if owner == "A":
                game.step(keys=1 << RIGHT, trace=True)
            game.state(PLAYER_X=bytes((px, py)), SLIDE_X=bytes((48, 64)), WALL_TICKS=21, BREAK_TICKS=1)
            for slot, (bx, by) in enumerate(bees):
                game.bee(slot, bx // 16, by // 16, phase=6, xpos=bx, ypos=by)
            before = [bee[:2] for bee in game.bees()]
            game.step(keys=1 << RIGHT, trace=True, compare=True)
            require(game.raw("PLAYER_X", 2) == bytes((px + 1, py)) and game.raw("SLIDE_X", 2) == bytes((51, 64))
                    and game.value("WALL_TICKS") == 20 and game.score() == 100000
                    and all(bee[:2] != position and bee[0] % 2 and bee[2] == WALK
                            for bee, position in zip(game.bees(), before)),
                    f"{name} frame did not combine all workloads")
            game.step(keys=1 << RIGHT, trace=True, compare=True)
        require(game.timing[-2]["owner"] == owner, f"wrong {name} owner")
        reports[owner] = dict(samples=game.timing, pixel_checks=game.compared)
        print(f"{name} {owner}: {[sample['cycles'] for sample in game.timing]}", flush=True)
    peaks = {owner: max(sample["cycles"] for trial in reports.values() for sample in trial["samples"]
                        if sample["owner"] == owner) for owner in "AB"}
    require(max(peaks.values()) <= ACTIVE_CPU_LIMIT, f"Phase 4 {name} CPU budget exceeded: {peaks}")
    return dict(peaks=peaks, limit=ACTIVE_CPU_LIMIT, trials=reports, missed_commits=0, post_handoff_ff40_writes=0,
                event_ticks_per_cycle=8, headroom={owner: ACTIVE_CPU_LIMIT - value for owner, value in peaks.items()})


def stress_checks(args, art, manifest):
    return stress_trial(args, art, manifest, "stress", (64, 48),
                        [(col * 16 + 1, row * 16) for col, row in ((2, 1), (6, 2), (9, 8), (11, 9))])


def overlap_checks(args, art, manifest):
    trials = {
        "bees_overlap": stress_trial(args, art, manifest, "bees-overlap", (64, 48),
                                     [(97 + slot * 2, 32) for slot in range(4)]),
        "bees_and_pengo_overlap": stress_trial(args, art, manifest, "bees-pengo-overlap", (96, 32),
                                               [(97 + slot * 2, 44) for slot in range(4)]),
    }
    peaks = {owner: max(trial["peaks"][owner] for trial in trials.values()) for owner in "AB"}
    return dict(peaks=peaks, limit=ACTIVE_CPU_LIMIT, trials=trials, missed_commits=0, post_handoff_ff40_writes=0,
                event_ticks_per_cycle=8, headroom={owner: ACTIVE_CPU_LIMIT - value for owner, value in peaks.items()})


def main():
    platform.BUILD = BUILD
    platform.ROM = ROM
    verify_phase2.BUILD = BUILD
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--xroar", default="xroar")
    parser.add_argument("--mame", default="mame")
    parser.add_argument("--mame-rompath", type=Path, default=Path.home() / "mame/roms")
    parser.add_argument("--case", choices=("opening", "behavior", "stun", "crush", "flee", "retry", "progress",
                                           "stress", "overlap"))
    args = parser.parse_args()
    args.mame_rompath = args.mame_rompath.resolve()
    result = dict(status="fail")
    try:
        rom = ROM.read_bytes()
        manifest = json.loads((BUILD / "pengo-gmc-manifest.json").read_text())
        require(manifest["game_phase"] == 4, "build Phase 4 before verification")
        payloads = rom_payloads(rom, manifest)
        segment = next(item for item in manifest["segments"] if item["name"] == "low-module")
        low = rom[segment["bank"] * BANK_BYTES + segment["start"]:segment["bank"] * BANK_BYTES + segment["end"]]
        require(low == (BUILD / "pengo-low-module.bin").read_bytes() and segment["destination"] == 0x0800
                and len(low) <= 4096, "boot-copy segment does not match assembled low code")
        result["rom_sha256"] = sha256(rom)
        result["capacity"] = dict(resident_bytes=len(payloads[0x3E]), low_module_bytes=len(low), rom_bytes=len(rom),
                                  audio_reserve=manifest["phase5_audio_reserve_bytes"],
                                  available_after_audio=manifest["rom_free_after_audio_reserve"],
                                  scope_bytes=symbols("resident")["SCOPE_STATE_BYTES"])
        art = Art(payloads, manifest)
        checks = dict(opening=opening, behavior=behavior, stun=stun_checks, crush=crush_checks, flee=flee_checks,
                      retry=retry_checks, progress=progress_checks, stress=stress_checks, overlap=overlap_checks)
        for name, check in checks.items():
            if args.case is None or args.case == name:
                result[name] = check(args, art, manifest)
                print(f"PASS: {name}", flush=True)
        if args.case is None:
            result["xroar"] = subprocess.check_output([args.xroar, "--version"], text=True).splitlines()[0]
            result["mame"] = subprocess.check_output([args.mame, "-version"], text=True).splitlines()[0]
            require(result["xroar"].startswith("XRoar 1.10") and result["mame"].startswith("0.220 "), "emulator version")
            result["arcade_flee"] = arcade_flee(args.mame, args.mame_rompath)
            boot, run = symbols("bootstrap"), symbols("resident")
            alias = platform.alias_fixture(boot, rom, phase=4)
            result["mame_gmc"] = platform.verify_mame(args.mame, args.mame_rompath, alias, boot, run, rom, phase=4)
            print("PASS: MAME arcade flee and CoCo $FF40 boot", flush=True)
            subprocess.run(["bash", "scripts/build.sh", "verify-phase3", "--xroar", args.xroar,
                            "--mame", args.mame, "--mame-rompath", str(args.mame_rompath)], check=True, cwd=ROOT)
            regression = json.loads((BUILD.parent / "phase3/phase3-verification.json").read_text())
            require(regression["status"] == "pass", "Phase 3 regression receipt")
            result["regressions"] = dict(verify_phase3="pass", **regression["regressions"])
        result["status"] = "pass" if args.case is None else "case-pass"
    except (AssertionError, OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        result["error"] = str(error)
        raise SystemExit(f"Phase 4 verification failed: {error}") from error
    finally:
        (RECEIPT if args.case is None else BUILD / f"phase4-{args.case}-verification.json").write_text(
            json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
