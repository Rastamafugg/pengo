#!/usr/bin/env python3
"""Read per-frame sprite states from retained MAME RAM/register captures."""
from __future__ import annotations

from pathlib import Path
import re

from PIL import Image

FRAME_BYTES = 4096


def capture_available(capture_dir):
    capture_dir = Path(capture_dir)
    ram = capture_dir / "ram.bin"
    events = capture_dir / "events.tsv"
    if ram.exists() != events.exists():
        raise ValueError("{}: raw MAME capture needs both ram.bin and events.tsv".format(capture_dir))
    return ram.exists()


def read_register_events(path):
    result = {}
    for line in Path(path).read_text().splitlines():
        match = re.match(r"(\d+)\t([LP]) ([0-9A-F]+) ([0-9A-F]+)", line)
        if match:
            result.setdefault(int(match.group(1)), []).append(
                (match.group(2), int(match.group(3), 16), int(match.group(4), 16)))
    return result


def visible_sprites(data, latches, positions, atlas, intermission=False):
    """Decode visible actor states using the capture analyzer's sprite projection."""
    actors = {}
    for off in (14, 12, 10, 8, 6, 4, 2, 0):
        packed = data[0xFF0 + off]
        code = (packed >> 2) + 64 * latches[7]
        palette = (data[0xFF1 + off] & 31) + 32 * latches[6] + 64 * latches[2]
        sx, sy = 272 - positions[off + 1], positions[off] - 31
        x, y = 224 - sy - 16, sx
        index = palette * 128 + code
        cell = atlas.crop(((index % 64) * 16, (index // 64) * 16,
                           (index % 64) * 16 + 16, (index // 64) * 16 + 16))
        bbox = cell.getbbox()
        if bbox is None or x + 16 <= 0 or x >= 224:
            continue
        if intermission:
            if y < 100 or y >= 272 or bbox[1] + y >= 272 or bbox[3] + y <= 16:
                continue
        elif y + 16 <= 0 or y >= 288:
            continue
        actors[off // 2] = {"slot": off // 2, "code": code, "palette": palette,
                            "x": x, "y": y,
                            "flip_x": int(bool(packed & 2)),
                            "flip_y": int(bool(packed & 1))}
    return actors


def load_actor_frames(capture_dir, frame_numbers, intermission=False):
    """Return visible sprite states for requested 1-based frames, or None without a capture."""
    capture_dir = Path(capture_dir)
    if not capture_available(capture_dir):
        return None
    wanted = set(int(frame) for frame in frame_numbers)
    if not wanted:
        return {}
    ram_path = capture_dir / "ram.bin"
    byte_count = ram_path.stat().st_size
    if byte_count % FRAME_BYTES:
        raise ValueError("{}: MAME RAM trace is not a whole number of frames".format(ram_path))
    frame_count = byte_count // FRAME_BYTES
    if min(wanted) < 1 or max(wanted) > frame_count:
        raise ValueError("{}: MAME RAM trace lacks requested frames {}-{}".format(
            ram_path, min(wanted), max(wanted)))
    events = read_register_events(capture_dir / "events.tsv")
    atlas = Image.open(Path(__file__).resolve().parents[1] /
                       "assets/arcade/sprites_all_colors.png").convert("RGBA")
    latches, positions = [0] * 8, [0] * 16
    states = {}
    with ram_path.open("rb") as source:
        for frame in range(1, max(wanted) + 1):
            for kind, address, value in events.get(frame, []):
                if kind == "L":
                    latches[address - 0x9040] = value & 1
                else:
                    positions[address - 0x9020] = value
            data = source.read(FRAME_BYTES)
            if frame in wanted:
                states[frame] = visible_sprites(data, latches, positions, atlas, intermission)
    return states
