#!/usr/bin/env python3
"""Write semantic, Tiled-editable CoCo maps and measured MAME path objects."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import xml.etree.ElementTree as ET

from PIL import Image, ImageDraw

from coco_mame_path_traces import load_actor_frames

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "assets/coco/screens"
TILED = ROOT / "tiled"
H, V, D = 0x80000000, 0x40000000, 0x20000000
BASE_MASK = 0x0FFFFFFF
CHAR_FIRST = 1
SPRITE_FIRST = 65537
AURORA_FIRST = 81921
WIDTH, HEIGHT = 40, 28
HIGHSCORE_DEST_ROWS = {4: 2, 6: 4, 8: 6, 13: 9, 16: 12,
                       19: 15, 22: 18, 25: 21, 28: 24}

NAMES = [
    "attract-menu", "attract-thanks", "attract-title", "attract-curtain", "attract-demo",
    "attract-demo-horiz", "attract-demo-vert", "gameplay-start", "gameplay",
    "player-ready", "credit-start", "act-clear-odd", "highscore-entry",
    "options", "keybinds",
    *["intermission-act-{}".format(act) for act in (2, 4, 6, 8, 10, 12, 14, 16)],
]


def empty():
    return [[0 for _ in range(WIDTH)] for _ in range(HEIGHT)]


def read_arcade_map(name):
    root = ET.parse(TILED / (name + ".tmx")).getroot()
    flat = [int(value) for value in root.find("layer/data").text.replace("\n", "").split(",")]
    if len(flat) != 36 * 28:
        raise ValueError("{}: expected 36x28 source map".format(name))
    return [flat[row * 28:(row + 1) * 28] for row in range(36)], [dict(obj.attrib) for obj in root.findall("objectgroup/object")]


def source_rows_to_centered(source_grid, row_map):
    out = empty()
    for source_y, dest_y in row_map:
        for x in range(28):
            out[dest_y][x + 6] = source_grid[source_y][x]
    return out


def clean_blank_tiles(grid):
    out = [row[:] for row in grid]
    for y, row in enumerate(out):
        for x, gid in enumerate(row):
            if gid and ((gid & BASE_MASK) - 1) % 512 == 32:
                row[x] = 0
    return out


def filtered_grid(grid, predicate):
    out = empty()
    for y, row in enumerate(grid):
        for x, gid in enumerate(row):
            if gid and predicate(x, y, gid):
                out[y][x] = gid
    return out


def split_maze(board, hud):
    board = clean_blank_tiles(board)
    bg = filtered_grid(board, lambda x, y, gid: ((gid & BASE_MASK) - 1) % 512 not in (16, 17, 24, 25, 26, 27, 28, 29, 30, 31))
    border = filtered_grid(board, lambda x, y, gid: ((gid & BASE_MASK) - 1) % 512 in (16, 17))
    ice = filtered_grid(board, lambda x, y, gid: ((gid & BASE_MASK) - 1) % 512 in (24, 25, 26, 27))
    diamonds = filtered_grid(board, lambda x, y, gid: ((gid & BASE_MASK) - 1) % 512 in (28, 29, 30, 31))
    hud = clean_blank_tiles(hud)
    scores = filtered_grid(hud, lambda x, y, gid: y <= 12)
    lives = filtered_grid(hud, lambda x, y, gid: 13 <= y <= 18)
    bees = filtered_grid(hud, lambda x, y, gid: 19 <= y <= 24)
    footer = filtered_grid(hud, lambda x, y, gid: y >= 25)
    return [("Background", bg), ("Top Score Strip", scores), ("Maze Border", border),
            ("Maze Ice Blocks", ice), ("Diamond Blocks", diamonds),
            ("CoCo Side HUD - Lives", lives), ("CoCo Side HUD - Bees", bees), ("Footer", footer)]


def split_intermission(grid):
    grid = clean_blank_tiles(grid)
    background = empty()
    top = filtered_grid(grid, lambda x, y, gid: y == 0)
    lives = filtered_grid(grid, lambda x, y, gid: 1 <= y <= 2)
    table = filtered_grid(grid, lambda x, y, gid: 3 <= y <= 16 and y != 8)
    highlight = filtered_grid(grid, lambda x, y, gid: y == 8)
    act_footer = filtered_grid(grid, lambda x, y, gid: y >= 17)
    return [("Background", background), ("Top Score Strip", top), ("Life Indicators", lives),
            ("Time & Bonus Table", table), ("Bonus Highlight", highlight),
            ("Act & Footer", act_footer)]


def split_title(content, hud):
    content, hud = clean_blank_tiles(content), clean_blank_tiles(hud)
    background = empty()
    top = filtered_grid(hud, lambda x, y, gid: y == 0)
    logo = filtered_grid(content, lambda x, y, gid: 2 <= y <= 9)
    cast = filtered_grid(content, lambda x, y, gid: 11 <= y <= 12)
    text = filtered_grid(content, lambda x, y, gid: 14 <= y <= 21)
    footer = filtered_grid(content, lambda x, y, gid: 24 <= y <= 26)
    return [("Background", background), ("Top Score Strip", top), ("Pengo Logo", logo),
            ("Character Cast & Points", cast), ("Text Overlay", text),
            ("Footer / SEGA Mark", footer)]


def split_thanks(content, hud):
    content, hud = clean_blank_tiles(content), clean_blank_tiles(hud)
    background = empty()
    top = filtered_grid(hud, lambda x, y, gid: y <= 2)
    message = filtered_grid(content, lambda x, y, gid: 11 <= y <= 16)
    footer = filtered_grid(hud, lambda x, y, gid: y >= 27)
    return [("Background", background), ("Top Score Strip", top),
            ("Thanks Message", message), ("Footer", footer)]


def char_gid(character, palette):
    return int(palette) * 512 + ord(character.upper()) + 1


def add_text(grid, x, y, text, palette=17):
    for offset, character in enumerate(text.upper()):
        if character != " ":
            xx = x + offset
            if not (0 <= xx < WIDTH and 0 <= y < HEIGHT):
                raise ValueError("text outside map: {!r}".format(text))
            grid[y][xx] = char_gid(character, palette)


def anchored_source_objects(objects, x_offset=0, y_offset=0):
    result = []
    for index, obj in enumerate(objects, 1):
        x = int(obj.get("x", 0)) + x_offset
        top_y = int(obj.get("y", 0)) - 16 + y_offset
        gid = int(obj["gid"])
        palette = (gid - SPRITE_FIRST) // 128
        tile_id = (gid - SPRITE_FIRST) % 128
        result.append(make_object(obj.get("name", "Arcade sprite {}".format(index)), x, top_y + 16,
                                  gid=gid, properties={"role": obj.get("name", "arcade sprite"),
                                                       "palette": palette, "color": "palette-{}".format(palette),
                                                       "frame": tile_id,
                                                       "source": "arcade map object anchor"}))
    return result


def sprite_gid(actor):
    gid = SPRITE_FIRST + int(actor["palette"]) * 128 + int(actor["code"])
    if actor.get("flip_x"):
        gid |= H
    if actor.get("flip_y"):
        gid |= V
    return gid


def mame_anchor(actor, frame, transform, role=None):
    x, y = transform(int(actor["x"]), int(actor["y"]))
    return make_object(role or "MAME sprite slot {}".format(actor["slot"]), x, y + 16,
                       gid=sprite_gid(actor), properties={
                           "role": role or "sprite-slot-{}".format(actor["slot"]),
                           "palette": actor["palette"], "color": "palette-{}".format(actor["palette"]),
                           "frame": actor["code"],
                           "source_slot": actor["slot"], "source_frame": frame,
                           "source_x": actor["x"], "source_y": actor["y"]})


def make_object(name, x, y, gid=None, width=0, height=0, properties=None,
                polyline=None, point=False):
    item = {"name": str(name), "x": str(x), "y": str(y),
            "width": str(width), "height": str(height), "properties": properties or {}}
    if gid is not None:
        item["gid"] = str(gid)
        item["width"] = "16"
        item["height"] = "16"
    if polyline is not None:
        item["polyline"] = polyline
    if point:
        item["point"] = True
    return item


def expand_position_runs(run_data):
    if not run_data:
        return []
    start = run_data.get("start")
    if start is None:
        return []
    points = [list(map(int, start))]
    for segment in run_data.get("segments", []):
        f0, x0, y0, f1, x1, y1, df, dx, dy = list(map(int, segment))
        if points[-1] != [f0, x0, y0]:
            points.append([f0, x0, y0])
        frame, x, y = f0, x0, y0
        while frame + df <= f1:
            frame += df
            x += dx
            y += dy
            points.append([frame, x, y])
        if points[-1] != [f1, x1, y1]:
            points.append([f1, x1, y1])
    return points


def velocity(point_a, point_b):
    df = point_b[0] - point_a[0]
    if not df:
        return (0.0, 0.0)
    return ((point_b[1] - point_a[1]) / float(df),
            (point_b[2] - point_a[2]) / float(df))


def timed_path_knots(points):
    if len(points) <= 2:
        return points[:]
    keep = [0]
    previous = velocity(points[0], points[1])
    for index in range(1, len(points) - 1):
        current = velocity(points[index], points[index + 1])
        if current != previous:
            keep.append(index)
        previous = current
    keep.append(len(points) - 1)
    return [points[index] for index in sorted(set(keep))]


def map_transform(screen_id):
    if screen_id.startswith("attract-demo") or screen_id in ("gameplay", "gameplay-start", "player-ready"):
        return lambda x, y: (272 - y, x)
    if screen_id == "attract-curtain":
        return lambda x, y: (x + 48, y - 32)
    if screen_id.startswith("intermission-act-") or screen_id == "act-clear-odd":
        return lambda x, y: (x + 48, y - 8)
    if screen_id == "attract-title":
        return lambda x, y: (x + 48, int(round(y * 0.75 + 16)))
    return lambda x, y: (x + 48, y)


def pose_rows(actor):
    rows = actor.get("poses", [])
    normalized = []
    for pose in rows:
        if len(pose) >= 5:
            frame, code, palette, flip_x, flip_y = pose[:5]
        elif len(pose) >= 2:
            frame, code = pose[:2]
            palette, flip_x, flip_y = actor["palette"], 0, 0
        else:
            continue
        normalized.append((int(frame), int(code), int(palette), int(flip_x), int(flip_y)))
    return normalized


def measured_speed(points):
    speeds = []
    for first, second in zip(points, points[1:]):
        dt = second[0] - first[0]
        distance = math.hypot(second[1] - first[1], second[2] - first[2])
        if dt > 0 and distance > 0:
            speeds.append(distance / float(dt))
    if not speeds:
        return "stationary"
    speeds.sort()
    middle = len(speeds) // 2
    median = speeds[middle] if len(speeds) % 2 else (speeds[middle - 1] + speeds[middle]) / 2.0
    return "{:.3f} px/frame median".format(median)


def path_object(track, screen_id, group_role, transform):
    points = expand_position_runs(track.get("position_runs"))
    if not points:
        return None
    mapped = [[point[0], *transform(point[1], point[2])] for point in points]
    knots = timed_path_knots(mapped)
    coords = [(point[1], point[2]) for point in knots]
    min_x, min_y = min(point[0] for point in coords), min(point[1] for point in coords)
    max_x, max_y = max(point[0] for point in coords), max(point[1] for point in coords)
    polyline = [(x - min_x, y - min_y) for x, y in coords]
    source_poses = pose_rows(track)
    start_frame = min(points[0][0], source_poses[0][0]) if source_poses else points[0][0]
    end_frame = max(points[-1][0], source_poses[-1][0]) if source_poses else points[-1][0]
    key_event_frames = [str(frame) for frame, _, _, _, _ in source_poses]
    actor_name = "slot-{}-palette-{}".format(track["slot"], track["palette"])
    keyframe_text = path_keyframes(track, screen_id, transform, min_x, min_y,
                                   start_frame, end_frame, actor_name)
    poses = keyframe_pose_rows(keyframe_text)
    tile_ids = sorted(set(gid for _, gid, _, _, _ in poses))
    pose_text = ";".join("{}:{}:{}:{}:{}".format(frame, gid, flip_x, flip_y, code)
                          for frame, gid, flip_x, flip_y, code in poses)
    props = {"actor": actor_name, "role": group_role,
             "source_slot": track["slot"], "palette": track["palette"],
             "start_frame": start_frame, "end_frame": end_frame,
             "speed": measured_speed(points),
             "poses": pose_text, "tile_ids": ",".join(str(tile_id) for tile_id in tile_ids),
             "key_event_frames": ",".join(key_event_frames),
             "keyframes_format": "frame:dx:dy:gid:flipx:flipy",
             "keyframes": keyframe_text,
             "projection": "MAME arcade sprite coordinates projected to CoCo map coordinates",
             "source": "MAME 0.220 pengo set 1 rev c per-frame sprite RAM trace"}
    return make_object(actor_name, min_x, min_y, width=max_x - min_x,
                       height=max_y - min_y, properties=props, polyline=polyline)


def keyframe_pose_rows(keyframe_text):
    rows = []
    previous = None
    for token in keyframe_text.split(";"):
        frame, dx, dy, gid, flip_x, flip_y = [int(value) for value in token.split(":")]
        if gid == 0:
            continue
        pose = (gid, flip_x, flip_y)
        if pose != previous:
            rows.append((frame, gid, flip_x, flip_y, (gid - SPRITE_FIRST) % 128))
            previous = pose
    return rows


def trace_source_for_map(screen_id):
    if screen_id == "act-clear-odd":
        return "odd"
    return "intermission" if screen_id.startswith("intermission-act-") else "attract"


def selected_trace_actor(actor, track, screen_id):
    if actor is None or int(actor["slot"]) != int(track["slot"]):
        return None
    if screen_id.startswith("intermission-act-"):
        act = int(screen_id.rsplit("-", 1)[1])
        if act <= 8 and not (3 <= int(actor["palette"]) <= 8 and int(actor["y"]) == 168):
            return None
        if act >= 10 and not (int(actor["palette"]) in (9, 11, 16) and int(actor["y"]) >= 152):
            return None
    return actor


def projected_track_flips(screen_id, actor):
    slot = int(actor["slot"])
    if (screen_id in ("intermission-act-10", "intermission-act-12",
                      "intermission-act-14", "intermission-act-16")
            and int(actor["palette"]) == 16 and 2 <= slot <= 5):
        # The CoCo cabinet uses four orientations of the original green block.
        # Its bevels face out along the four edges of the assembly.
        return int(slot in (2, 4)), int(slot in (2, 3))
    return int(actor["flip_x"]), int(actor["flip_y"])


def path_keyframes(track, screen_id, transform, obj_x, obj_y, start_frame, end_frame, actor_name):
    states_by_frame = CURRENT_TRACE_STATES[trace_source_for_map(screen_id)]
    if states_by_frame is None:
        prior = CURRENT_EXISTING_KEYFRAMES.get((screen_id, actor_name))
        if prior is None:
            raise RuntimeError("{}: raw MAME trace is unavailable and no existing keyframes were found for {}".format(
                screen_id, actor_name))
        return prior

    rows = []
    previous = None
    for frame in range(start_frame, end_frame + 1):
        actor = selected_trace_actor(states_by_frame.get(frame, {}).get(int(track["slot"])), track, screen_id)
        if actor is None:
            current = (0, 0, 0, 0, 0)
        else:
            x, y = transform(int(actor["x"]), int(actor["y"]))
            current = (x - obj_x, y - obj_y,
                       SPRITE_FIRST + int(actor["palette"]) * 128 + int(actor["code"]),
                       *projected_track_flips(screen_id, actor))
        if frame == start_frame:
            if current[2] == 0:
                raise RuntimeError("{}: {} is hidden at its start_frame {} in the MAME trace".format(
                    screen_id, actor_name, start_frame))
            rows.append((frame,) + current)
        elif current != previous:
            rows.append((frame,) + current)
        previous = current
    if not rows or rows[-1][3] == 0:
        raise RuntimeError("{}: {} is hidden at its end_frame {} in the MAME trace".format(
            screen_id, actor_name, end_frame))
    return ";".join(":".join(str(value) for value in row) for row in rows)


def load_existing_keyframes():
    existing = {}
    for path in TILED.glob("coco-*.tmx"):
        screen_id = path.stem[len("coco-"):]
        try:
            root = ET.parse(path).getroot()
        except (ET.ParseError, OSError):
            continue
        for group in root.findall("objectgroup"):
            for obj in group.findall("object"):
                props = {item.get("name"): item.get("value", item.text or "")
                         for item in obj.findall("properties/property")}
                if obj.find("polyline") is not None and "keyframes" in props:
                    existing[(screen_id, obj.get("name"))] = props["keyframes"]
    return existing


def initialize_trace_states(paths):
    global CURRENT_TRACE_STATES
    sequences = {row["id"]: row for row in paths.get("sequences", [])}
    main_frames = set()
    for screen_id in ("attract-title", "attract-curtain", "attract-demo-vert", "attract-demo-horiz"):
        sequence = sequences.get(screen_id)
        if sequence:
            main_frames.update(range(int(sequence["start_frame"]), int(sequence["end_frame"]) + 1))
    CURRENT_TRACE_STATES["attract"] = load_actor_frames(ROOT / "build/coco-sequence-capture", main_frames)

    intermission_frames = set(range(1500, 2124))
    for trace in paths.get("mame_paths", {}).get("intermissions", {}).values():
        window = trace.get("window_frames") or []
        if len(window) == 2:
            intermission_frames.update(range(int(window[0]), int(window[1]) + 1))
    CURRENT_TRACE_STATES["intermission"] = load_actor_frames(
        ROOT / "build/intermission-probe", intermission_frames, intermission=True)
    CURRENT_TRACE_STATES["odd"] = load_actor_frames(
        ROOT / "build/intermission-probe", range(1500, 2124), intermission=False)


def sequence_tracks(paths, screen_id):
    sequence = next((row for row in paths.get("sequences", []) if row["id"] == screen_id), None)
    return sequence


def grouped_paths(sequence, screen_id, groups, role_for_track=None):
    if not sequence:
        return groups
    transform = map_transform(screen_id)
    for actor in sequence.get("actors", []):
        role = role_for_track(actor) if role_for_track else "scripted actor"
        item = path_object(actor, screen_id, role, transform)
        if item is None:
            continue
        target = role if role in groups else next(iter(groups))
        groups[target]["objects"].append(item)
    return groups


def interpolate_track_actor(track, frame):
    points = expand_position_runs(track.get("position_runs"))
    if not points:
        return None
    candidates = [point for point in points if point[0] <= frame]
    chosen = candidates[-1] if candidates else points[0]
    poses = pose_rows(track)
    active_pose = [pose for pose in poses if pose[0] <= frame]
    pose = active_pose[-1] if active_pose else (None, 0, track["palette"], 0, 0)
    return {"slot": track["slot"], "palette": pose[2], "code": pose[1],
            "x": chosen[1], "y": chosen[2], "flip_x": bool(pose[3]), "flip_y": bool(pose[4])}


def sequence_anchors(sequence, screen_id, frame=None):
    if not sequence:
        return []
    frame = sequence.get("snapshot_frame", 0) if frame is None else frame
    transform = map_transform(screen_id)
    anchors = []
    for actor in sequence.get("snapshot_actors", []):
        anchors.append(mame_anchor(actor, frame, transform))
    return anchors


def mame_path_group(name, actors, screen_id, role_for_track=None):
    group = {"name": name, "properties": {"source": "MAME 0.220 per-frame RAM/register trace"}, "objects": []}
    transform = map_transform(screen_id)
    for actor in actors:
        role = role_for_track(actor) if role_for_track else "scripted actor"
        item = path_object(actor, screen_id, role, transform)
        if item is not None:
            group["objects"].append(item)
    return group


def point_object(name, x, y, properties):
    return make_object(name, x, y, properties=properties, point=True)


def decode_cell_changes(events):
    current = set()
    states = []
    for event in events:
        for cell in event.get("removed", []):
            current.discard(tuple(cell))
        for cell in event.get("added", []):
            current.add(tuple(cell))
        states.append((int(event["frame"]), sorted(current)))
    return states


def diamond_anchors(cells):
    by_pos = {(cell[0], cell[1]): cell[2] for cell in cells}
    result = []
    for x, y, code in cells:
        if code == 28 and [by_pos.get(pos) for pos in ((x, y), (x + 1, y), (x, y + 1), (x + 1, y + 1))] == [28, 29, 30, 31]:
            result.append((x, y))
    return sorted(result)


def rotated_block_center(x, y):
    return ((35 - y) * 8 + 8, (x + 1) * 8)


def add_demo_events(group, sequence, screen_id):
    states = decode_cell_changes(sequence.get("diamond_cell_changes", []))
    previous = {}
    tracks = {}
    next_id = 1
    for frame, cells in states:
        anchors = diamond_anchors(cells)
        unused = set(anchors)
        current = {}
        for actor_id, old in sorted(previous.items()):
            if not unused:
                continue
            nearest = min(unused, key=lambda point: abs(point[0] - old[0]) + abs(point[1] - old[1]))
            distance = abs(nearest[0] - old[0]) + abs(nearest[1] - old[1])
            if distance <= 2:
                current[actor_id] = nearest
                unused.remove(nearest)
        for anchor in sorted(unused):
            actor_id = next_id
            next_id += 1
            current[actor_id] = anchor
        for actor_id, anchor in current.items():
            tracks.setdefault(actor_id, []).append((frame, anchor[0], anchor[1]))
        previous = current
    for actor_id, points in sorted(tracks.items()):
        projected = [rotated_block_center(point[1], point[2]) for point in points]
        min_x = min(point[0] for point in projected)
        min_y = min(point[1] for point in projected)
        max_x = max(point[0] for point in projected)
        max_y = max(point[1] for point in projected)
        compact = []
        for point in projected:
            if not compact or point != compact[-1]:
                compact.append(point)
        local = [(x - min_x, y - min_y) for x, y in compact]
        props = {"actor": "diamond-block-{}".format(actor_id), "role": "diamond block animation",
                 "start_frame": points[0][0], "end_frame": points[-1][0],
                 "speed": "tile-step events from MAME map RAM",
                 "poses": "28,29,30,31", "tile_ids": "28,29,30,31",
                 "key_event_frames": ",".join(str(point[0]) for point in points),
                 "source": "MAME 0.220 tilemap cell additions/removals"}
        if len(local) >= 2:
            group["objects"].append(make_object("Diamond block {}".format(actor_id), min_x, min_y,
                                                 width=max_x - min_x, height=max_y - min_y,
                                                 properties=props, polyline=local))
        else:
            group["objects"].append(point_object("Diamond block {} anchor".format(actor_id), min_x, min_y, props))
    for event in sequence.get("diamond_alignment_events", []):
        block_cells = event.get("block_cells", [])
        projected = [rotated_block_center(block[0], block[1]) for block in block_cells]
        x = sum(point[0] for point in projected) // max(1, len(projected))
        y = sum(point[1] for point in projected) // max(1, len(projected))
        group["objects"].append(point_object("Diamond alignment frame {}".format(event["frame"]), x, y,
                                              {"event": "diamond-alignment", "frame": event["frame"],
                                               "arcade_alignment": event.get("arcade_alignment"),
                                               "coco_alignment": event.get("coco_alignment"),
                                               "block_cells": json.dumps(block_cells, separators=(",", ":")),
                                               "source": "MAME tilemap positions"}))
    pengo = next((actor for actor in sequence.get("actors", []) if int(actor["palette"]) == 11), None)
    if pengo is not None:
        pengo_points = expand_position_runs(pengo.get("position_runs"))
        pengo_poses = pose_rows(pengo)
        transform = map_transform(screen_id)
        for event in sequence.get("diamond_cell_changes", []):
            frame = int(event["frame"])
            if not event.get("added") and not event.get("removed"):
                continue
            position_rows = [point for point in pengo_points if point[0] <= frame]
            pose_rows_at_frame = [pose for pose in pengo_poses if pose[0] <= frame]
            position = position_rows[-1] if position_rows else pengo_points[0]
            pose = pose_rows_at_frame[-1] if pose_rows_at_frame else pengo_poses[0]
            if pose[1] not in (10, 11):
                continue
            x, y = transform(position[1], position[2])
            group["objects"].append(point_object("Pengo block-push observation frame {}".format(frame), x + 8, y + 8,
                                                  {"event": "block-push", "frame": frame,
                                                   "actor": "Pengo", "source_slot": pengo["slot"],
                                                   "pengo_pose_code": pose[1],
                                                   "pengo_pose_tile_id": SPRITE_FIRST + 11 * 128 + pose[1],
                                                   "diamond_cells_added": json.dumps(event.get("added", []), separators=(",", ":")),
                                                   "diamond_cells_removed": json.dumps(event.get("removed", []), separators=(",", ":")),
                                                   "evidence": "diamond tilemap cells changed while Pengo sprite tile 10/11 was active",
                                                   "source": "MAME per-frame tilemap and sprite RAM"}))
        for actor in sequence.get("actors", []):
            if int(actor["palette"]) != 5:
                continue
            actor_points = expand_position_runs(actor.get("position_runs"))
            for frame, code, palette, flip_x, flip_y in pose_rows(actor):
                if code not in (12, 13):
                    continue
                position_rows = [point for point in actor_points if point[0] <= frame]
                position = position_rows[-1] if position_rows else actor_points[0]
                x, y = transform(position[1], position[2])
                group["objects"].append(point_object("Sno-Bee sprite pose observation frame {}".format(frame), x + 8, y + 8,
                                                      {"event": "sno-bee-pose-tile-change", "frame": frame,
                                                       "actor": "palette-5 sprite track", "source_slot": actor["slot"],
                                                       "palette": palette, "sprite_tile_id": SPRITE_FIRST + palette * 128 + code,
                                                       "sprite_code": code,
                                                       "interpretation": "pose keyframe recorded; crush trigger is not independently proven"}))
    for event in sequence.get("demo_block_events", []):
        changes = event.get("changes", [])
        projected = [(16 + 16 * int(change[0]), 8 + 16 * int(change[1]))
                     for change in changes]
        x = sum(point[0] for point in projected) // len(projected) if projected else 136
        y = sum(point[1] for point in projected) // len(projected) if projected else 112
        props = {"event": "demo-block-change-frame",
                 "frame": event["frame"],
                 "event_kinds": ",".join(event.get("event_kinds", [])),
                 "changed_cell_count": len(changes),
                 "changes": json.dumps(changes, separators=(",", ":")),
                 "ice_blocks_added": json.dumps(event.get("ice_blocks_added", []), separators=(",", ":")),
                 "ice_blocks_removed": json.dumps(event.get("ice_blocks_removed", []), separators=(",", ":")),
                 "diamond_blocks_added": json.dumps(event.get("diamond_blocks_added", []), separators=(",", ":")),
                 "diamond_blocks_removed": json.dumps(event.get("diamond_blocks_removed", []), separators=(",", ":")),
                 "terminal_maze_grid_sha256": event.get("terminal_maze_grid_sha256", ""),
                 "flash_observation": json.dumps(event.get("flash_observation", {}), separators=(",", ":")),
                 "coordinate_space": event.get("coordinate_space",
                                                "rotated CoCo 15x13 block grid with 2x2 subcells"),
                 "source": "MAME 0.220 per-frame tilemap and sprite RAM"}
        group["objects"].append(point_object("Demo block event frame {}".format(event["frame"]), x, y, props))
    return tracks


def groups_for_sequence(sequence, screen_id, title=False):
    groups = []
    actors = sequence.get("actors", []) if sequence else []
    if title:
        roles = [
            ("Pengo & Sno-Bee Walk-On", lambda actor: "title walk-on sprite"),
            ("Sno-Bee Title Wipe", lambda actor: "title wipe sprite"),
            ("Six Sno-Bees Revealing Logo", lambda actor: "logo reveal sprite with observed poses"),
        ]
        for name, role_func in roles:
            group = mame_path_group(name, actors, screen_id, role_func)
            group["properties"]["sequence_frames"] = "{}-{}".format(sequence["start_frame"], sequence["end_frame"])
            groups.append(group)
        diamond_group = {"name": "Diamond Block Animation", "properties": {"source": "MAME 0.220 tilemap changes"}, "objects": []}
        add_demo_events(diamond_group, sequence, screen_id)
        groups.append(diamond_group)
        return groups
    if screen_id.startswith("attract-demo"):
        groups.append(mame_path_group("Pengo Demo Path", [actor for actor in actors if int(actor["palette"]) == 11],
                                       screen_id, lambda actor: "Pengo"))
        groups.append(mame_path_group("Sno-Bee Demo Paths", [actor for actor in actors if int(actor["palette"]) != 11],
                                       screen_id, lambda actor: "Sno-Bee sprite track with observed palette/pose codes"))
        event_group = {"name": "Demo Block Events", "properties": {"source": "MAME tilemap and sprite RAM"}, "objects": []}
        tracks = add_demo_events(event_group, sequence, screen_id)
        for actor in actors:
            if int(actor["palette"]) == 9:
                points = expand_position_runs(actor.get("position_runs"))
                if points:
                    last = points[-1]
                    x, y = map_transform(screen_id)(last[1], last[2])
                    event_group["objects"].append(point_object("Palette 9 terminal sprite observation", x, y,
                                                                 {"event": "final-sprite-terminal-state",
                                                                  "frame": last[0], "source_slot": actor["slot"],
                                                                  "palette": actor["palette"],
                                                                  "tile_ids": ",".join(str(item) for item in sorted(set(p[1] for p in pose_rows(actor)))),
                                                                  "interpretation": "sprite RAM evidence only; event meaning not assigned"}))
        groups.append(event_group)
        return groups
    groups.append(mame_path_group("Actor Paths", actors, screen_id))
    return groups


def objectgroup(name, objects=None, properties=None):
    return {"name": name, "objects": objects or [], "properties": properties or {}}


def text_reveal_group(paths):
    cells = paths.get("text_reveal_cells", {}).get("attract-thanks", [])
    by_column = {}
    for frame, source_y, source_x, gid in cells:
        by_column.setdefault((source_y, source_x), (frame, gid))
    group = objectgroup("Text Reveal Timing", properties={"source": "MAME 0.220 character tile RAM; first matching frame"})
    for index, ((source_y, source_x), (frame, gid)) in enumerate(sorted(by_column.items()), 1):
        dest_y = {15: 12, 18: 15}.get(source_y, source_y)
        x, y = (source_x + 6) * 8, dest_y * 8
        group["objects"].append(point_object("Reveal cell {}".format(index), x, y,
                                             {"event": "character-cell-visible", "frame": frame,
                                              "character_index": source_x,
                                              "source_row": source_y, "tile_id": (gid - 1) % 512,
                                              "source": "MAME 0.220 tile RAM"}))
    return group


def highscore_fields():
    group = objectgroup("High Score Data Layout", properties={"purpose": "Editable data field anchors; not runtime bindings"})
    fields = [
        ("entry-score", 7, 8, "20010"),
        ("entry-act", 16, 8, "1"),
        ("entry-initials", 22, 8, "AAA"),
        ("ranking-1-label", 2, 16, "1ST"),
        ("ranking-1-score", 7, 16, "20010"),
        ("ranking-1-act", 16, 16, "1"),
        ("ranking-2-label", 2, 19, "2ND"),
        ("ranking-2-score", 7, 19, "20000"),
        ("ranking-2-act", 16, 19, "1"),
        ("ranking-2-initials", 22, 19, "AAA"),
        ("ranking-3-label", 2, 22, "3RD"),
        ("ranking-3-score", 7, 22, "20000"),
        ("ranking-3-act", 16, 22, "1"),
        ("ranking-3-initials", 22, 22, "KKK"),
        ("ranking-4-label", 2, 25, "4TH"),
        ("ranking-4-score", 7, 25, "20000"),
        ("ranking-4-act", 16, 25, "1"),
        ("ranking-4-initials", 22, 25, "III"),
        ("ranking-5-label", 2, 28, "5TH"),
        ("ranking-5-score", 7, 28, "20000"),
        ("ranking-5-act", 16, 28, "1"),
        ("ranking-5-initials", 22, 28, "RRR"),
    ]
    for name, source_x, source_y, sample in fields:
        x, y = (source_x + 6) * 8, HIGHSCORE_DEST_ROWS[source_y] * 8
        group["objects"].append(point_object(name, x, y,
                                              {"field": name, "sample_value": sample,
                                               "source_cell": "{},{}".format(source_x, source_y),
                                               "output_cell": "{},{}".format(source_x + 6, HIGHSCORE_DEST_ROWS[source_y]),
                                               "pixel_position": "{},{}".format(x, y),
                                               "source": "Pengo MAME high-score tilemap"}))
    return group


def attract_menu_actors(animation):
    if not animation:
        raise RuntimeError("attract-menu requires the retained post-credit MAME push trace")
    sprite_rows = animation["sprite_keyframes"]
    tile_rows = animation["push_tile_keyframes"]
    if not sprite_rows or not tile_rows:
        raise RuntimeError("attract-menu push trace has no sprite or tile keyframes")
    bee_gid = SPRITE_FIRST + 1 * 128 + 23 | H
    bees = []
    for index, y in enumerate((24, 40, 56, 72, 88), 1):
        bees.append(make_object("sno-bee-{:02d}".format(index), 32, y, gid=bee_gid,
                                properties={"role": "vertical Sno-Bee lineup",
                                            "palette": 1, "color": "palette-1", "frame": 23,
                                            "source_slot": 3, "source_frame": 1560,
                                            "source": "MAME title pose replicated as static menu decoration"}))
    sprite_rows = [list(map(int, row)) for row in sprite_rows]
    start_frame, end_frame = int(animation["start_frame"]), int(animation["end_frame"])
    keyframes = []
    poses = []
    tile_ids = set()
    key_event_frames = []
    for frame, code, flip_x, flip_y in sprite_rows:
        gid = SPRITE_FIRST + 11 * 128 + code
        if flip_x:
            gid |= H
        if flip_y:
            gid |= V
        keyframes.append("{}:0:0:{}:{}:{}".format(frame, gid, flip_x, flip_y))
        poses.append("{}:{}:{}:{}:{}".format(frame, gid, flip_x, flip_y, code))
        tile_ids.add(gid)
        key_event_frames.append(str(frame))
    tile_gid = char_gid("T", 17)
    tile_rows = [list(map(int, row)) for row in tile_rows]
    tile_keyframes = ";".join("{}:24:{}:{}".format(frame, row, tile_gid)
                               for frame, row in tile_rows)
    first_gid = SPRITE_FIRST + 11 * 128 + int(sprite_rows[0][1])
    actor_properties = {
        "role": "Pengo post-credit push animation",
        "palette": 11, "color": "palette-11", "frame": int(sprite_rows[0][1]),
        "source_slot": 5, "source_frame": start_frame,
        "source_x": animation["source_actor"]["x"],
        "source_y": animation["source_actor"]["y"],
        "display_position": "200,104",
        "display_offset_x": 40,
        "start_frame": start_frame, "end_frame": end_frame,
        "animation": "post-credit Pengo push loop; sprite poses and target T tile timing are MAME-traced",
        "loop_period_frames": animation["loop_period_frames"],
        "pose_code_down": animation["pose_code_down"],
        "pose_code_up": animation["pose_code_up"],
        "poses": ";".join(poses),
        "tile_ids": ",".join(str(gid) for gid in sorted(tile_ids)),
        "key_event_frames": ",".join(key_event_frames),
        "keyframes_format": "frame:dx:dy:gid:flipx:flipy",
        "keyframes": ";".join(keyframes),
        "push_tile_keyframes_format": "frame:tile_x:tile_y:tile_gid",
        "push_tile_keyframes": tile_keyframes,
        "push_tile_x": 24,
        "push_tile_character": "T",
        "mame_source_tile_character": animation["source_tile"]["character"],
        "mame_source_tile_cells": json.dumps(animation["source_tile"]["cells"], separators=(",", ":")),
        "source": "MAME 0.220 pengo set 1 rev c per-frame RAM and sprite-register trace",
    }
    pengo = make_object("Pengo", 200, 104, gid=first_gid, properties=actor_properties)
    return bees + [pengo]


def attract_menu_layers(source_grid, source_objects):
    centered, _, meta = layout.centered("attract-title", source_grid, source_objects)
    title_layers = split_title(centered[0][1], centered[1][1])
    logo = next(grid for name, grid in title_layers if name == "Pengo Logo")
    footer = next(grid for name, grid in title_layers if name == "Footer / SEGA Mark")
    menu = empty()
    add_text(menu, 16, 12, "1ST START", 17)
    add_text(menu, 16, 15, "OPTIONS", 17)
    add_text(menu, 16, 18, "CREDITS", 17)
    add_text(menu, 24, 13, "T", 17)
    return [("Background", empty()), ("Pengo Logo", logo),
            ("Text Overlay", menu), ("Footer / SEGA Mark", footer)], meta


def menu_layers(kind, source_grid):
    top = source_rows_to_centered(source_grid, [(0, 0)])
    labels, values, selected, footer = empty(), empty(), empty(), empty()
    if kind == "options":
        add_text(labels, 16, 4, "OPTIONS", 17)
        add_text(labels, 9, 9, "DIFFICULTY", 16)
        add_text(values, 9, 11, "EASY MEDIUM HARD HARDEST", 17)
        add_text(selected, 13, 11, ">", 24)
        add_text(labels, 9, 15, "EXTRA LIFE", 16)
        add_text(values, 9, 17, "30000 50000", 17)
        add_text(selected, 8, 17, ">", 24)
        add_text(labels, 9, 21, "KEYBINDS", 16)
        add_text(values, 20, 21, "EDIT", 17)
        add_text(labels, 9, 24, "BACK", 16)
        add_text(footer, 14, 27, "UP DOWN SELECT", 17)
    else:
        add_text(labels, 13, 4, "KEYBIND OPTIONS", 17)
        rows = [(9, "UP"), (12, "DOWN"), (15, "LEFT"), (18, "RIGHT"), (21, "PUSH"), (24, "BACK")]
        defaults = {9: "UP", 12: "DOWN", 15: "LEFT", 18: "RIGHT", 21: "SPACE/Z"}
        for y, label in rows:
            add_text(labels, 8, y, label, 16)
            if y in defaults:
                add_text(values, 24, y, defaults[y], 17)
        add_text(selected, 6, 9, ">", 24)
        add_text(footer, 12, 27, "ENTER TO EDIT  ESC BACK", 17)
    return [("Background", empty()), ("Top Score Strip", clean_blank_tiles(top)),
            ("Menu Labels", labels), ("Menu Values", values),
            ("Selected Option", selected), ("Footer", footer)]


def metadata(name, role, source_map, adaptation, frames=None):
    trace_prov = {"rom_sha256": None, "mame_version": None}
    if CURRENT_PATHS:
        trace_prov = CURRENT_PATHS.get("provenance", trace_prov)
    frame_text = ""
    if frames:
        frame_text = "; MAME frames {}-{}".format(frames[0], frames[1])
    if name in ("options", "keybinds"):
        arcade_reference = "Existing Pengo character glyph atlas; menu text and values are CoCo-authored, not an arcade capture"
    elif name == "attract-menu":
        arcade_reference = "MAME 0.220 pengo set 1 rev c title artwork and credited-start Pengo push animation; ROM SHA256 {}".format(
            trace_prov.get("rom_sha256", "unavailable"))
    elif name == "credit-start":
        arcade_reference = "Arcade credited start map tiled/credit-start.tmx; free-start prompts and Pengo push anchor are CoCo adaptations"
    else:
        arcade_reference = "MAME 0.220 pengo set 1 rev c{}; ROM SHA256 {}".format(
            frame_text, trace_prov.get("rom_sha256", "unavailable"))
    return {
        "screen-role": role,
        "source_map": source_map,
        "arcade-reference": arcade_reference,
        "hardware_width": 320,
        "hardware_height": 225,
        "content_height": 224,
        "colour_mode": "CoCo 3 RGB, 16 palette slots",
        "gime_palette": "",
        "adaptation": adaptation,
    }


def indent_xml(element, level=0):
    pad = "\n" + "  " * level
    child_pad = "\n" + "  " * (level + 1)
    if len(element):
        if not element.text or not element.text.strip():
            element.text = child_pad
        for child in element:
            indent_xml(child, level + 1)
            if not child.tail or not child.tail.strip():
                child.tail = child_pad
        element[-1].tail = pad
    elif level and (not element.tail or not element.tail.strip()):
        element.tail = pad


def property_elements(parent, properties):
    if not properties:
        return
    group = ET.SubElement(parent, "properties")
    for name, value in properties.items():
        ET.SubElement(group, "property", name=str(name), value=str(value))


def write_tmx(name, layers, anchors, groups, props, has_aurora=False):
    root = ET.Element("map", version="1.10", tiledversion="1.12.2", orientation="orthogonal",
                      renderorder="right-down", width="40", height="28", tilewidth="8", tileheight="8",
                      infinite="0", nextlayerid=str(len(layers) + len(groups) + 1),
                      nextobjectid="1", backgroundcolor="#000000")
    property_elements(root, props)
    ET.SubElement(root, "tileset", firstgid=str(CHAR_FIRST), source="coco-chars.tsx")
    ET.SubElement(root, "tileset", firstgid=str(SPRITE_FIRST), source="coco-sprites.tsx")
    if has_aurora:
        ET.SubElement(root, "tileset", firstgid=str(AURORA_FIRST), source="coco-aurora.tsx")
    layer_id = 1
    for layer_name, grid in layers:
        layer = ET.SubElement(root, "layer", id=str(layer_id), name=layer_name,
                              width="40", height="28")
        property_elements(layer, {"zero_cells": "transparent"})
        data = ET.SubElement(layer, "data", encoding="csv")
        data.text = "\n" + ",\n".join(",".join(str(gid) for gid in row) for row in grid) + "\n"
        layer_id += 1
    object_id = 1
    all_anchor_objects = list(anchors)
    all_groups = [objectgroup("Initial Actors", all_anchor_objects)] + list(groups)
    for object_layer in all_groups:
        group = ET.SubElement(root, "objectgroup", id=str(layer_id), name=object_layer["name"], draworder="index")
        property_elements(group, object_layer.get("properties", {}))
        for item in object_layer.get("objects", []):
            attributes = {key: item[key] for key in ("name", "x", "y", "width", "height", "gid", "visible") if key in item}
            attributes["id"] = str(object_id)
            obj = ET.SubElement(group, "object", attributes)
            object_id += 1
            property_elements(obj, item.get("properties", {}))
            if "polyline" in item:
                points = " ".join("{},{}".format(point[0], point[1]) for point in item["polyline"])
                ET.SubElement(obj, "polyline", points=points)
            if item.get("point"):
                ET.SubElement(obj, "point")
        layer_id += 1
    root.set("nextlayerid", str(layer_id))
    root.set("nextobjectid", str(object_id))
    indent_xml(root)
    ET.ElementTree(root).write(TILED / "coco-{}.tmx".format(name), encoding="UTF-8", xml_declaration=True)
    return layer_id, object_id


def save_outputs(name, layers, anchors, groups, props, meta, has_aurora=False, render_anchors=None):
    image = layout.render(layers, anchors if render_anchors is None else render_anchors)
    data, palette, colour_count = layout.pack(image)
    props["gime_palette"] = ",".join("{:02X}".format(code) for code in palette)
    write_tmx(name, layers, anchors, groups, props, has_aurora)
    image.save(OUT / (name + ".png"))
    image.resize((640, 450), Image.NEAREST).save(OUT / (name + "@2x.png"))
    (OUT / (name + ".4bpp")).write_bytes(data)
    (OUT / (name + ".pal")).write_bytes(bytes(palette))
    meta.update({"name": name, "map": "tiled/coco-{}.tmx".format(name),
                 "width": 320, "height": 225, "colour_count": colour_count,
                 "palette_codes": palette, "framebuffer_bytes": len(data),
                 "sprite_count": len(anchors),
                 "framebuffer_sha256": hashlib.sha256(data).hexdigest(),
                 "layer_names": [item[0] for item in layers],
                 "objectgroup_names": [group["name"] for group in [objectgroup("Initial Actors")] + groups],
                 "screen_role": props["screen-role"],
                 "arcade_reference": props["arcade-reference"]})
    return meta, image


def source_centered(name):
    src, objects = read_arcade_map(name)
    return layout.centered(name, src, objects)


def run(layout_module):
    global CURRENT_PATHS, CURRENT_TRACE_STATES, CURRENT_EXISTING_KEYFRAMES, layout
    layout = layout_module
    OUT.mkdir(parents=True, exist_ok=True)
    layout.CHAR_ATLAS = Image.open(ROOT / "assets/coco/chars_all_colors.png")
    layout.SPRITE_ATLAS = Image.open(ROOT / "assets/coco/sprites_all_colors.png")
    aurora_path = ROOT / "assets/coco/aurora.png"
    layout.AURORA_ATLAS = Image.open(aurora_path) if aurora_path.exists() else Image.new("RGB", (128, 8))
    CURRENT_PATHS = json.loads((OUT / "scripted-paths.json").read_text())
    CURRENT_EXISTING_KEYFRAMES = load_existing_keyframes()
    initialize_trace_states(CURRENT_PATHS)
    old_manifest_path = OUT / "manifest.json"
    old_manifest = json.loads(old_manifest_path.read_text()) if old_manifest_path.exists() else []
    manifest_by_name = {item["name"]: item for item in old_manifest}
    generated = []
    preview_images = []

    # CoCo boot and attract return menu. Preserve the authored title logo and
    # footer, while menu labels and their T-push target remain separate tiles.
    menu_animation = CURRENT_PATHS.get("post_credit_push_animation", {})
    menu_src, menu_src_objects = read_arcade_map("attract-title")
    attract_menu_layer_data, menu_meta = attract_menu_layers(menu_src, menu_src_objects)
    menu_actors = attract_menu_actors(menu_animation)
    menu_frames = [int(menu_animation["start_frame"]), int(menu_animation["end_frame"])]
    meta = metadata("attract-menu", "attract-menu", "tiled/attract-title.tmx",
                    "CoCo boot and attract-return menu with the authored 1ST START, OPTIONS and CREDITS rows; the Pengo pose and dropped T timing are traced from the credited MAME screen.",
                    menu_frames)
    meta.update({"push_loop_period_frames": menu_animation["loop_period_frames"],
                 "push_animation_frames": menu_frames,
                 "push_animation_source_tile": menu_animation["source_tile"]})
    menu_props = metadata("attract-menu", "attract-menu", "tiled/attract-title.tmx",
                          "CoCo menu adapted from the Pengo title composition and credited-start MAME push loop.",
                          menu_frames)
    menu_props["post_credit_push_loop_period_frames"] = menu_animation["loop_period_frames"]
    menu_props["post_credit_push_source"] = "MAME 0.220; build/credit-loop-probe, frames {}-{}".format(*menu_frames)
    item, image = save_outputs("attract-menu", attract_menu_layer_data, menu_actors, [], menu_props, meta)
    generated.append(item); preview_images.append(("attract-menu", image))

    # MAME attract title. Keep each visible region independently editable.
    src, src_objects = read_arcade_map("attract-title")
    title_base, _, title_meta = layout.centered("attract-title", src, src_objects)
    title_content, title_hud = title_base[0][1], title_base[1][1]
    title_sequence = sequence_tracks(CURRENT_PATHS, "attract-title")
    title_layers = split_title(title_content, title_hud)
    title_anchors = sequence_anchors(title_sequence, "attract-title")
    title_groups = groups_for_sequence(title_sequence, "attract-title", title=True)
    meta = metadata("attract-title", "animated-title-attract", "tiled/attract-title.tmx",
                    "Centered CoCo composition; original artwork stays in tile layers; actor motion is a MAME-traced object overlay.",
                    [title_sequence["start_frame"], title_sequence["end_frame"]])
    item, image = save_outputs("attract-title", title_layers, title_anchors, title_groups, meta, title_meta)
    generated.append(item); preview_images.append(("attract-title", image))

    # MAME ice curtain with full aurora and all six traced actors.
    src, src_objects = read_arcade_map("attract-curtain")
    curtain_layers, _, curtain_meta = layout.landscape(src, src_objects)
    curtain_layer_names = ["Original Ice Scene", "Extended Left and Right Banks", "Full Northern Lights"]
    curtain_layers = [(curtain_layer_names[index], grid)
                      for index, (_, grid) in enumerate(curtain_layers)]
    curtain_sequence = sequence_tracks(CURRENT_PATHS, "attract-curtain")
    curtain_anchors = sequence_anchors(curtain_sequence, "attract-curtain")
    curtain_groups = [mame_path_group("Actor Paths", curtain_sequence["actors"], "attract-curtain",
                                     lambda actor: "MAME sprite slot {} palette {}".format(actor["slot"], actor["palette"]))]
    meta = metadata("attract-curtain", "ice-floe-attract", "tiled/attract-curtain.tmx",
                    "The original ice composition, reflected bank extension and fitted aurora remain separate; actor paths use MAME coordinates.",
                    [curtain_sequence["start_frame"], curtain_sequence["end_frame"]])
    meta["northern_lights_palette_cycle"] = json.dumps(
        CURRENT_PATHS["northern_lights_palette_cycle"], separators=(",", ":"))
    item, image = save_outputs("attract-curtain", curtain_layers, curtain_anchors, curtain_groups, meta, curtain_meta, True)
    generated.append(item); preview_images.append(("attract-curtain", image))

    # Thanks screen: measured character-cell reveal anchors and game-over-only placement.
    centered, thanks_objects, thanks_meta = source_centered("attract-thanks")
    thanks_content, thanks_hud = centered[0][1], centered[1][1]
    thanks_layers = split_thanks(thanks_content, thanks_hud)
    thanks_groups = [text_reveal_group(CURRENT_PATHS)]
    thank_windows = [row for row in CURRENT_PATHS.get("scene_windows", []) if row["screen"] == "attract-thanks"]
    frames = [min(row["start_frame"] for row in thank_windows), max(row["end_frame"] for row in thank_windows)] if thank_windows else None
    meta = metadata("attract-thanks", "game-over-thanks", "tiled/attract-thanks.tmx",
                    "Use only after Game Over. Text reveal positions record first matching MAME tile-RAM frames; no attract-loop placement is inferred.", frames)
    meta["placement"] = "Game Over only"
    reveal = CURRENT_PATHS.get("text_reveal_cells", {}).get("attract-thanks", [])
    meta["message_reveal"] = "left-to-right character-cell reveal; {} measured cells".format(len(reveal))
    item, image = save_outputs("attract-thanks", thanks_layers, [], thanks_groups, meta, thanks_meta)
    generated.append(item); preview_images.append(("attract-thanks", image))

    # Maze sources share one clockwise projection; every semantic tile class remains separate.
    demo_sequences = {row["id"]: row for row in CURRENT_PATHS.get("sequences", []) if row["id"].startswith("attract-demo-")}
    for name, seq_name in (("attract-demo-vert", "attract-demo-vert"), ("attract-demo-horiz", "attract-demo-horiz")):
        arcade_grid, src_objects = read_arcade_map("attract-demo")
        base_layers, _, maze_meta = layout.maze(arcade_grid, src_objects)
        sequence = demo_sequences[seq_name]
        snapshot = sequence.get("snapshot_grid")
        board = empty()
        for y in range(32):
            for x in range(28):
                board[x][32 - y] = snapshot[y + 3][x] | H | D
        layers = split_maze(board, base_layers[1][1])
        anchors = sequence_anchors(sequence, name)
        groups = groups_for_sequence(sequence, name)
        meta = metadata(name, "attract-demo", "tiled/attract-demo.tmx",
                        "MAME {} snapshot rotated clockwise into CoCo gameplay coordinates; right-side HUD is static CoCo adaptation.".format(seq_name),
                        [sequence["start_frame"], sequence["end_frame"]])
        meta.update({"demo_variant": seq_name, "snapshot_frame": sequence["snapshot_frame"],
                     "arcade_alignment": "horizontal" if seq_name.endswith("vert") else "vertical",
                     "coco_alignment": "vertical" if seq_name.endswith("vert") else "horizontal",
                     "demo_end_frame": sequence["end_frame"],
                     "demo_block_event_frames": len(sequence.get("demo_block_events", [])),
                     "demo_terminal_maze_grid_sha256": sequence.get("terminal_maze_grid_sha256", "")})
        item, image = save_outputs(name, layers, anchors, groups, meta, maze_meta)
        generated.append(item); preview_images.append((name, image))

    # Legacy attract-demo is the vertical-CoCo alignment alias, with the same MAME snapshot/path evidence.
    alias_sequence = demo_sequences["attract-demo-vert"]
    src, src_objects = read_arcade_map("attract-demo")
    base_layers, _, maze_meta = layout.maze(src, src_objects)
    board = empty()
    for y in range(32):
        for x in range(28):
            board[x][32 - y] = alias_sequence["snapshot_grid"][y + 3][x] | H | D
    alias_layers = split_maze(board, base_layers[1][1])
    alias_anchors = sequence_anchors(alias_sequence, "attract-demo")
    alias_groups = groups_for_sequence(alias_sequence, "attract-demo")
    meta = metadata("attract-demo", "attract-demo-alias", "tiled/attract-demo.tmx",
                    "Alias of the first MAME attract demo, rotated clockwise; see attract-demo-vert for the distinct CoCo-facing name.",
                    [alias_sequence["start_frame"], alias_sequence["end_frame"]])
    meta["demo_variant"] = "attract-demo-vert"
    item, image = save_outputs("attract-demo", alias_layers, alias_anchors, alias_groups, meta, maze_meta)
    generated.append(item); preview_images.append(("attract-demo", image))

    # Gameplay maps use source snapshots; ready overlay is independently editable.
    for name in ("gameplay-start", "gameplay"):
        src, objects = read_arcade_map(name)
        base_layers, actors, maze_meta = layout.maze(src, objects)
        layers = split_maze(base_layers[0][1], base_layers[1][1])
        anchors = anchored_source_objects(actors)
        meta = metadata(name, "gameplay", "tiled/{}.tmx".format(name),
                        "Arcade maze rotated clockwise; actor artwork remains upright; score, life, bee and footer HUD regions are separate.")
        item, image = save_outputs(name, layers, anchors, [], meta, maze_meta)
        generated.append(item); preview_images.append((name, image))

    ready_src, ready_objects = read_arcade_map("gameplay-start")
    ready_base, ready_actors, ready_meta = layout.maze(ready_src, ready_objects)
    ready_layers = split_maze(ready_base[0][1], ready_base[1][1])
    overlay_src, overlay_objects = read_arcade_map("player-ready")
    overlay_content, _, _ = layout.centered("player-ready", overlay_src, overlay_objects)
    ready_overlay = clean_blank_tiles(overlay_content[0][1])
    ready_layers.append(("Ready Overlay", ready_overlay))
    ready_anchors = anchored_source_objects(ready_actors)
    meta = metadata("player-ready", "player-ready-gameplay", "tiled/player-ready.tmx",
                    "Gameplay-start maze with the arcade ready text copied into its own transparent tile layer.")
    item, image = save_outputs("player-ready", ready_layers, ready_anchors, [], meta, ready_meta)
    generated.append(item); preview_images.append(("player-ready", image))

    # Free-start CoCo main screen; no credit gate is carried over.
    credit_src, credit_objects = read_arcade_map("credit-start")
    top = source_rows_to_centered(credit_src, [(0, 0)])
    background, prompts, options_prompt, footer = empty(), empty(), empty(), empty()
    add_text(prompts, 11, 10, "PUSH START BUTTON", 16)
    add_text(prompts, 16, 15, "1ST START", 24)
    add_text(prompts, 12, 18, "SPACE OR ENTER", 17)
    add_text(options_prompt, 16, 22, "O OPTIONS", 17)
    add_text(footer, 15, 27, "SEGA 1982", 17)
    pengo_gid = SPRITE_FIRST + 11 * 128 + 10
    credit_anchor = make_object("Pengo push pose on final T", 192, 136, gid=pengo_gid,
                                properties={"role": "Pengo pushing down on the final T in 1ST START",
                                             "palette": 11, "color": "Pengo palette 11", "frame": 10,
                                             "animation": "push-down", "push_direction": "down",
                                             "pose_tile_ids": "{}".format(pengo_gid),
                                             "source": "CoCo free-start presentation anchor; arcade frame timing not present in the attract capture"})
    push_group = objectgroup("Push Animation", [point_object("Push contact on final T", 196, 120,
                                                               {"actor": "Pengo", "event": "push-contact-pose",
                                                                "animation": "push-down", "pose_tile_ids": str(pengo_gid),
                                                                "key_event_frames": "authored CoCo presentation; no MAME timing claim"})])
    layers = [("Background", background), ("Top Score Strip", clean_blank_tiles(top)),
              ("Start Prompts", prompts), ("Options Prompt", options_prompt), ("Footer", footer)]
    meta = metadata("credit-start", "free-start-main", "tiled/credit-start.tmx",
                    "Free-start adaptation: credits removed; Pengo is anchored over the final T in 1ST START; O opens Options.")
    meta["arcade-reference"] += "; prompt placement adapted from the credited start map"
    item, image = save_outputs("credit-start", layers, [credit_anchor], [push_group], meta, {})
    generated.append(item); preview_images.append(("credit-start", image))

    # High-score table split into editable regions, with named data anchors.
    high_src, high_objects = read_arcade_map("highscore-entry")
    high_content, high_actors, high_meta = layout.highscore_entry(high_src)
    raw = clean_blank_tiles(high_content[0][1])
    high_layers = [("Background", empty()),
                   ("Top Score Strip", empty()),
                   ("Ranking Header", filtered_grid(raw, lambda x, y, gid: y == 4)),
                   ("Ranking Table", filtered_grid(raw, lambda x, y, gid: 8 <= y <= 21)),
                   ("Initials Entry Overlay", filtered_grid(raw, lambda x, y, gid: y in (2, 6))),
                   ("Footer", filtered_grid(raw, lambda x, y, gid: y == 24))]
    meta = metadata("highscore-entry", "ranking-entry", "tiled/highscore-entry.tmx",
                    "Centered ranking table retained at native tile size; data-field anchors identify editable initials and score slots.")
    item, image = save_outputs("highscore-entry", high_layers, [], [highscore_fields()], meta, high_meta)
    generated.append(item); preview_images.append(("highscore-entry", image))

    # Options and keybind menus are CoCo-authored UI layers using the existing glyph tiles.
    credit_src, _ = read_arcade_map("credit-start")
    for name in ("options", "keybinds"):
        layers = menu_layers(name, credit_src)
        meta = metadata(name, "options-menu" if name == "options" else "keybind-menu",
                        "tiled/credit-start.tmx", "CoCo menu adaptation using existing character glyphs; each label, value and selection marker is independent.")
        meta["menu_values"] = "difficulty: Easy/Medium/Hard/Hardest; extra life: 30000/50000" if name == "options" else "Up/Down/Left/Right/Push/Back"
        item, image = save_outputs(name, layers, [], [], meta, {})
        generated.append(item); preview_images.append((name, image))

    # Even-act intermissions use MAME sprite positions/poses and the established sampled artwork.
    mame_intermissions = CURRENT_PATHS.get("mame_paths", {}).get("intermissions", {})
    for act in (2, 4, 6, 8, 10, 12, 14, 16):
        name = "intermission-act-{}".format(act)
        src, objects = read_arcade_map(name)
        raw_layers, source_actors, intermission_meta = layout.intermission(src, objects)
        layers = split_intermission(raw_layers[0][1])
        anchors = anchored_source_objects(source_actors)
        act_trace = mame_intermissions.get("act-{}".format(act), {})
        tracks = act_trace.get("actors", [])
        if act <= 8:
            role_for_track = lambda actor: "colored penguin palette {}".format(actor["palette"])
        else:
            role_for_track = lambda actor: "Pengo" if int(actor["palette"]) == 9 else (
                "blue penguin" if int(actor["palette"]) == 11 else "green cabinet part")
        groups = [mame_path_group("Intermission Paths", tracks, name, role_for_track)]
        meta = metadata(name, "even-act-intermission", "tiled/{}.tmx".format(name),
                        "Bonus-table regions are separated by meaning; MAME per-frame sprite coordinates and pose codes are stored as polylines.",
                        act_trace.get("visible_actor_frames"))
        meta.update({"act_number": act, "mame_window_frames": act_trace.get("window_frames"),
                     "visible_actor_frames": act_trace.get("visible_actor_frames")})
        item, image = save_outputs(name, layers, anchors, groups, meta, intermission_meta)
        generated.append(item); preview_images.append((name, image))

    # Odd-act clear uses the MAME tilemap sampled at frame 1800 and its visible palette-11 walker.
    odd = CURRENT_PATHS.get("mame_paths", {}).get("odd_act_clear", {})
    odd_grid = odd.get("snapshot_grid")
    if odd_grid:
        odd_rows = source_rows_to_centered(odd_grid, layout.INTERMISSION_ROWS)
    else:
        fallback_src, _ = read_arcade_map("intermission-act-2")
        odd_rows = source_rows_to_centered(fallback_src, layout.INTERMISSION_ROWS)
    layers = split_intermission(odd_rows)
    odd_frame = int(odd.get("snapshot_frame", 2040))
    odd_anchor_frame = int(odd.get("anchor_frame", 1800))
    transform = map_transform("act-clear-odd")
    anchors = [mame_anchor(actor, odd_anchor_frame, transform, "Pengo odd-act clear walker") for actor in odd.get("snapshot_actors", [])]
    for anchor in anchors:
        anchor["visible"] = "0"
    odd_tracks = odd.get("actors", [])
    groups = [mame_path_group("Intermission Paths", odd_tracks, "act-clear-odd",
                              lambda actor: "Pengo" if int(actor["palette"]) == 11 else "sprite track")]
    meta = metadata("act-clear-odd", "odd-act-clear", "MAME 0.220 RAM tilemap at frame 2040",
                    "Tally table background uses MAME frame 2040; Pengo's initial anchor uses frame 1800 and the path stores the earlier measured walk-off.",
                    odd.get("window_frames"))
    meta.update({"snapshot_frame": odd_frame, "anchor_frame": odd_anchor_frame,
                 "mame_window_frames": odd.get("window_frames")})
    item, image = save_outputs("act-clear-odd", layers, anchors, groups, meta, {}, render_anchors=[])
    generated.append(item); preview_images.append(("act-clear-odd", image))

    # Keep stable order, update legacy metadata, and emit contact sheet.
    generated_by_name = {item["name"]: item for item in generated}
    ordered = [generated_by_name[name] for name in NAMES]
    columns, cell_height = 3, 249
    rows = (len(ordered) + columns - 1) // columns
    contact = Image.new("RGB", (columns * 320, rows * cell_height), (24, 24, 24))
    draw = ImageDraw.Draw(contact)
    images_by_name = dict(preview_images)
    for index, item in enumerate(ordered):
        x, y = (index % columns) * 320, (index // columns) * cell_height
        draw.text((x + 8, y + 4), item["name"], fill="white")
        contact.paste(images_by_name[item["name"]], (x, y + 24))
    contact.save(OUT / "overview.png")
    (OUT / "manifest.json").write_text(json.dumps(ordered, indent=2) + "\n")
    print("Created {} semantic CoCo TMX maps, previews, packed frames and path groups".format(len(ordered)))


CURRENT_PATHS = {}
CURRENT_TRACE_STATES = {"attract": None, "intermission": None, "odd": None}
CURRENT_EXISTING_KEYFRAMES = {}
layout = None
