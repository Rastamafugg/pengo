#!/usr/bin/env python3
"""Verify the live Act 1 ROM against arcade and independent pixel references."""
import argparse
from contextlib import contextmanager
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import subprocess
import tempfile

from build_gmc import BUILD, ROOT, sha256
import verify_phase1
from verify_phase1 import (alias_fixture, expected_map, pages, read_state, require,
                           symbols, trace_records, verify_mame, xroar)
from verify_phase2 import BOOT_OK, ACTIVE_CPU_LIMIT, read_sources, rom_payloads, unpack

WIDTH, HEIGHT, STRIDE = 15, 13, 160
EMPTY, ICE, EGG, BREAK, DIAMOND = 0, 1, 2, 3, 11
EDGE = 255
UP, DOWN, LEFT, RIGHT = range(4)
PUSH = 16
VECTORS = ((0, -1), (0, 1), (-1, 0), (1, 0))
SEEDS = (0x1235, 0x2BCD, 0xA7F1, 0x0001)
BUILD = BUILD / "phase3"
ROM = BUILD / "pengo.rom"
RECEIPT = BUILD / "phase3-verification.json"


def rotate_cell(arcade):
    arcade_x, arcade_y = arcade
    return 14 - arcade_y, arcade_x


def arcade_maze(seed):
    """Replay $2DD2, $2DD5, $3040 and $2F84 in arcade coordinates."""
    rng = seed
    calls = 0

    def random_high():
        nonlocal rng, calls
        calls += 1
        require(calls < 10000, f"non-progressing arcade seed {seed:04x}")
        rng = (rng * 3 + ((rng % 256) << 8)) % 65536
        return rng >> 8

    directions = ((0, -1), (0, 1), (-1, 0), (1, 0))
    available = {(col, row) for row in range(8) for col in range(7)}
    available.remove((0, 7))
    cleared = {(0, 14)}

    def neighbor(position, direction):
        delta_x, delta_y = directions[direction]
        return position[0] + delta_x, position[1] + delta_y

    for row in reversed(range(8)):
        for col in range(7):
            current = col, row
            if current in available or not any(neighbor(current, value) in available for value in range(4)):
                continue
            while True:
                target = neighbor(current, random_high() % 4)
                if target not in available:
                    continue
                cleared.add((current[0] + target[0], current[1] + target[1]))
                cleared.add((2 * target[0], 2 * target[1]))
                available.remove(target)
                current = target
                if not any(neighbor(current, value) in available for value in (0, 1, 2, 1)):
                    break

    def sampled(limit):
        while True:
            value = random_high() % 8
            if value < limit:
                return 2 * value + 1

    eggs, diamonds = [], []
    excluded = {(5, 5), (5, 7), (7, 5), (7, 7)}
    while len(eggs) < 6:
        cell = sampled(6), sampled(7)
        if cell not in excluded and cell not in eggs:
            eggs.append(cell)
    while len(diamonds) < 3:
        cell = sampled(6), sampled(7)
        if cell not in eggs and cell not in diamonds:
            diamonds.append(cell)
    spawn_order = ((6, 6), (6, 5), (6, 7), (5, 6), (7, 6), (5, 7), (7, 7), (5, 5), (7, 5))
    spawn = next(cell for cell in spawn_order if cell in cleared)
    board = {(col, row): ICE for col in range(13) for row in range(15)}
    board.update({cell: EMPTY for cell in cleared})
    board.update({cell: EGG for cell in eggs})
    board.update({cell: DIAMOND for cell in diamonds})
    rotated = bytearray(WIDTH * HEIGHT)
    for cell, value in board.items():
        col, row = rotate_cell(cell)
        rotated[row * WIDTH + col] = value
    return bytes(rotated), tuple(axis * 16 for axis in rotate_cell(spawn)), rng, eggs, diamonds, calls


