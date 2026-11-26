#!/usr/bin/env python3
"""Extract editable CoCo path evidence from MAME's per-frame RAM/register trace."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
FRAME_BYTES = 4096
ARCADE_SCREENS = ("attract-thanks", "attract-title", "attract-curtain", "attract-demo")
ATTRACT_WINDOWS = {"attract-thanks", "attract-title", "attract-curtain", "attract-demo"}


def source_grid(name):
    root = ET.parse(ROOT / "tiled" / (name + ".tmx")).getroot()
    flat = [int(value) for value in root.find("layer/data").text.replace("\n", "").split(",")]
    if len(flat) != 28 * 36:
        raise ValueError("{}: source map is not 28x36".format(name))
    return flat


def decode_grid(data, latches):
    """Decode the driver's 36x28 tilemap using the same address transform as export_screens."""
    result = []
    for y in range(36):
        for x in range(28):
            col, row = y, 27 - x
            rr, cc = row + 2, col - 2
            offset = rr + ((cc & 31) << 5) if cc & 32 else cc + (rr << 5)
            code = data[offset] + 256 * latches[7]
            attr = (data[1024 + offset] & 31) + 32 * latches[6] + 64 * latches[2]
            result.append(attr * 512 + code + 1)
    return result


def read_register_events(path):
    result = {}
    for line in path.read_text().splitlines():
        match = re.match(r"(\d+)\t([LP]) ([0-9A-F]+) ([0-9A-F]+)", line)
        if match:
            result.setdefault(int(match.group(1)), []).append(
                (match.group(2), int(match.group(3), 16), int(match.group(4), 16)))
    return result


def sprite_states(data, latches, positions, atlas):
    actors = []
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
        if bbox is None or x + 16 <= 0 or x >= 224 or y + 16 <= 0 or y >= 288:
            continue
        actors.append({"slot": off // 2, "code": code, "palette": palette, "x": x, "y": y,
                       "flip_x": bool(packed & 2), "flip_y": bool(packed & 1)})
    return actors


def scene_segments(classified):
    segments = []
    active = None
    for frame, name, mismatches in classified:
        if name != active:
            if active is not None:
                segments[-1]["end_frame"] = frame - 1
            if name is not None:
                segments.append({"screen": name, "start_frame": frame, "end_frame": frame,
                                 "max_mismatched_cells": mismatches})
            active = name
        elif name is not None:
            segments[-1]["end_frame"] = frame
            segments[-1]["max_mismatched_cells"] = max(segments[-1]["max_mismatched_cells"], mismatches)
    return segments


def append_track_frame(track, frame, state):
    position = [frame, state["x"], state["y"]]
    pose = [frame, state["code"], state["palette"], int(state["flip_x"]), int(state["flip_y"])]
    if not track["positions"] or track["positions"][-1][1:] != position[1:]:
        track["positions"].append(position)
    if not track["poses"] or track["poses"][-1][1:] != pose[1:]:
        track["poses"].append(pose)


def compress_positions(points):
    """Run-length exact constant-velocity runs without losing frame samples."""
    if len(points) < 2:
        return {"start": points[0] if points else None, "segments": []}
    segments = []
    index = 0
    while index < len(points) - 1:
        first, second = points[index], points[index + 1]
        delta = [second[i] - first[i] for i in range(3)]
        end = index + 1
        while end + 1 < len(points):
            candidate = [points[end + 1][i] - points[end][i] for i in range(3)]
            if candidate != delta:
                break
            end += 1
        segments.append([first[0], first[1], first[2], points[end][0],
                         points[end][1], points[end][2], delta[0], delta[1], delta[2]])
        index = end
    return {"start": points[0], "segments": segments}


def compact_track(track):
    result = dict(track)
    result["position_runs"] = compress_positions(result.pop("positions", []))
    return result