def mame_arcade(binary, rompath, seed, reference):
    script = BUILD / "phase3-arcade-probe.lua"
    capture = BUILD / "phase3-arcade-maze.bin"
    spawn_path = BUILD / "phase3-arcade-spawn.bin"
    capture.unlink(missing_ok=True)
    spawn_path.unlink(missing_ok=True)
    script.write_text(r'''
local machine = manager:machine()
local debugger = machine:debugger()
local frame = 0
local function input(tag, mask)
    for _, field in pairs(machine:ioport().ports[tag].fields) do
        if field.mask == mask then return field end
    end
    error("missing input: " .. tag)
end
local coin, start = input(":IN0", 0x10), input(":IN1", 0x20)
local cpu = machine.devices[":maincpu"]:debug()
cpu:bpset(0x2dd5, nil, 'do b@8826=LO;do b@8827=HI;g')
cpu:bpset(0x2e38, nil, 'save MAZE,8000,1000;do pc=0d66;g')
cpu:bpset(0x0d99, nil, 'save SPAWN,8D80,2;g')
local cursor = 0
emu.register_frame_done(function()
    frame = frame + 1
    local console = debugger.consolelog
    while cursor < #console do
        cursor = cursor + 1
        if console[cursor] then print(console[cursor]) end
    end
    if frame == 600 then coin:set_value(1) end
    if frame == 604 then coin:set_value(0) end
    if frame == 630 then start:set_value(1) end
    if frame == 636 then start:set_value(0) end
    local file = io.open("SPAWN", "rb")
    if file then file:close(); machine:exit() end
end)
'''.replace("LO", f"{seed & 255:02x}").replace("HI", f"{seed >> 8:02x}")
        .replace("MAZE", capture.as_posix()).replace("SPAWN", spawn_path.as_posix()))
    with tempfile.TemporaryDirectory(dir=BUILD, prefix="phase3-arcade-") as settings:
        process = subprocess.run([
            binary, "pengo", "-rompath", str(rompath), "-video", "none", "-sound", "none",
            "-skip_gameinfo", "-nothrottle", "-debug", "-debugger", "none", "-autoboot_delay", "0",
            "-autoboot_script", str(script), "-cfg_directory", settings, "-nvram_directory", settings,
            "-seconds_to_run", "30",
        ], capture_output=True, text=True, timeout=40, cwd=BUILD,
            env=dict(os.environ, SDL_AUDIODRIVER="dummy"))
    log = BUILD / "phase3-arcade-mame.log"
    log.write_text(process.stdout + process.stderr)
    require(process.returncode == 0 and "[LUA ERROR]" not in log.read_text() and capture.is_file()
            and spawn_path.is_file(), f"MAME arcade maze capture did not complete: {log}")
    ram = capture.read_bytes()
    require(len(ram) == 4096 and ram[0xDC0:0xDC2] == b"\x06\x06", "arcade Act 1 egg count differs")

    def stored_cell(offset):
        return (ram[offset] - 1) // 2, (ram[offset + 1] - 2) // 2

    arcade_eggs = [stored_cell(0xDC2 + index * 2) for index in range(6)]
    arcade_diamonds = [stored_cell(0xDB0 + index * 2) for index in range(3)]
    require(arcade_eggs == reference[3] and arcade_diamonds == reference[4], "MAME object sample order differs")
    live = bytearray(195)
    for row in range(15):
        for col in range(13):
            raw_b, raw_c = 2 + row * 2, 1 + col * 2
            base = (29 - raw_c) * 32
            cell = col, row
            tile = ram[base + raw_b]
            require(tile in (0x20, 0x18, 0x1C), f"unexpected arcade tile {tile:02x} at {cell}")
            value = {0x20: EMPTY, 0x18: EGG if cell in arcade_eggs else ICE, 0x1C: DIAMOND}[tile]
            rotated_x, rotated_y = rotate_cell(cell)
            live[rotated_y * WIDTH + rotated_x] = value
    raw_x, raw_y = spawn_path.read_bytes()
    spawn_cell = ((raw_x // 8 - 3) // 2, (raw_y // 8 - 2) // 2)
    spawn_px = tuple(axis * 16 for axis in rotate_cell(spawn_cell))
    require(bytes(live) == reference[0] and spawn_px == reference[1], "MAME tile or spawn mismatch")
    require(int.from_bytes(ram[0x826:0x828], "little") == reference[2], "MAME final RNG mismatch")
    return dict(seed=f"{seed:04x}", cells=len(live), spawn=spawn_px, bytes_sha256=sha256(live),
                egg_order=arcade_eggs, diamond_order=arcade_diamonds)


def mame_keyboard(binary, rompath, run):
    script = BUILD / "phase3-keyboard-probe.lua"
    script.write_text(f'''
local machine = manager:machine()
local row = machine:ioport().ports[":row3"].fields
local space = machine.devices[":maincpu"].spaces.program
local keys = {{"UP", "DOWN", "LEFT", "RIGHT", "SPACE", "SPACE", "", "z  Z", "z  Z", ""}}
local step = 0
emu.register_frame_done(function()
    if space:read_u8({run['RUNTIME_READY']}) ~= 0xa5 or space:read_u16({run['FB_COMMIT_SEQ']}) < 12 then return end
    if step > 0 then
        print(string.format("PENGO_KEY %d %d %d %d %d", step, space:read_u8({run['INPUT_PHYSICAL']}),
            space:read_u8({run['INPUT_HELD']}), space:read_u8({run['INPUT_PUSH_EDGE']}),
            space:read_u8({run['INPUT_OVERRIDE']})))
        if step == #keys then machine:exit(); return end
        if keys[step] ~= "" then row[keys[step]]:set_value(0) end
    end
    step = step + 1
    if keys[step] ~= "" then row[keys[step]]:set_value(1) end
end)
''')
    with tempfile.TemporaryDirectory(dir=BUILD, prefix="phase3-keyboard-") as settings:
        process = subprocess.run([
            binary, "coco3", "-ext", "games_master", "-cart", str(ROM), "-ramsize", "512K",
            "-rompath", str(rompath), "-skip_gameinfo", "-video", "none", "-sound", "none", "-nothrottle",
            "-autoboot_delay", "0", "-autoboot_script", str(script), "-seconds_to_run", "6",
            "-cfg_directory", settings, "-nvram_directory", settings,
        ], capture_output=True, text=True, timeout=40, cwd=BUILD,
            env=dict(os.environ, SDL_AUDIODRIVER="dummy"))
    log = BUILD / "phase3-keyboard-mame.log"
    log.write_text(process.stdout + process.stderr)
    actual = [tuple(map(int, line.split()[1:])) for line in process.stdout.splitlines()
              if line.startswith("PENGO_KEY ")]
    strokes = (("up", 1, 0), ("down", 2, 0), ("left", 4, 0), ("right", 8, 0),
               ("space", 16, 16), ("space held", 16, 0), ("released", 0, 0),
               ("z", 16, 16), ("z held", 16, 0), ("released", 0, 0))
    expected = [(index, value, value, edge, 0) for index, (_, value, edge) in enumerate(strokes, 1)]
    require(process.returncode == 0 and actual == expected, f"emulated PIA keyboard path: {actual}; see {log}")
    return [dict(key=key, physical_and_held_bits=value, push_edge_bits=edge) for key, value, edge in strokes]


def index_of(cell):
    return cell[1] * WIDTH + cell[0]


def in_grid(cell):
    return 0 <= cell[0] < WIDTH and 0 <= cell[1] < HEIGHT


def pixel_origin(cell):
    return cell[0] * 16, cell[1] * 16


def offset(position, direction):
    motion = VECTORS[direction]
    return position[0] + motion[0], position[1] + motion[1]


def overlaps(first, second):
    return all(abs(left - right) < 16 for left, right in zip(first, second))


@dataclass
class Slide:
    kind: int
    pixel: tuple
    direction: int


@dataclass
class Scene:
    board: bytearray
    player: tuple
    direction: int = DOWN
    walk: int = 0
    push: int = 0
    held: int = 0
    eggs: int = 6
    lives: int = 3
    score: int = 0
    high: int = 0
    slide: Slide = None
    breaking: tuple = None
    wall: tuple = None
    wall_phases: list = field(default_factory=lambda: [0, 0, 0, 0])
    bonus_stun: bool = False
    bonus_paid: bool = False
    flash: int = 0
    popup: tuple = None

    def tile(self, cell):
        return self.board[index_of(cell)] if in_grid(cell) else EDGE

    def add_points(self, points):
        self.score = min(999999, self.score + points)
        self.high = max(self.high, self.score)

    def tick_effects(self):
        self.push = max(0, self.push - 1)
        self.flash = max(0, self.flash - 1)
        if self.popup:
            sprite, cell, timer = self.popup
            self.popup = (sprite, cell, timer - 1) if timer > 1 else None
        if self.wall:
            side, remaining = self.wall
            remaining -= 1
            if not remaining % 4:
                self.wall_phases[side] = (1 + ((remaining // 4) % 2)) if remaining else 0
            self.wall = (side, remaining) if remaining else None
        if self.breaking:
            cell, kind, remaining = self.breaking
            remaining -= 1
            if remaining:
                self.breaking = cell, kind, remaining
                self.board[index_of(cell)] = BREAK + (24 - remaining) // 3
            else:
                self.breaking = None
                self.board[index_of(cell)] = EMPTY
                if kind == EGG:
                    self.eggs -= 1
                    self.add_points(500)
                    self.popup = "score_500", cell, 45
                else:
                    self.add_points(30)

    def try_push(self, target, kind):
        if kind == EDGE and self.wall is None:
            side = self.direction ^ 2
            self.wall = side, 24
            self.wall_phases[side] = 1
            self.push = 8
        if kind not in (ICE, EGG, DIAMOND):
            return
        self.push = 8
        if self.tile(offset(target, self.direction)) == EMPTY:
            if self.slide is None:
                self.slide = Slide(kind, pixel_origin(target), self.direction)
                self.board[index_of(target)] = EMPTY
                if kind == DIAMOND:
                    self.bonus_paid = False
                    self.flash = 0
        elif kind != DIAMOND and self.breaking is None:
            self.breaking = target, kind, 24
            self.board[index_of(target)] = BREAK

    def movement(self, request, pressed):
        player_cell = tuple(axis // 16 for axis in self.player)
        residues = tuple(axis % 16 for axis in self.player)
        if not any(residues):
            if request is not None:
                self.direction = request
            target = offset(player_cell, self.direction)
            kind = self.tile(target)
            if pressed:
                self.try_push(target, kind)
                return
            if request is None or kind != EMPTY:
                return
            if self.slide and request != self.slide.direction and overlaps(pixel_origin(target), self.slide.pixel):
                return
        elif request is None:
            return
        else:
            travel_axis = 0 if residues[0] else 1
            request_axis = 0 if request in (LEFT, RIGHT) else 1
            residue = residues[travel_axis]
            if request_axis == travel_axis:
                self.direction = request
            elif min(residue, 16 - residue) <= 4:
                self.direction = ((LEFT, RIGHT), (UP, DOWN))[travel_axis][residue >= 12]
        next_pixel = offset(self.player, self.direction)
        if not self.slide or not overlaps(next_pixel, self.slide.pixel):
            self.player = next_pixel
            self.walk += 1

    def advance_slide(self):
        slide = self.slide
        if not slide:
            return
        for step in range(4):
            if all(axis % 16 == 0 for axis in slide.pixel):
                cell = tuple(axis // 16 for axis in slide.pixel)
                target = offset(cell, slide.direction)
                if self.tile(target) != EMPTY or overlaps(pixel_origin(target), self.player):
                    self.board[index_of(cell)] = slide.kind
                    self.slide = None
                    if slide.kind == DIAMOND:
                        self.check_bonus()
                    return
            if step < 3:
                slide.pixel = offset(slide.pixel, slide.direction)

    def check_bonus(self):
        if self.bonus_paid:
            return
        diamond_cells = [(index % WIDTH, index // WIDTH) for index, kind in enumerate(self.board)
                         if kind == DIAMOND]
        if len(diamond_cells) != 3:
            return
        origin, middle, last = diamond_cells
        if [origin, middle, last] == [origin, offset(origin, RIGHT), offset(middle, RIGHT)]:
            wall_line = origin[1] in (0, HEIGHT - 1)
        elif [origin, middle, last] == [origin, offset(origin, DOWN), offset(middle, DOWN)]:
            wall_line = origin[0] in (0, WIDTH - 1)
        else:
            return
        points = 5000 if wall_line else 10000
        self.add_points(points)
        self.popup = f"score_{points}", middle, 48
        self.flash = 48
        self.bonus_stun = self.bonus_paid = True

    def step(self, keys):
        self.tick_effects()
        request = next((direction for direction in range(4) if keys & (1 << direction)), None)
        self.movement(request, bool(keys & PUSH and not self.held & PUSH))
        self.advance_slide()
        self.held = keys


def make_scene(player, tiles):
    board = bytearray(WIDTH * HEIGHT)
    for col, row, kind in tiles:
        board[index_of((col, row))] = kind
    return Scene(board, pixel_origin(player))


class Art:
    def __init__(self, payloads, manifest):
        _, self.blocks, self.glyphs, self.sprites = read_sources(payloads, manifest)
        self.block_names = [row[0] for row in manifest["assets"]["blocks"]]
        self.palette = bytes(manifest["assets"]["act_palettes"][0])
        self.walls = {}
        cursor = 256 + len(self.block_names) * 128
        core = payloads[0x3F]
        for name in manifest["assets"]["walls"]:
            width, height = (8, 16) if name.startswith("vertical") else (16, 8)
            if name == "corner":
                width, height = 8, 8
            size = width * height // 2
            self.walls[name] = width, height, unpack(core[cursor:cursor + size])
            cursor += size

    def backdrop(self, scene, frame):
        def tile(x, y, width, height, pixels):
            for row in range(height):
                start = (y + row) * 320 + x
                frame[start:start + width] = pixels[row * width:(row + 1) * width]

        for index, kind in enumerate(scene.board):
            if kind == EGG:
                kind = ICE
            if kind == DIAMOND and scene.flash & 8:
                kind = DIAMOND + 1
            if kind:
                tile(16 + index % WIDTH * 16, 8 + index // WIDTH * 16, 16, 16,
                     self.blocks[self.block_names[kind]])
        variants = ("", "_shaken", "_shaken_reverse")
        for side, phase in enumerate(scene.wall_phases):
            if side < 2:
                source = self.walls["vertical" + variants[phase]]
                for row in range(HEIGHT):
                    tile((8, 256)[side], 8 + row * 16, *source)
            else:
                source = self.walls["horizontal" + variants[phase]]
                for col in range(WIDTH):
                    tile(16 + col * 16, (0, 216)[side - 2], *source)
        for x_coord, y_coord in ((8, 0), (256, 0), (8, 216), (256, 216)):
            tile(x_coord, y_coord, *self.walls["corner"])
        rows = ((2, "1P", 6), (3, f"{scene.score:06d}", 3), (6, "HI", 6),
                (7, f"{scene.high:06d}", 3), (10, "2P", 6), (11, "000000", 3),
                (14, "LIVES", 6), (16, str(scene.lives), 3), (20, "BEES", 6), (21, str(scene.eggs), 3),
                (24, "ACT", 6), (24, "    1", 3))
        for row, text, slot in rows:
            for col, letter in enumerate(text):
                if letter != " ":
                    tile(264 + col * 8, row * 8, 8, 8, bytes(mask * slot for mask in self.glyphs[letter]))

    def frame(self, scene):
        frame = bytearray(320 * 225)
        self.backdrop(scene, frame)

        def paint(origin, pixels, opaque=False):
            x_coord, y_coord = origin
            for row in range(16):
                start = (8 + y_coord + row) * 320 + 16 + x_coord
                incoming = pixels[row * 16:(row + 1) * 16]
                if opaque:
                    frame[start:start + 16] = incoming
                else:
                    frame[start:start + 16] = bytes(value or old for value, old in zip(incoming, frame[start:start + 16]))

        if scene.slide:
            block = "ice" if scene.slide.kind in (ICE, EGG) else "diamond"
            paint(scene.slide.pixel, self.blocks[block], opaque=True)
        action, count = ("push", scene.push) if scene.push else ("walk", scene.walk)
        direction = ("up", "down", "left", "right")[scene.direction]
        paint(scene.player, self.sprites[f"pengo_{action}_{direction}_{(count // 4) % 2}"])
        if scene.popup:
            sprite, cell, _ = scene.popup
            paint(pixel_origin(cell), self.sprites[sprite])
        return bytes(first * 16 + second for first, second in zip(frame[::2], frame[1::2]))


def framebuffer(remote, owner, expected, label):
    actual = remote.read(0x2000, 36000)
    if actual != expected:
        index = next(i for i, (live, ref) in enumerate(zip(actual, expected)) if live != ref)
        row, col_byte = divmod(index, STRIDE)
        (BUILD / "phase3-fail-live.4bpp").write_bytes(actual)
        (BUILD / "phase3-fail-expected.4bpp").write_bytes(expected)
        raise RuntimeError(f"{label}: owner {'AB'[owner]} pixel mismatch at {col_byte*2},{row}: "
                           f"{actual[index]:02x} != {expected[index]:02x}")
    row_204 = actual[204 * STRIDE:205 * STRIDE]
    guard_start = (0xA0, 0xB0)[owner]
    guard = remote.read(0xACA0, 16)
    require(guard == bytes(range(guard_start, guard_start + 16)), f"{label}: framebuffer guard changed")
    require(not any(actual[-STRIDE:]), f"{label}: row 224 is not black")
    require(row_204 == remote.read(0x9F80, 128) + remote.read(0xA000, 32), f"{label}: row 204 boundary split")
    return dict(sha256=sha256(actual), pixel_mismatches=0, row204_boundary=row_204[127:129].hex(),
                black_row_224=True, guard=guard.hex())


def read_value(remote, run, name, size=1):
    return remote.read(run[name], size)


def check_game_state(remote, run, scene, label):
    state = read_value(remote, run, "PHASE3_STATE_START", run["PHASE3_STATE_END"] - run["PHASE3_STATE_START"])

    def expect(name, expected):
        encoded = bytes((expected,)) if isinstance(expected, int) else bytes(expected)
        start = run[name] - run["PHASE3_STATE_START"]
        actual = state[start:start + len(encoded)]
        require(actual == encoded, f"{label}: {name} expected {encoded.hex()}, got {actual.hex()}")

    expect("PLAYER_X", scene.player)
    expect("PLAYER_DIR", scene.direction)
    expect("PLAYER_WALK", scene.walk % 256)
    expect("PLAYER_PUSH", scene.push)
    expect("SLIDE_KIND", scene.slide.kind if scene.slide else 0)
    if scene.slide:
        expect("SLIDE_X", scene.slide.pixel)
        expect("SLIDE_DIR", scene.slide.direction)
    expect("BREAK_TICKS", scene.breaking[2] if scene.breaking else 0)
    if scene.breaking:
        expect("BREAK_CELL", index_of(scene.breaking[0]))
    expect("WALL_TICKS", scene.wall[1] if scene.wall else 0)
    if scene.wall:
        expect("WALL_SIDE", scene.wall[0])
    expect("BONUS_STUN", scene.bonus_stun)
    expect("BONUS_PAID", scene.bonus_paid)
    expect("BONUS_TICKS", scene.flash)
    expect("POPUP_TICKS", scene.popup[2] if scene.popup else 0)
    if scene.popup:
        expect("POPUP_CELL", index_of(scene.popup[1]))
    expect("SCORE_1P", bytes.fromhex(f"{scene.score:06d}"))
    expect("SCORE_HI", bytes.fromhex(f"{scene.high:06d}"))
    expect("RESERVE_EGGS", scene.eggs)
    expect("LIVES", scene.lives)
    require(read_value(remote, run, "WALL_STATE", 4) == bytes(scene.wall_phases), f"{label}: wall phase")
    require(read_value(remote, run, "GRID", 195) == scene.board, f"{label}: authoritative grid")


def trace_options(boot):
    handoff = boot["LOADER_RAM"] + boot["boot_allram"] - boot["loader_start"]
    return ("-trap", "write=0xff40", "-trap-trace-n", "1",
            "-trap", f"pc={handoff:#x}", "-trap-range", "1-1", "-trap-trace-n", "1")


def trace_result(log, boot, run, owners):
    trace = trace_records(log)
    handoff_pc = boot["LOADER_RAM"] + boot["boot_allram"] - boot["loader_start"]
    handoff = next((index for index, item in enumerate(trace) if item[:2] == (handoff_pc, "b7ffdf")), None)
    banks = [(index, item[2]) for index, item in enumerate(trace) if item[1] == "b7ff40"]
    require(handoff is not None and len(banks) == 9 and all(index < handoff for index, _ in banks),
            f"{log.name}: missing handoff or unexpected $FF40 write")
    nops = [ticks for pc, code, _, ticks in trace
            if run["calibration_start"] < pc < run["calibration_end"] and code == "12"]
    require(nops == [16] * (3 * len(owners)), f"{log.name}: two-cycle NOP calibration mismatch: {nops[:12]}")
    samples = []
    active = None
    columns = []
    row_reads = 0
    comparator_masks = 0
    for pc, code, accumulator, ticks in trace:
        if pc == run["game_active_start"]:
            require(active is None, "overlapping traced frames")
            active = 0
            columns = []
            row_reads = 0
            comparator_masks = 0
        if active is not None:
            require(pc != run["vbord_irq"], "Vbord IRQ interrupted active frame")
            if code == "b7ff02":
                columns.append(accumulator)
            if code == "b6ff00":
                row_reads += 1
            if code == "847f" and run["input_scan"] <= pc < run["input_normalize"]:
                comparator_masks += 1
            require(code not in ("b6ff20", "b7ff20"), "unexpected analog DAC access in traced game frame")
            active += ticks
            if pc == run["frame_render_end"]:
                require(columns == [0xF7, 0xEF, 0xDF, 0xBF, 0x7F, 0xFB, 0xFF]
                        and row_reads == comparator_masks == 6,
                        f"PIA1 scan did not run through all six keys: {columns}, {row_reads}")
                require(active % 8 == 0, "fractional fast CPU cycle measurement")
                cycle_count = active // 8
                owner, label = owners[len(samples)]
                require(cycle_count <= ACTIVE_CPU_LIMIT, f"{label}: owner {owner} took {cycle_count} CPU cycles")
                samples.append(dict(owner=owner, frame=label, active_cpu_cycles=cycle_count, event_ticks=active))
                active = None
    require(len(samples) == len(owners) and active is None, f"{log.name}: incomplete active frames")
    return dict(boot_ff40_writes=[value for _, value in banks], post_handoff_ff40_writes=0, samples=samples)


class Live:
    def __init__(self, remote, run, art, scene):
        self.remote, self.run, self.art, self.scene = remote, run, art, scene
        self.count = 0
        self.owners = []
        self.buffers = {}

    def write(self, name, value):
        raw = bytes((value,)) if isinstance(value, int) else bytes(value)
        self.remote.write(self.run[name], raw)

    def frames(self, label, keys, count=1, trace=False):
        remote, run, scene = self.remote, self.run, self.scene
        self.write("INPUT_OVERRIDE", 0 if keys is None else 0x80 | keys)
        keys = keys or 0
        for _ in range(count):
            self.count += 1
            owner = self.count % 2
            current = f"{label}/{self.count}"
            scene.step(keys)
            if trace:
                require(remote.monitor("trace 1") == "OK", "trace enable failed")
                self.owners.append(("AB"[owner], current))
            remote.point(run["frame_render_end"])
            remote.stop_at(run["frame_render_end"])
            require(pages(remote) == expected_map(owner, 0x3F), f"{current}: BACK or PAR7 mapping")
            require(read_value(remote, run, "FB_RENDER_PENDING") == b"\x01", f"{current}: frame not published")
            check_game_state(remote, run, scene, current)
            require(read_value(remote, run, "INPUT_HELD")[0] == keys, f"{current}: shared input latch")
            self.buffers["AB"[owner]] = framebuffer(remote, owner, self.art.frame(scene), current)
            remote.point(run["frame_render_end"], False)
            remote.stop_at(run["game_committed"], "s")
            if trace:
                require(remote.monitor("trace 0") == "OK", "trace disable failed")
            registers = remote.stop_at(run["vbord_offset_write"] + 3)
            require(registers["a"] == (0xA0, 0xB4)[owner], f"{current}: wrong $FF9D commit")
            remote.stop_at(run["phase3_loop"])
            state = read_state(remote, run)
            require(state["FRAMES"] == state["FB_COMMIT_SEQ"] == state["FB_SIM_SEQ"] == self.count
                    and state["FB_FRONT_ID"] == owner and state["FB_BACK_ID"] == owner ^ 1
                    and not any(state[field] for field in ("FB_MISSED_COMMITS", "FB_RENDER_PENDING", "RUNTIME_ERROR")),
                    f"{current}: frame handshake differs: {state}")

    def score_setup(self, score, high):
        self.write("SCORE_1P", bytes.fromhex(f"{score:06d}"))
        self.write("SCORE_HI", bytes.fromhex(f"{high:06d}"))
        for row, value in ((3, score), (7, high)):
            digits = bytes(component for digit in f"{value:06d}" for component in (int(digit), 3))
            self.remote.write(self.run["HUD"] + row * 14, digits)

    def report(self):
        return dict(frames=self.count, buffers=self.buffers, final_score=self.scene.score,
                    high_score=self.scene.high, eggs=self.scene.eggs, missed_commits=0)


@contextmanager
def live_scene(binary, art, name, payloads, seed=SEEDS[0], fixture=None, prove_bytes=False):
    boot, run = symbols("bootstrap"), symbols("resident")
    reference = arcade_maze(seed)
    with xroar(binary, ROM, name, trace_options(boot), phase=3) as (remote, log):
        halt = boot["LOADER_RAM"] + boot["boot_halt"] - boot["loader_start"]
        for address in (halt, run["runtime_fault_halt"], run["phase3_seed_ready"],
                        run["phase3_maze_ready"], run["phase3_loop"]):
            remote.point(address)
        remote.stop_at(run["phase3_seed_ready"])
        if seed != SEEDS[0]:
            remote.write(run["MAZE_SEED"], seed.to_bytes(2, "big"))
        remote.stop_at(run["phase3_maze_ready"])
        grid = read_value(remote, run, "GRID", 195)
        require(grid == reference[0], f"XRoar seed {seed:04x}: grid differs")
        require(read_value(remote, run, "PLAYER_X", 2) == bytes(reference[1]), f"XRoar seed {seed:04x}: spawn differs")
        require(int.from_bytes(read_value(remote, run, "MAZE_SEED", 2), "big") == reference[2],
                f"XRoar seed {seed:04x}: final RNG differs")
        scene = fixture or Scene(bytearray(grid), reference[1])
        live = Live(remote, run, art, scene)
        if fixture:
            live.write("GRID", scene.board)
            live.write("PLAYER_X", scene.player)
        if scene.score or scene.high:
            remote.point(run["game_actors"])
            remote.stop_at(run["game_actors"])
            live.score_setup(scene.score, scene.high)
            remote.point(run["game_actors"], False)
        regs = remote.stop_at(run["phase3_loop"])
        require(regs["dp"] == 0 and regs["sp"] == 0x1FFE and remote.read(0, 8) == BOOT_OK,
                "initial GMC boot proof, stack or direct page mismatch")
        require(pages(remote) == expected_map(1, 0x3F), "initial B mapping differs")
        if prove_bytes:
            for page, payload in payloads.items():
                address = 0xC000 if page == 0x3E else 0xE000
                if address == 0xE000:
                    remote.write(0xFFA7, bytes((page,)))
                require(remote.read(address, len(payload)) == payload, f"live page {page:02x} differs from ROM")
            remote.write(0xFFA7, b"\x34")
            expected_vector = b"\x7e" + run["vbord_irq"].to_bytes(2, "big")
            require(remote.read(0xFEF7, 3) == expected_vector and remote.read(0xFFF8, 2) == b"\xfe\xf7",
                    "fixed IRQ vector missing with state ledger scoped")
            remote.write(0xFFA7, b"\x3f")
        require(bytes(value & 63 for value in remote.read(0xFFB0, 16)) == art.palette, "Act 1 palette")
        initial = art.frame(scene)
        live.buffers["B"] = framebuffer(remote, 1, initial, f"{name} hydration")
        remote.write(0xFFA1, bytes(range(0x28, 0x2D)))
        live.buffers["A"] = framebuffer(remote, 0, initial, f"{name} hydration")
        remote.write(0xFFA1, bytes(range(0x2D, 0x32)))
        remote.point(0xFF40, kind=2)
        remote.point(0xFF9D, kind=2)
        yield live, reference
    live.timing = trace_result(log, boot, run, live.owners)


def arcade_parity(binary, art, payloads):
    receipts = []
    for index, seed in enumerate(SEEDS):
        with live_scene(binary, art, f"seed-{seed:04x}", payloads, seed=seed, prove_bytes=index == 0) as (live, ref):
            if index == 0:
                live.frames("physical-keyboard-idle", None, trace=True)
                live.frames("generated-maze", 1 << UP, count=4, trace=True)
                require(live.scene.player == (128, 92), "default generated maze is not playable")
            receipts.append(dict(seed=f"{seed:04x}", cells=len(ref[0]), spawn=ref[1],
                                 final_rng=f"{ref[2]:04x}", random_calls=ref[-1], bytes_sha256=sha256(ref[0]),
                                 buffers=live.buffers))
    return receipts


def movement_test(live):
    for direction, count, target in ((RIGHT, 1, (80, 80)), (UP, 4, (80, 76)), (RIGHT, 4, (80, 80)),
                                     (LEFT, 4, (76, 80)), (DOWN, 4, (80, 80)), (DOWN, 16, (80, 96)),
                                     (RIGHT, 16, (96, 96)), (LEFT, 16, (80, 96)), (UP, 16, (80, 80))):
        live.frames("move", 1 << direction, count)
        require(live.scene.player == target, f"movement/alignment checkpoint {target}")


def bottom_slide_test(live):
    right = 1 << RIGHT
    live.frames("bottom-slide", PUSH | right, trace=True)
    scene = live.scene
    require(scene.tile((13, 12)) == EMPTY and scene.slide.pixel == (211, 192), "slide launch did not move 3 pixels")
    live.frames("bottom-slide", PUSH | right, count=5, trace=True)
    require(scene.slide is None and scene.tile((14, 12)) == ICE, "bottom-row slide did not settle on last column")
    live.frames("held-push", PUSH | right, count=13)
    require(scene.player == (208, 192) and scene.tile((14, 12)) == ICE, "held Push retriggered")
    live.frames("push-release", 0)
    live.frames("break-ice", PUSH | right)
    for stage in range(8):
        require(scene.tile((14, 12)) == BREAK + stage, f"ice disintegration stage {stage}")
        live.frames("break-ice", 0, count=3)
    require(scene.score == scene.high == 30 and scene.tile((14, 12)) == EMPTY, "ordinary ice award/removal")


def slide_collision_test(live):
    scene = live.scene
    scene.slide = Slide(ICE, (65, 64), RIGHT)
    live.write("SLIDE_KIND", (ICE, 65, 64, RIGHT))
    live.frames("approach-occupied-lane", 1 << LEFT, count=6, trace=True)
    require(scene.player == (96, 64) and scene.slide is None and scene.tile((5, 4)) == ICE,
            "Pengo entered the swept cell of a moving block")


def egg_test(live):
    live.frames("break-egg", PUSH | (1 << RIGHT))
    live.frames("break-egg", PUSH | (1 << RIGHT), count=24)
    scene = live.scene
    require(scene.score == scene.high == 500 and scene.eggs == 5 and scene.popup[0] == "score_500"
            and scene.tile((6, 6)) == EMPTY, "egg reserve, score, popup or removal")
    scene.lives = 2
    live.write("LIVES", scene.lives)
    live.frames("egg-replay", 0, count=2, trace=True)


def diamond_test(live, direction, expected_points):
    live.frames("push-diamond", PUSH | (1 << direction), count=6, trace=True)
    scene = live.scene
    if not expected_points:
        require(scene.slide is None and scene.tile((6, 6)) == DIAMOND and scene.score == 0,
                "backed diamond did not survive")
        return
    require(scene.score == scene.high == expected_points and scene.bonus_stun and scene.bonus_paid
            and scene.popup[0] == f"score_{expected_points}", "diamond lineup award or stun flag")
    live.frames("diamond-flash-and-popup", 0, count=48)
    require(scene.score == expected_points and not scene.popup and not scene.flash and scene.bonus_stun,
            "diamond lineup re-awarded or did not restore normal pixels")


def wall_test(live, direction):
    live.frames("wall-shake", PUSH | (1 << direction), trace=True)
    require(live.scene.wall == (direction ^ 2, 24), "wall contact metadata")
    live.frames("wall-shake", PUSH | (1 << direction), count=24, trace=True)
    require(live.scene.wall is None and not any(live.scene.wall_phases), "wall did not reset after 24 frames")


def stress_test(live, owner, corner=False):
    if owner == "A":
        live.frames("advance-to-owner-A", 0)
    scene = live.scene
    cell = (10, 7)
    scene.breaking = (cell, EGG, 1)
    scene.wall = (2, 1) if corner else (1, 21)
    scene.slide = Slide(ICE, (48, 64), RIGHT)
    live.write("BREAK_TICKS", (1, index_of(cell), EGG))
    live.write("WALL_TICKS", scene.wall[::-1])
    live.write("SLIDE_KIND", (ICE, 48, 64, RIGHT))
    if corner:
        live.frames("two-wall-corner-slide-egg-hud", PUSH | (1 << LEFT), trace=True)
    else:
        live.frames("simultaneous-odd-slide-walk-egg-wall-hud", 1 << RIGHT, trace=True)
    require(live.owners[-1][0] == owner and scene.player == ((0, 0) if corner else (65, 48))
            and scene.slide.pixel == (51, 64) and scene.score == scene.high == 100000 and scene.eggs == 5
            and scene.wall == ((0, 24) if corner else (1, 20)),
            "stress frame did not combine walk, slide, break, wall and BCD updates")
    live.frames("stress-dirty-replay", 1 << RIGHT, count=2, trace=True)


def gameplay(binary, art, payloads):
    scenarios = []
    for owner in "AB":
        for corner, name, player in ((False, "worst-case", (4, 3)), (True, "corner-transition", (0, 0))):
            stress = make_scene(player, [(10, 7, BREAK + 7)])
            stress.score = stress.high = 99500
            scenarios.append((f"{name}-{owner}", stress, stress_test, (owner, corner)))
    scenarios += [
        ("movement", make_scene((5, 5), [(6, 5, ICE)]), movement_test, ()),
        ("bottom-slide-break-and-held-push", make_scene((12, 12), [(13, 12, ICE)]), bottom_slide_test, ()),
        ("slide-collision", make_scene((6, 4), []), slide_collision_test, ()),
        ("egg-break", make_scene((5, 6), [(6, 6, EGG), (7, 6, ICE)]), egg_test, ()),
        ("backed-diamond", make_scene((5, 6), [(6, 6, DIAMOND), (7, 6, ICE)]), diamond_test, (RIGHT, 0)),
        ("interior-vertical-line", make_scene((2, 6), [(4, 4, DIAMOND), (4, 5, DIAMOND),
                                                        (3, 6, DIAMOND), (5, 6, ICE)]), diamond_test, (RIGHT, 10000)),
        ("wall-horizontal-line", make_scene((8, 10), [(6, 12, DIAMOND), (7, 12, DIAMOND),
                                                        (8, 11, DIAMOND)]), diamond_test, (DOWN, 5000)),
    ]
    for direction, player in enumerate(((6, 0), (6, 12), (0, 6), (14, 6))):
        scenarios.append((f"wall-{direction}", make_scene(player, []), wall_test, (direction,)))
    results = {}
    for name, scene, check, arguments in scenarios:
        with live_scene(binary, art, name, payloads, fixture=scene) as (live, _):
            check(live, *arguments)
        results[name] = dict(**live.report(), timing=live.timing)
        print(f"PASS: {name}, {live.count} pixel-exact commits", flush=True)
    return results


def main():
    verify_phase1.BUILD = BUILD
    verify_phase1.ROM = ROM
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--xroar", default="xroar")
    parser.add_argument("--mame", default="mame")
    parser.add_argument("--mame-rompath", type=Path, default=Path.home() / "mame/roms")
    args = parser.parse_args()
    rompath = args.mame_rompath.resolve()
    RECEIPT.unlink(missing_ok=True)
    result = dict(status="fail")
    try:
        rom = ROM.read_bytes()
        manifest = json.loads((BUILD / "pengo-gmc-manifest.json").read_text())
        require(manifest.get("game_phase") == 3, "build the playable game before verifying")
        payloads = rom_payloads(rom, manifest)
        result["rom_sha256"] = sha256(rom)
        result["base_commit"] = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, cwd=ROOT).strip()
        result["capacity"] = dict(resident_bytes=len(payloads[0x3E]), resident_limit=8192, rom_bytes=len(rom),
                                  scoped_page_limit=7680, bank_occupied_bytes=manifest["bank_occupied_bytes"],
                                  bank_free_bytes=manifest["bank_free_bytes"],
                                  scoped_state_bytes=symbols("resident")["SCOPE_STATE_BYTES"],
                                  rom_readable_free_bytes=manifest["rom_readable_free_bytes"],
                                  phase5_audio_reserve_bytes=manifest["phase5_audio_reserve_bytes"],
                                  rom_free_after_audio_reserve=manifest["rom_free_after_audio_reserve"])
        result["mame_version"] = subprocess.check_output([args.mame, "-version"], text=True).splitlines()[0]
        result["xroar_version"] = subprocess.check_output([args.xroar, "--version"], text=True).splitlines()[0]
        require(result["mame_version"].startswith("0.220 "), "MAME 0.220 is required")
        require(result["xroar_version"].startswith("XRoar 1.10"), "XRoar 1.10 with calibrated trace is required")
        art = Art(payloads, manifest)
        result["maze"] = dict(mame=mame_arcade(args.mame, rompath, SEEDS[0], arcade_maze(SEEDS[0])),
                              xroar=arcade_parity(args.xroar, art, payloads))
        print(f"PASS: {len(SEEDS)} seeded boards and one Z80 arcade trace", flush=True)
        result["gameplay"] = gameplay(args.xroar, art, payloads)
        result["gameplay_commits"] = sum(scene["frames"] for scene in result["gameplay"].values())
        samples = [sample for scene in result["gameplay"].values() for sample in scene["timing"]["samples"]]
        peaks = {owner: max(sample["active_cpu_cycles"] for sample in samples if sample["owner"] == owner)
                 for owner in "AB"}
        result["cycle_budget"] = dict(peak_cpu_cycles=peaks, active_limit=ACTIVE_CPU_LIMIT, hard_limit=29666,
                                      event_ticks_per_cpu_cycle=8, nop_calibration_event_ticks=16)
        print(f"PASS: calibrated active CPU peaks {peaks} / {ACTIVE_CPU_LIMIT}", flush=True)
        boot, run = symbols("bootstrap"), symbols("resident")
        alias = alias_fixture(boot, rom, phase=3)
        result["mame_gmc"] = verify_mame(args.mame, rompath, alias, boot, run, rom, phase=3)
        print("PASS: MAME $FF40 boot, $FF44 mirror rejection", flush=True)
        result["mame_keyboard"] = mame_keyboard(args.mame, rompath, run)
        print("PASS: MAME arrows, Space and Z through PIA1 without override", flush=True)
        for phase in (1, 2):
            subprocess.run(["bash", "scripts/build.sh", f"verify-phase{phase}", "--xroar", args.xroar,
                            "--mame", args.mame, "--mame-rompath", str(rompath)], check=True, cwd=ROOT)
        phase2 = json.loads((BUILD.parent / "phase2/phase2-verification.json").read_text())
        result["regressions"] = dict(verify_phase1="pass", verify_phase2="pass", **phase2["regressions"])
        result["status"] = "pass"
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        result["error"] = str(error)
        raise SystemExit(f"Phase 3 verification failed: {error}") from error
    finally:
        RECEIPT.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