def compact_cell_changes(events):
    """Store only cell additions/removals instead of repeating whole screens."""
    previous = set()
    compact = []
    for event in events:
        current = set(tuple(cell) for cell in event.get("cells", []))
        compact.append({"frame": event["frame"],
                        "added": [list(cell) for cell in sorted(current - previous)],
                        "removed": [list(cell) for cell in sorted(previous - current)]})
        previous = current
    return compact


def tile_code(gid):
    return (gid - 1) % 512 if gid else 0


def maze_region(grid):
    return [list(grid[y * 28 + x] for x in range(1, 27)) for y in range(4, 34)]


def maze_grid_hash(grid):
    encoded = json.dumps(grid, separators=(",", ":")).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def block_anchors(grid, codes):
    by_position = {(x, y): tile_code(grid[y * 28 + x])
                   for y in range(4, 34) for x in range(1, 27)}
    expected = list(codes)
    return sorted((x, y) for (x, y), code in by_position.items()
                  if code == expected[0] and
                  [by_position.get(point) for point in
                   ((x, y), (x + 1, y), (x, y + 1), (x + 1, y + 1))] == expected)


def coco_block_cell(x, y):
    """Project an arcade 8x8 cell into the rotated CoCo 15x13 block grid."""
    block_x, block_y = 14 - ((y - 4) // 2), (x - 1) // 2
    sub_x, sub_y = 1 - ((y - 4) % 2), (x - 1) % 2
    return [block_x, block_y, sub_x, sub_y]


def coco_block_anchor(x, y):
    return [14 - ((y - 4) // 2), (x - 1) // 2]


def demo_maze_changes(previous_grid, current_grid, frame):
    changes = []
    event_kinds = set()
    for y in range(4, 34):
        for x in range(1, 27):
            old_gid = previous_grid[y * 28 + x]
            new_gid = current_grid[y * 28 + x]
            if old_gid == new_gid:
                continue
            old_code, new_code = tile_code(old_gid), tile_code(new_gid)
            if old_code in (24, 25, 26, 27) or new_code in (24, 25, 26, 27):
                kind = "ice-cell-change"
            elif old_code in (28, 29, 30, 31) or new_code in (28, 29, 30, 31):
                kind = "diamond-cell-change"
            else:
                kind = "terrain-cell-change"
            event_kinds.add(kind)
            changes.append(coco_block_cell(x, y) + [old_gid, new_gid])

    previous_ice = set(block_anchors(previous_grid, (24, 25, 26, 27)))
    current_ice = set(block_anchors(current_grid, (24, 25, 26, 27)))
    removed_ice = sorted(previous_ice - current_ice)
    added_ice = sorted(current_ice - previous_ice)
    if removed_ice and added_ice:
        event_kinds.add("ice-block-slide")
    elif removed_ice:
        event_kinds.add("ice-block-break")
    elif added_ice:
        event_kinds.add("ice-block-appears")

    previous_diamonds = set(block_anchors(previous_grid, (28, 29, 30, 31)))
    current_diamonds = set(block_anchors(current_grid, (28, 29, 30, 31)))
    added_diamonds = sorted(current_diamonds - previous_diamonds)
    removed_diamonds = sorted(previous_diamonds - current_diamonds)
    if added_diamonds or removed_diamonds:
        event_kinds.add("diamond-move")
    if not changes and not removed_ice and not added_ice and not added_diamonds and not removed_diamonds:
        return None
    return {"frame": frame, "event_kinds": sorted(event_kinds), "changes": changes,
            "ice_blocks_added": [coco_block_anchor(*point) for point in added_ice],
            "ice_blocks_removed": [coco_block_anchor(*point) for point in removed_ice],
            "diamond_blocks_added": [coco_block_anchor(*point) for point in added_diamonds],
            "diamond_blocks_removed": [coco_block_anchor(*point) for point in removed_diamonds],
            "coordinate_space": "rotated CoCo 15x13 block grid with 2x2 subcells"}


def gime_rgb_code(rgb):
    levels = [min(3, max(0, int(round(value / 85.0)))) for value in rgb]
    r, g, b = levels
    return ((r >> 1) << 5) | ((g >> 1) << 4) | ((b >> 1) << 3) | \
        ((r & 1) << 2) | ((g & 1) << 1) | (b & 1)


def northern_lights_cycle(ram, frame_events, frame_count, start_frame, end_frame):
    palette = json.loads((ROOT / "assets/arcade/palette.json").read_text())
    lookup = json.loads((ROOT / "assets/arcade/color_lookup.json").read_text())
    latches = [0] * 8
    changes = []
    previous_attribute = None
    for frame in range(1, end_frame + 1):
        for kind, address, value in frame_events.get(frame, []):
            if kind == "L":
                latches[address - 0x9040] = value & 1
        if frame < start_frame:
            continue
        offset = (frame - 1) * FRAME_BYTES
        grid = decode_grid(ram[offset:offset + FRAME_BYTES], latches)
        attribute = (grid[0] - 1) // 512 if grid[0] else 0
        if attribute != previous_attribute:
            changes.append([frame, attribute])
            previous_attribute = attribute

    palette_entries = {}
    for attribute in range(112, 128):
        indices = lookup[attribute]
        colors = [palette[index] for index in indices]
        palette_entries[str(attribute)] = {
            "mame_palette_indices": indices,
            "arcade_rgb": colors,
            "gime_rgb_codes": [gime_rgb_code(color) for color in colors],
        }
    steps = []
    for index, (frame, attribute) in enumerate(changes):
        next_frame = changes[index + 1][0] if index + 1 < len(changes) else end_frame + 1
        entry = palette_entries.get(str(attribute), {
            "mame_palette_indices": [], "arcade_rgb": [], "gime_rgb_codes": []})
        steps.append({"frame": frame, "attribute": attribute,
                      "duration_frames": next_frame - frame,
                      "mame_palette_indices": entry["mame_palette_indices"],
                      "arcade_rgb": entry["arcade_rgb"],
                      "gime_rgb_codes": entry["gime_rgb_codes"]})
    durations = [step["duration_frames"] for step in steps[:-1]]
    normal = [value for value in durations if 40 <= value <= 60]
    fade = [value for value in durations if value <= 12]
    return {"source": "MAME 0.220 per-frame character tile RAM; color_lookup.json and palette.json",
            "start_frame": start_frame, "end_frame": end_frame,
            "frame_rate": "2000/33 Hz",
            "cycling_character_color_attributes": list(range(112, 128)),
            "step_timing_frames": [step["duration_frames"] for step in steps],
            "normal_step_period_frames_observed": sorted(set(normal)),
            "exit_fade_step_period_frames_observed": sorted(set(fade)),
            "palette_entries": palette_entries, "steps": steps}


def post_credit_push_trace(atlas):
    capture = ROOT / "build/credit-loop-probe"
    ram_path = capture / "ram.bin"
    events_path = capture / "events.tsv"
    manifest_path = capture / "manifest.json"
    start_frame, end_frame = 4805, 4900
    if not ram_path.exists() or not events_path.exists() or not manifest_path.exists():
        raise ValueError("missing build/credit-loop-probe MAME trace for post-credit Pengo push loop")
    ram = ram_path.read_bytes()
    if len(ram) % FRAME_BYTES or end_frame > len(ram) // FRAME_BYTES:
        raise ValueError("credit-loop-probe does not contain the complete requested frame window")
    frame_events = read_register_events(events_path)
    latches, positions = [0] * 8, [0] * 16
    sprite_rows, tile_rows = [], []
    previous_sprite, previous_target_row = None, None
    source_actor = None
    for frame in range(1, end_frame + 1):
        for kind, address, value in frame_events.get(frame, []):
            if kind == "L":
                latches[address - 0x9040] = value & 1
            else:
                positions[address - 0x9020] = value
        if frame < start_frame:
            continue
        offset = (frame - 1) * FRAME_BYTES
        data = ram[offset:offset + FRAME_BYTES]
        actor = next((row for row in sprite_states(data, latches, positions, atlas)
                      if row["slot"] == 5 and row["palette"] == 11), None)
        if actor is None:
            raise ValueError("Pengo sprite slot 5 is hidden at MAME frame {}".format(frame))
        actor_state = (actor["code"], int(actor["flip_x"]), int(actor["flip_y"]), actor["x"], actor["y"])
        if actor_state != previous_sprite:
            sprite_rows.append([frame, actor["code"], int(actor["flip_x"]), int(actor["flip_y"])])
            previous_sprite = actor_state
        if source_actor is None:
            source_actor = {"slot": 5, "palette": 11, "x": actor["x"], "y": actor["y"]}
        elif (actor["x"], actor["y"]) != (source_actor["x"], source_actor["y"]):
            raise ValueError("post-credit Pengo position moved during the captured push loop")

        grid = decode_grid(data, latches)
        upper = tile_code(grid[14 * 28 + 19]) == ord("N")
        lower = tile_code(grid[15 * 28 + 19]) == ord("N")
        if upper == lower:
            raise ValueError("MAME frame {} does not show exactly one moving N tile".format(frame))
        target_row = 12 if upper else 13
        if target_row != previous_target_row:
            tile_rows.append([frame, target_row])
            previous_target_row = target_row

    down_frames = [row[0] for row in tile_rows if row[1] == 13]
    periods = [right - left for left, right in zip(down_frames, down_frames[1:])]
    steady_periods = periods[1:]
    loop_period = max(set(steady_periods), key=steady_periods.count) if steady_periods else None
    manifest_bytes = manifest_path.read_bytes()
    manifest = json.loads(manifest_bytes)
    return {"start_frame": start_frame, "end_frame": end_frame,
            "frame_rate": "2000/33 Hz", "loop_period_frames": loop_period,
            "observed_down_start_intervals": periods,
            "pose_code_down": 10, "pose_code_up": 11,
            "source_actor": source_actor,
            "sprite_keyframes": [[row[0], row[1], row[2], row[3]] for row in sprite_rows],
            "source_tile": {"character": "N", "cells": {"up": [19, 14], "down": [19, 15]}},
            "push_tile_keyframes": tile_rows,
            "target_tile": {"character": "T", "x": 24, "up_y": 12, "down_y": 13},
            "provenance": {"driver": manifest.get("driver"),
                           "mame_version": manifest.get("mame_version"),
                           "rom_sha256": manifest.get("rom_sha256"),
                           "capture_manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
                           "trace_source": "build/credit-loop-probe/{ram.bin,events.tsv}; ignored raw MAME trace"}}


def diamond_blocks(cells):
    by_position = {(cell[0], cell[1]): cell[2] for cell in cells}
    blocks = []
    for x, y, code in cells:
        if code == 28 and [by_position.get(point) for point in
                           ((x, y), (x + 1, y), (x, y + 1), (x + 1, y + 1))] == [28, 29, 30, 31]:
            blocks.append([x, y])
    return blocks


def trace_intermission_window(capture, atlas, start_frame, end_frame):
    ram = (capture / "ram.bin").read_bytes()
    if len(ram) % FRAME_BYTES or end_frame > len(ram) // FRAME_BYTES:
        raise ValueError("intermission trace does not contain requested odd-clear window")
    events = read_register_events(capture / "events.tsv")
    latches, positions, tracks = [0] * 8, [0] * 16, {}
    snapshot_frame = 2040
    anchor_frame = 1800
    snapshot_grid, snapshot_actors = None, []
    for frame in range(1, end_frame + 1):
        for kind, address, value in events.get(frame, []):
            if kind == "L":
                latches[address - 0x9040] = value & 1
            else:
                positions[address - 0x9020] = value
        if frame < start_frame:
            continue
        start = (frame - 1) * FRAME_BYTES
        frame_data = ram[start:start + FRAME_BYTES]
        if frame == snapshot_frame:
            grid = decode_grid(frame_data, latches)
            snapshot_grid = [grid[y * 28:(y + 1) * 28] for y in range(36)]
        if frame == anchor_frame:
            snapshot_actors = sprite_states(frame_data, latches, positions, atlas)
        for actor in sprite_states(frame_data, latches, positions, atlas):
            track = tracks.setdefault(actor["slot"], {"slot": actor["slot"], "palette": actor["palette"],
                                                          "positions": [], "poses": []})
            append_track_frame(track, frame, actor)
    return {"snapshot_frame": snapshot_frame, "anchor_frame": anchor_frame,
            "snapshot_grid": snapshot_grid,
            "snapshot_actors": snapshot_actors,
            "actors": [tracks[key] for key in sorted(tracks)]}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--capture-dir", type=Path, default=ROOT / "build/coco-sequence-capture")
    parser.add_argument("--out", type=Path, default=ROOT / "assets/coco/screens/scripted-paths.json")
    parser.add_argument("--match-limit", type=float, default=0.38,
                        help="maximum fraction of screen-specific 8x8 cells that may differ")
    args = parser.parse_args()
    capture = args.capture_dir.resolve()
    ram_path, events_path, manifest_path = (capture / name for name in ("ram.bin", "events.tsv", "manifest.json"))
    ram = ram_path.read_bytes()
    if len(ram) % FRAME_BYTES:
        raise ValueError("MAME RAM trace is not a whole number of frames")
    frame_count = len(ram) // FRAME_BYTES
    manifest_bytes = manifest_path.read_bytes()
    capture_manifest = json.loads(manifest_bytes)
    expected = {name: source_grid(name) for name in ARCADE_SCREENS}
    masks = {}
    for name, values in expected.items():
        indexes = []
        for index, gid in enumerate(values):
            y = index // 28
            x = index % 28
            tile_id = ((gid & 0x0FFFFFFF) - 1) % 512 if gid else 32
            if name == "attract-title":
                # The cast, points legend, and SEGA footer stay visible while
                # the logo is wiped in over them.
                include = y >= 14
            elif name == "attract-thanks":
                include = 13 <= y <= 21
            elif name == "attract-curtain":
                # Aurora tiles animate; terrain and shoreline identify the scene.
                include = y >= 8
            else:
                # The maze perimeter is stable while the interior blocks move.
                include = y in (3, 34) or (4 <= y <= 33 and x in (0, 27))
            if include and gid and tile_id != 32:
                indexes.append(index)
        masks[name] = indexes
    events = read_register_events(events_path)
    atlas = Image.open(ROOT / "assets/arcade/sprites_all_colors.png").convert("RGBA")
    latches, positions = [0] * 8, [0] * 16
    classified = []
    latch_history, position_history = [], []
    thanks_cell_first_seen = {}

    for frame in range(1, frame_count + 1):
        for kind, address, value in events.get(frame, []):
            if kind == "L":
                latches[address - 0x9040] = value & 1
            else:
                positions[address - 0x9020] = value
        latch_history.append(bytes(latches))
        position_history.append(bytes(positions))
        start = (frame - 1) * FRAME_BYTES
        data = ram[start:start + FRAME_BYTES]
        grid = decode_grid(data, latches)
        scores = [(sum(1 for index in masks[name] if grid[index] != reference[index]) /
                   float(max(1, len(masks[name]))), name,
                   sum(1 for index in masks[name] if grid[index] != reference[index]))
                  for name, reference in expected.items()]
        mismatch_fraction, scene, mismatches = min(scores)
        label = scene if mismatch_fraction <= args.match_limit else None
        classified.append((frame, label, mismatches))
        for cell_index in masks["attract-thanks"]:
            if cell_index not in thanks_cell_first_seen and grid[cell_index] == expected["attract-thanks"][cell_index]:
                thanks_cell_first_seen[cell_index] = frame
    segments = scene_segments(classified)
    demo_segments = [row for row in segments if row["screen"] == "attract-demo"]
    long_demos = [row for row in demo_segments if row["end_frame"] - row["start_frame"] >= 1000]
    selected_segments = [row for row in segments if row["screen"] == "attract-title"][:1]
    selected_segments += [row for row in segments if row["screen"] == "attract-curtain"][:1]
    if long_demos:
        selected_segments.extend(long_demos[:1])
        second = next((row for row in long_demos if row["start_frame"] > 8000), None)
        if second is not None:
            selected_segments.append(second)

    sequence_names = {}
    demo_counter = 0
    for row in selected_segments:
        if row["screen"] == "attract-title":
            sequence_names[id(row)] = "attract-title"
        elif row["screen"] == "attract-curtain":
            sequence_names[id(row)] = "attract-curtain"
        else:
            demo_counter += 1
            sequence_names[id(row)] = "attract-demo-vert" if demo_counter == 1 else "attract-demo-horiz"

    sequence_rows = []
    for segment in selected_segments:
        label = segment["screen"]
        start, end = segment["start_frame"], segment["end_frame"]
        tracks = {}
        diamond_changes, ice_changes, alignment_events = [], [], []
        diamond_bonus_flash_events = []
        demo_event_by_frame = {}
        start_maze_grid = None
        previous_full_grid = None
        previous_diamonds, previous_ice = None, None
        previous_alignment = None
        snapshot_frame = {"attract-title": 1560, "attract-curtain": 1920,
                          "attract-demo-vert": 3000,
                          "attract-demo-horiz": 9120}[sequence_names[id(segment)]]
        snapshot_grid, snapshot_actors = None, []
        for frame in range(start, end + 1):
            index = frame - 1
            data_start = index * FRAME_BYTES
            data = ram[data_start:data_start + FRAME_BYTES]
            frame_latches = list(latch_history[index])
            frame_positions = list(position_history[index])
            grid = decode_grid(data, frame_latches)
            actors = sprite_states(data, frame_latches, frame_positions, atlas)
            if sequence_names[id(segment)].startswith("attract-demo"):
                if frame == start:
                    start_maze_grid = maze_region(grid)
                else:
                    event = demo_maze_changes(previous_full_grid, grid, frame)
                    if event is not None:
                        demo_event_by_frame[frame] = event
                previous_full_grid = grid
            if frame == snapshot_frame:
                snapshot_grid = [grid[y * 28:(y + 1) * 28] for y in range(36)]
                snapshot_actors = actors
            current = {actor["slot"]: actor for actor in actors}
            for slot, state in current.items():
                track = tracks.setdefault(slot, {"slot": slot, "palette": state["palette"],
                                                   "positions": [], "poses": []})
                append_track_frame(track, frame, state)
            diamonds = [[x, y, (grid[y * 28 + x] - 1) % 512]
                        for y in range(4, 34) for x in range(1, 27)
                        if grid[y * 28 + x] and (grid[y * 28 + x] - 1) % 512 in (28, 29, 30, 31)]
            if diamonds != previous_diamonds:
                diamond_changes.append({"frame": frame, "cells": diamonds})
                previous_diamonds = diamonds
            blocks = diamond_blocks(diamonds)
            row_counts = {}
            column_counts = {}
            for x, y in blocks:
                row_counts[y] = row_counts.get(y, 0) + 1
                column_counts[x] = column_counts.get(x, 0) + 1
            alignment = None
            if max(list(row_counts.values()) or [0]) >= 3:
                alignment = "horizontal"
            elif max(list(column_counts.values()) or [0]) >= 3:
                alignment = "vertical"
            state = (alignment, blocks)
            if alignment and state != previous_alignment:
                alignment_event = {"frame": frame, "arcade_alignment": alignment,
                                   "coco_alignment": "vertical" if alignment == "horizontal" else "horizontal",
                                   "block_cells": blocks}
                alignment_events.append(alignment_event)
                event = demo_event_by_frame.setdefault(frame, {
                    "frame": frame, "event_kinds": [], "changes": [],
                    "ice_blocks_added": [], "ice_blocks_removed": [],
                    "diamond_blocks_added": [], "diamond_blocks_removed": []})
                event["event_kinds"].append("diamond-alignment")
                flash_actor = next((actor for actor in actors
                                    if actor["slot"] == 6 and actor["palette"] == 9), None)
                if flash_actor is not None:
                    observation = {"frame": frame,
                                   "block_cells": blocks,
                                   "sprite": {key: flash_actor[key] for key in
                                              ("slot", "palette", "code", "x", "y", "flip_x", "flip_y")},
                                   "evidence": "three or more MAME diamond-block anchors are aligned while palette-9 sprite slot 6 is visible; sprite role remains unassigned"}
                    diamond_bonus_flash_events.append(observation)
                    event["event_kinds"].append("diamond-bonus-flash-observation")
                    event["flash_observation"] = observation
            previous_alignment = state
            ice = [[x, y, (grid[y * 28 + x] - 1) % 512]
                   for y in range(4, 34) for x in range(1, 27)
                   if grid[y * 28 + x] and (grid[y * 28 + x] - 1) % 512 in (24, 25, 26, 27)]
            if ice != previous_ice:
                ice_changes.append({"frame": frame, "cells": ice})
                previous_ice = ice
        if sequence_names[id(segment)].startswith("attract-demo"):
            end_index = (end - 1) * FRAME_BYTES
            terminal_grid = decode_grid(ram[end_index:end_index + FRAME_BYTES],
                                        list(latch_history[end - 1]))
            end_event = demo_event_by_frame.setdefault(end, {
                "frame": end, "event_kinds": [], "changes": [],
                "ice_blocks_added": [], "ice_blocks_removed": [],
                "diamond_blocks_added": [], "diamond_blocks_removed": []})
            end_event["event_kinds"].append("demo-end")
            end_event["terminal_maze_grid_sha256"] = maze_grid_hash(maze_region(terminal_grid))
            for event in demo_event_by_frame.values():
                event["event_kinds"] = sorted(set(event["event_kinds"]))
            demo_events = [demo_event_by_frame[frame] for frame in sorted(demo_event_by_frame)]
        else:
            terminal_grid = None
            demo_events = []
        sequence_rows.append({"id": sequence_names[id(segment)],
                              "screen": label, "start_frame": start, "end_frame": end,
                              "frame_rate": "2000/33 Hz",
                              "actors": [compact_track(tracks[key]) for key in sorted(tracks)],
                              "snapshot_frame": snapshot_frame,
                              "snapshot_grid": snapshot_grid, "snapshot_actors": snapshot_actors,
                              "diamond_cell_changes": compact_cell_changes(diamond_changes),
                              "diamond_alignment_events": alignment_events,
                              "ice_cell_changes": compact_cell_changes(ice_changes),
                              **({"start_maze_grid": start_maze_grid,
                                 "start_maze_grid_sha256": maze_grid_hash(start_maze_grid),
                                 "terminal_maze_grid_sha256": maze_grid_hash(maze_region(terminal_grid)),
                                 "demo_block_events": demo_events,
                                 "diamond_bonus_flash_events": diamond_bonus_flash_events}
                                if sequence_names[id(segment)].startswith("attract-demo") else {})})

    provenance = {"driver": capture_manifest.get("driver", "pengo"),
                  "mame_version": capture_manifest.get("mame_version"),
                  "rom_sha256": capture_manifest.get("rom_sha256"),
                  "capture_manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
                  "frame_rate": capture_manifest.get("frame_rate", "2000/33 Hz"),
                  "capture_frames": frame_count,
                  "capture_input_plan": capture_manifest.get("input_plan"),
                  "trace_source": "build/coco-sequence-capture/{ram.bin,events.tsv}; ignored raw MAME trace"}
    intermission_dir = ROOT / "build/intermission-probe"
    intermission_file = intermission_dir / "intermission-actors.json"
    intermission_manifest = intermission_dir / "manifest.json"
    intermission_data = json.loads(intermission_file.read_text()) if intermission_file.exists() else None
    intermission_tracks = {}
    if intermission_data is not None:
        for act_name, act_data in intermission_data.get("acts", {}).items():
            intermission_tracks[act_name] = {
                "window_frames": act_data["window_frames"],
                "visible_actor_frames": act_data["visible_actor_frames"],
                "actors": [{"slot": int(slot), "palette": track["palette"],
                            "position_runs": compress_positions(track["positions"]),
                            "poses": track["sprite_frames"]}
                           for slot, track in sorted(act_data["actor_tracks"].items(), key=lambda item: int(item[0]))]}
    odd_trace = trace_intermission_window(intermission_dir, atlas, 1500, 2123) \
        if (intermission_dir / "ram.bin").exists() else {"actors": []}
    odd_act_actors = [compact_track(track) for track in odd_trace.get("actors", [])]
    mame_paths = {"intermissions": intermission_tracks,
                  "odd_act_clear": {"window_frames": [1500, 2123],
                                    "snapshot_frame": odd_trace.get("snapshot_frame"),
                                    "anchor_frame": odd_trace.get("anchor_frame"),
                                    "snapshot_grid": odd_trace.get("snapshot_grid"),
                                    "snapshot_actors": odd_trace.get("snapshot_actors", []),
                                    "actors": odd_act_actors}}
    if intermission_manifest.exists():
        source_manifest_bytes = intermission_manifest.read_bytes()
        mame_paths["intermission_provenance"] = {
            "mame_version": json.loads(source_manifest_bytes).get("mame_version"),
            "rom_sha256": json.loads(source_manifest_bytes).get("rom_sha256"),
            "capture_manifest_sha256": hashlib.sha256(source_manifest_bytes).hexdigest(),
            "actors_trace_sha256": hashlib.sha256(intermission_file.read_bytes()).hexdigest()
            if intermission_file.exists() else None,
            "trace_source": "build/intermission-probe/{ram.bin,events.tsv}; ignored raw MAME trace"}
    thanks_reveal = []
    for cell_index, first_frame in sorted(thanks_cell_first_seen.items()):
        row, column = divmod(cell_index, 28)
        thanks_reveal.append([first_frame, row, column, expected["attract-thanks"][cell_index]])
    aurora_cycle = northern_lights_cycle(ram, events, frame_count, 1606, 2405)
    push_trace = post_credit_push_trace(atlas)
    output = {"schema_version": 3, "provenance": provenance,
              "northern_lights_palette_cycle": aurora_cycle,
              "post_credit_push_animation": push_trace,
              "scene_match_limit_fraction": args.match_limit,
              "scene_windows": segments, "sequences": sequence_rows,
              "text_reveal_cells": {"attract-thanks": thanks_reveal}, "mame_paths": mame_paths}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(output, indent=2) + "\n")
    print(json.dumps({"provenance": provenance,
                      "scene_windows": [{k: v for k, v in row.items() if k != "max_mismatched_cells"}
                                        for row in segments],
                      "sequence_summaries": [{"id": row["id"], "start_frame": row["start_frame"],
                                              "end_frame": row["end_frame"], "actors": len(row["actors"]),
                                              "moving_actors": sum(len(actor["position_runs"]["segments"]) > 0
                                                                   for actor in row["actors"]),
                                              "diamond_states": len(row["diamond_cell_changes"]),
                                              "ice_states": len(row["ice_cell_changes"]),
                                              "demo_block_event_frames": len(row.get("demo_block_events", []))}
                                             for row in sequence_rows],
                      "northern_lights_steps": len(aurora_cycle["steps"]),
                      "post_credit_push_keyframes": len(push_trace["sprite_keyframes"])}, indent=2))


if __name__ == "__main__":
    main()
