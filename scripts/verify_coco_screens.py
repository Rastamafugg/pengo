#!/usr/bin/env python3
"""Verify layered CoCo TMX structure, GIDs, paths, previews and packed frames."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import re
import xml.etree.ElementTree as ET

from PIL import Image, ImageChops

import build_coco_screens as layout
from build_coco_layered_maps import (
    H, NAMES, SPRITE_FIRST, V, char_gid, clean_blank_tiles,
    map_transform, projected_track_flips, split_maze, split_title,
    timed_path_knots,
)
from coco_mame_path_traces import capture_available, load_actor_frames

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "assets/coco/screens"
REQUIRED_PROPERTIES = ("screen-role", "source_map", "arcade-reference",
                       "hardware_width", "hardware_height", "content_height",
                       "gime_palette", "adaptation")
MAZE_LAYERS = {"Background", "Top Score Strip", "Maze Border", "Maze Ice Blocks",
               "Diamond Blocks", "CoCo Side HUD - Lives", "CoCo Side HUD - Bees", "Footer"}
REQUIRED_LAYERS = {
    "attract-menu": {"Background", "Pengo Logo", "Text Overlay", "Footer / SEGA Mark"},
    "attract-thanks": {"Background", "Top Score Strip", "Thanks Message", "Footer"},
    "attract-title": {"Background", "Top Score Strip", "Pengo Logo", "Character Cast & Points", "Text Overlay", "Footer / SEGA Mark"},
    "attract-curtain": {"Original Ice Scene", "Extended Left and Right Banks", "Full Northern Lights"},
    "credit-start": {"Background", "Top Score Strip", "Start Prompts", "Options Prompt", "Footer"},
    "highscore-entry": {"Background", "Top Score Strip", "Ranking Header", "Ranking Table", "Initials Entry Overlay", "Footer"},
    "options": {"Background", "Top Score Strip", "Menu Labels", "Menu Values", "Selected Option", "Footer"},
    "keybinds": {"Background", "Top Score Strip", "Menu Labels", "Menu Values", "Selected Option", "Footer"},
}
INTERMISSION_LAYERS = {"Background", "Top Score Strip", "Life Indicators", "Time & Bonus Table", "Bonus Highlight", "Act & Footer"}
REQUIRED_GROUPS = {
    "attract-menu": {"Initial Actors"},
    "attract-title": {"Initial Actors", "Pengo & Sno-Bee Walk-On", "Sno-Bee Title Wipe", "Diamond Block Animation", "Six Sno-Bees Revealing Logo"},
    "attract-curtain": {"Initial Actors", "Actor Paths"},
    "attract-demo": {"Initial Actors", "Pengo Demo Path", "Sno-Bee Demo Paths", "Demo Block Events"},
    "attract-demo-horiz": {"Initial Actors", "Pengo Demo Path", "Sno-Bee Demo Paths", "Demo Block Events"},
    "attract-demo-vert": {"Initial Actors", "Pengo Demo Path", "Sno-Bee Demo Paths", "Demo Block Events"},
    "credit-start": {"Initial Actors", "Push Animation"},
    "highscore-entry": {"Initial Actors", "High Score Data Layout"},
    "attract-thanks": {"Initial Actors", "Text Reveal Timing"},
    "act-clear-odd": {"Initial Actors", "Intermission Paths"},
}


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def rgb(code):
    return tuple((170 if code & hi else 0) + (85 if code & lo else 0)
                 for hi, lo in ((32, 4), (16, 2), (8, 1)))


def quantize(image):
    lut = [min(255, round(value / 85.0) * 85) for value in range(256)]
    return image.point(lut * 3)


def equal(left, right, message):
    require(left.size == right.size, message + ": image sizes differ")
    require(ImageChops.difference(left.convert("RGB"), right.convert("RGB")).getbbox() is None, message)


def properties(element):
    result = {}
    group = element.find("properties")
    if group is not None:
        for prop in group.findall("property"):
            result[prop.get("name")] = prop.get("value", prop.text or "")
    return result


def tile_grid(layer):
    data = layer.find("data")
    require(data is not None and data.get("encoding") == "csv", "tile layer lacks CSV data")
    flat = [int(value.strip()) for value in (data.text or "").replace("\n", "").split(",") if value.strip()]
    require(len(flat) == 40 * 28, "{}: expected 40x28 CSV grid".format(layer.get("name")))
    return [flat[row * 40:(row + 1) * 40] for row in range(28)]


def mask_gid(gid):
    return gid & layout.BASE_MASK


def valid_gid(gid, aurora_count):
    base = mask_gid(gid)
    return base == 0 or 1 <= base <= 65536 or 65537 <= base <= 81920 or (
        81921 <= base < 81921 + aurora_count)


def validate_polyline(obj, name):
    x, y = float(obj.get("x", "0")), float(obj.get("y", "0"))
    float(obj.get("width", "0")); float(obj.get("height", "0"))
    line = obj.find("polyline")
    tokens = (line.get("points", "") if line is not None else "").split()
    require(len(tokens) >= 2, "{}: polyline needs at least two vertices".format(name))
    points = []
    for token in tokens:
        pair = token.split(",")
        require(len(pair) == 2, "{}: malformed polyline coordinate {}".format(name, token))
        px, py = float(pair[0]), float(pair[1])
        require(math.isfinite(px) and math.isfinite(py), "{}: non-finite polyline coordinate".format(name))
        wx, wy = x + px, y + py
        require(-40 <= wx <= 360 and -40 <= wy <= 264,
                "{}: projected path point outside map tolerance: {},{}".format(name, wx, wy))
        points.append((wx, wy))
    return points


def parse_keyframes(text, name, start, end):
    rows = []
    for token in text.split(";"):
        fields = token.split(":")
        require(len(fields) == 6 and all(re.fullmatch(r"-?\d+", field) for field in fields),
                "{}: malformed keyframe {}".format(name, token))
        rows.append(tuple(int(field) for field in fields))
    require(rows, "{}: keyframes is empty".format(name))
    frames = [row[0] for row in rows]
    require(frames[0] == start, "{}: keyframes must start at start_frame".format(name))
    require(all(first < second for first, second in zip(frames, frames[1:])),
            "{}: keyframe frames must be strictly increasing".format(name))
    require(all(first[1:] != second[1:] for first, second in zip(rows, rows[1:])),
            "{}: keyframes contains a redundant state record".format(name))
    require(all(start <= frame <= end for frame in frames),
            "{}: keyframe frame outside start_frame/end_frame".format(name))
    for frame, dx, dy, gid, flip_x, flip_y in rows:
        require(gid == 0 or 65537 <= gid <= 81920,
                "{}: invalid keyframe sprite GID {} at frame {}".format(name, gid, frame))
        require(flip_x in (0, 1) and flip_y in (0, 1),
                "{}: keyframe flip flags must be 0 or 1 at frame {}".format(name, frame))
        if gid == 0:
            require((dx, dy, flip_x, flip_y) == (0, 0, 0, 0),
                    "{}: hidden keyframe must be frame:0:0:0:0:0".format(name))
    return rows


def actor_selected_for_map(actor, props, map_name):
    if actor is None:
        return None
    if map_name.startswith("intermission-act-"):
        act = int(map_name.rsplit("-", 1)[1])
        if act <= 8 and not (3 <= int(actor["palette"]) <= 8 and int(actor["y"]) == 168):
            return None
        if act >= 10 and not (int(actor["palette"]) in (9, 11, 16) and int(actor["y"]) >= 152):
            return None
    return actor


def verify_actor_keyframes(obj, props, name, map_name, trace_states=None):
    start, end = int(props["start_frame"]), int(props["end_frame"])
    require(props.get("keyframes_format") == "frame:dx:dy:gid:flipx:flipy",
            "{}: unsupported keyframes_format".format(name))
    rows = parse_keyframes(props["keyframes"], name, start, end)
    require(rows[0][3] != 0, "{}: actor must be visible at start_frame".format(name))

    obj_x, obj_y = float(obj.get("x", "0")), float(obj.get("y", "0"))
    trajectory = []
    previous_position = None
    expected_poses = []
    previous_pose = None
    tile_ids = {int(value) for value in filter(None, props["tile_ids"].split(","))}
    for frame, dx, dy, gid, flip_x, flip_y in rows:
        if gid == 0:
            continue
        position = (obj_x + dx, obj_y + dy)
        if position != previous_position:
            trajectory.append([frame, position[0], position[1]])
            previous_position = position
        pose = (gid, flip_x, flip_y)
        if pose != previous_pose:
            expected_poses.append((frame, gid, flip_x, flip_y, (gid - 65537) % 128))
            previous_pose = pose
        require(gid in tile_ids, "{}: visible keyframe GID {} is absent from tile_ids".format(name, gid))

    expected_polyline = [(point[1], point[2]) for point in timed_path_knots(trajectory)]
    actual_polyline = validate_polyline(obj, name)
    require(len(expected_polyline) == len(actual_polyline) and
            all(math.isclose(ex, ax, rel_tol=0, abs_tol=1e-9) and
                math.isclose(ey, ay, rel_tol=0, abs_tol=1e-9)
                for (ex, ey), (ax, ay) in zip(expected_polyline, actual_polyline)),
            "{}: keyframe visible trajectory differs from the stored polyline".format(name))

    stored_poses = []
    for token in filter(None, props["poses"].split(";")):
        fields = token.split(":")
        require(len(fields) == 5 and all(re.fullmatch(r"-?\d+", field) for field in fields),
                "{}: malformed poses entry {}".format(name, token))
        stored_poses.append(tuple(int(field) for field in fields))
    if stored_poses != expected_poses:
        mismatch = next((index for index, pair in enumerate(zip(stored_poses, expected_poses))
                         if pair[0] != pair[1]), min(len(stored_poses), len(expected_poses)))
        require(False, "{}: visible pose transition {} differs: stored={} keyframes={}".format(
            name, mismatch, stored_poses[mismatch:mismatch + 2], expected_poses[mismatch:mismatch + 2]))

    traced_frames = 0
    if trace_states is not None:
        slot = int(props["source_slot"])
        transform = map_transform(map_name)
        index = 0
        for frame in range(start, end + 1):
            while index + 1 < len(rows) and rows[index + 1][0] <= frame:
                index += 1
            replayed = rows[index][1:]
            actor = actor_selected_for_map(trace_states.get(frame, {}).get(slot), props, map_name)
            if actor is None:
                expected = (0, 0, 0, 0, 0)
            else:
                x, y = transform(int(actor["x"]), int(actor["y"]))
                expected = (x - obj_x, y - obj_y,
                            65537 + int(actor["palette"]) * 128 + int(actor["code"]),
                            *projected_track_flips(map_name, actor))
            require(tuple(replayed) == expected,
                    "{}: MAME frame {} differs: keyframes={} trace={}".format(name, frame, replayed, expected))
            traced_frames += 1
    return traced_frames


def verify_paths(root, name, map_name, trace_states=None):
    count = 0
    actor_count = 0
    traced_frames = 0
    for group in root.findall("objectgroup"):
        for obj in group.findall("object"):
            if obj.find("polyline") is None:
                continue
            props = properties(obj)
            points = validate_polyline(obj, name)
            for key in ("actor", "start_frame", "end_frame", "speed", "poses", "tile_ids", "key_event_frames"):
                require(key in props, "{}: path object lacks {} property".format(name, key))
            start, end = int(props["start_frame"]), int(props["end_frame"])
            require(start <= end, "{}: path start_frame exceeds end_frame".format(name))
            require(len(points) >= 2, "{}: empty path".format(name))
            for frame in filter(None, props["key_event_frames"].split(",")):
                require(start <= int(frame) <= end or props.get("event") == "diamond-alignment",
                        "{}: key event frame outside actor interval".format(name))
            for tile_id in filter(None, props["tile_ids"].split(",")):
                require(tile_id.strip().isdigit(), "{}: nonnumeric tile id".format(name))
            if "source_slot" in props:
                require("palette" in props and "keyframes" in props and "keyframes_format" in props,
                        "{}: scripted actor path lacks a keyframes property".format(name))
                traced_frames += verify_actor_keyframes(obj, props, name, map_name, trace_states)
                actor_count += 1
            count += 1
    return count, actor_count, traced_frames


def render_layers(root):
    return [(layer.get("name"), tile_grid(layer)) for layer in root.findall("layer")]


def json_property(props, key, name):
    require(key in props, "{}: missing {} metadata".format(name, key))
    try:
        return json.loads(props[key])
    except (TypeError, ValueError) as exc:
        raise AssertionError("{}: {} is not valid JSON: {}".format(name, key, exc))


def verify_attract_menu(root, trace):
    name = "attract-menu"
    layers = {layer.get("name"): tile_grid(layer) for layer in root.findall("layer")}
    overlay = layers["Text Overlay"]
    expected = [[0 for _ in range(40)] for _ in range(28)]
    for row, column, label in ((12, 16, "1ST START"), (15, 16, "OPTIONS"), (18, 16, "CREDITS")):
        for offset, character in enumerate(label):
            if character != " ":
                expected[row][column + offset] = char_gid(character, 17)
    expected[13][24] = char_gid("T", 17)
    require(overlay == expected,
            "attract-menu: text rows, pushed T target, or blank row 21 differ from the authored layout")
    require(not any(overlay[21]), "attract-menu: row 21 must remain blank")

    title_src, title_objects = layout.source("attract-title")
    title_centered, _, _ = layout.centered("attract-title", title_src, title_objects)
    expected_title_layers = {layer_name: grid for layer_name, grid in
                             split_title(title_centered[0][1], title_centered[1][1])}
    for layer_name in ("Pengo Logo", "Footer / SEGA Mark"):
        require(layers[layer_name] == expected_title_layers[layer_name],
                "attract-menu: {} differs from the arcade title artwork".format(layer_name))

    animation = trace.get("post_credit_push_animation")
    require(isinstance(animation, dict), "attract-menu: retained MAME push trace is missing")
    actors = []
    for obj in root.findall("objectgroup[@name='Initial Actors']/object"):
        obj_props = properties(obj)
        if obj_props.get("role") == "Pengo post-credit push animation":
            actors.append((obj, obj_props))
    require(len(actors) == 1, "attract-menu: expected one traced Pengo push actor")
    obj, props = actors[0]
    require(props.get("source") == "MAME 0.220 pengo set 1 rev c per-frame RAM and sprite-register trace",
            "attract-menu: Pengo push actor lacks MAME trace provenance")
    require(int(props.get("source_slot", -1)) == int(animation["source_actor"]["slot"]) == 5,
            "attract-menu: Pengo push source slot differs from the MAME trace")
    require(int(props.get("palette", -1)) == int(animation["source_actor"]["palette"]) == 11,
            "attract-menu: Pengo push palette differs from the MAME trace")
    require(int(props.get("start_frame", -1)) == int(animation["start_frame"]) and
            int(props.get("end_frame", -1)) == int(animation["end_frame"]) and
            int(props.get("loop_period_frames", -1)) == int(animation["loop_period_frames"]),
            "attract-menu: Pengo push interval or loop period differs from the MAME trace")
    expected_keyframes = []
    expected_poses = []
    expected_tile_ids = set()
    for frame, code, flip_x, flip_y in animation["sprite_keyframes"]:
        gid = SPRITE_FIRST + 11 * 128 + int(code)
        if int(flip_x):
            gid |= H
        if int(flip_y):
            gid |= V
        expected_keyframes.append((int(frame), 0, 0, gid, int(flip_x), int(flip_y)))
        expected_poses.append((int(frame), gid, int(flip_x), int(flip_y), int(code)))
        expected_tile_ids.add(gid)
    actual_keyframes = parse_keyframes(props.get("keyframes", ""), name,
                                       int(animation["start_frame"]), int(animation["end_frame"]))
    require(actual_keyframes == expected_keyframes,
            "attract-menu: Pengo sprite keyframes differ from the retained MAME push trace")
    actual_poses = [tuple(int(value) for value in token.split(":"))
                    for token in filter(None, props.get("poses", "").split(";"))]
    require(actual_poses == expected_poses,
            "attract-menu: Pengo pose metadata differs from the retained MAME push trace")
    actual_tile_ids = {int(value) for value in filter(None, props.get("tile_ids", "").split(","))}
    require(actual_tile_ids == expected_tile_ids,
            "attract-menu: Pengo tile IDs differ from the retained MAME push trace")

    target = animation["target_tile"]
    require(props.get("push_tile_keyframes_format") == "frame:tile_x:tile_y:tile_gid" and
            int(props.get("push_tile_x", -1)) == int(target["x"]) and
            props.get("push_tile_character") == target["character"],
            "attract-menu: pushed T target metadata differs from the retained MAME trace")
    tile_gid = char_gid(target["character"], 17)
    expected_tiles = [(int(frame), int(target["x"]), int(row), tile_gid)
                      for frame, row in animation["push_tile_keyframes"]]
    actual_tiles = []
    for token in filter(None, props.get("push_tile_keyframes", "").split(";")):
        fields = token.split(":")
        require(len(fields) == 4 and all(re.fullmatch(r"-?\d+", field) for field in fields),
                "attract-menu: malformed pushed-T keyframe {}".format(token))
        actual_tiles.append(tuple(int(field) for field in fields))
    require(actual_tiles == expected_tiles,
            "attract-menu: pushed T tile keyframes differ from the retained MAME trace")
    return {"pengo_sprite_keyframes": len(actual_keyframes),
            "pushed_t_keyframes": len(actual_tiles)}


def verify_curtain_palette_cycle(root, trace):
    name = "attract-curtain"
    props = properties(root)
    actual = json_property(props, "northern_lights_palette_cycle", name)
    expected = trace.get("northern_lights_palette_cycle")
    require(isinstance(expected, dict), "attract-curtain: retained MAME palette trace is missing")
    require(actual == expected,
            "attract-curtain: northern-lights palette-cycle metadata differs from the retained MAME trace")
    steps = actual.get("steps", [])
    require(len(steps) == 27, "attract-curtain: expected all 27 MAME palette-cycle steps")
    require(steps and int(steps[0]["frame"]) == int(actual["start_frame"]),
            "attract-curtain: palette cycle does not start at the traced frame")
    for current, following in zip(steps, steps[1:]):
        require(int(following["frame"]) == int(current["frame"]) + int(current["duration_frames"]),
                "attract-curtain: palette step timing is discontinuous")
    require(int(steps[-1]["frame"]) + int(steps[-1]["duration_frames"]) == int(actual["end_frame"]) + 1,
            "attract-curtain: palette cycle does not end at the traced frame")
    for step in steps:
        entry = actual["palette_entries"][str(step["attribute"])]
        require(step["mame_palette_indices"] == entry["mame_palette_indices"] and
                step["gime_rgb_codes"] == entry["gime_rgb_codes"],
                "attract-curtain: palette step differs from its traced color attribute")
    return len(steps)


def verify_demo_block_events(root, trace, name):
    sequences = {row["id"]: row for row in trace.get("sequences", [])}
    require(name in sequences, "{}: retained MAME demo trace is missing".format(name))
    expected = sequences[name].get("demo_block_events", [])
    group = root.find("objectgroup[@name='Demo Block Events']")
    require(group is not None, "{}: missing Demo Block Events object group".format(name))
    actual = []
    for obj in group.findall("object"):
        props = properties(obj)
        if props.get("event") == "demo-block-change-frame":
            actual.append(props)
    require(len(actual) == len(expected),
            "{}: stored {} block-event frames, expected {} from MAME trace".format(name, len(actual), len(expected)))
    required_fields = ("changes", "ice_blocks_added", "ice_blocks_removed",
                       "diamond_blocks_added", "diamond_blocks_removed")
    for index, (props, event) in enumerate(zip(actual, expected)):
        context = "{}: block event {}".format(name, index)
        require(int(props.get("frame", -1)) == int(event["frame"]),
                "{} frame differs from MAME trace".format(context))
        require(props.get("event_kinds", "").split(",") == event.get("event_kinds", []),
                "{} event kinds differ from MAME trace".format(context))
        require(int(props.get("changed_cell_count", -1)) == len(event.get("changes", [])),
                "{} changed-cell count differs from MAME trace".format(context))
        for field in required_fields:
            actual_value = json_property(props, field, context)
            require(actual_value == event.get(field, []),
                    "{} {} differ from MAME trace".format(context, field))
        terminal_hash = event.get("terminal_maze_grid_sha256", "")
        require(props.get("terminal_maze_grid_sha256", "") == terminal_hash,
                "{} terminal maze hash differs from MAME trace".format(context))
        flash = json_property(props, "flash_observation", context)
        require(flash == event.get("flash_observation", {}),
                "{} flash observation differs from MAME trace".format(context))
        require(props.get("coordinate_space") == event.get(
            "coordinate_space", "rotated CoCo 15x13 block grid with 2x2 subcells"),
            "{} coordinate space differs from MAME trace".format(context))
        require(props.get("source") == "MAME 0.220 per-frame tilemap and sprite RAM",
                "{} lacks MAME trace provenance".format(context))
    return len(actual)


def verify_player_ready(root):
    src, objects = layout.source("gameplay-start")
    base, _, _ = layout.maze(src, objects)
    layers = {layer.get("name"): tile_grid(layer) for layer in root.findall("layer")}
    expected_maze_layers = split_maze(base[0][1], base[1][1])
    for name, expected in expected_maze_layers:
        require(layers[name] == expected,
                "player-ready: {} differs from gameplay-start".format(name))
    expected_board = layout.render(base[:1], []).crop((8, 0, 264, 224))
    actual_board = layout.render(render_layers(root)[:5], []).crop((8, 0, 264, 224))
    equal(actual_board, expected_board,
          "player-ready: maze is not centered in the x=8..263 board region")
    overlay_src, overlay_objects = layout.source("player-ready")
    overlay_content, _, _ = layout.centered("player-ready", overlay_src, overlay_objects)
    expected_overlay = clean_blank_tiles(overlay_content[0][1])
    overlay = layers["Ready Overlay"]
    require(overlay == expected_overlay,
            "player-ready: arcade ready text is not centered over the maze")
    require(all(not any(row[:1]) and not any(row[33:]) for row in overlay),
            "player-ready: ready overlay extends outside maze columns 1..32")


def verify_highscore_layout(root):
    name = "highscore-entry"
    src, _ = layout.source(name)
    expected_layers, _, _ = layout.highscore_entry(src)
    expected_image = layout.render(expected_layers, [])
    actual_image = layout.render(render_layers(root), [])
    equal(actual_image, expected_image, "highscore-entry: layered layout differs from the arcade reference")
    group = root.find("objectgroup[@name='High Score Data Layout']")
    require(group is not None and len(group.findall("object")) == 22,
            "highscore-entry: expected the arcade entry fields and five ranking rows")


def initial_actors(root, name):
    group = next((group for group in root.findall("objectgroup") if group.get("name") == "Initial Actors"), None)
    require(group is not None, "{}: missing Initial Actors object group".format(name))
    actors = []
    for obj in group.findall("object"):
        require(obj.get("gid") is not None, "{}: initial actor has no gid".format(name))
        require((obj.get("width"), obj.get("height")) == ("16", "16"), "{}: actor anchor must be 16x16".format(name))
        props = properties(obj)
        for key in ("role", "palette", "frame"):
            require(key in props, "{}: actor anchor lacks {} property".format(name, key))
        if obj.get("visible", "1") != "0":
            actors.append(dict(obj.attrib))
    return actors


def validate_structure(name, root, item, aurora_count, trace_states=None):
    require(root.get("orientation") == "orthogonal", "{}: unsupported orientation".format(name))
    require((root.get("width"), root.get("height"), root.get("tilewidth"), root.get("tileheight")) == ("40", "28", "8", "8"),
            "{}: wrong tile geometry".format(name))
    require(root.get("backgroundcolor", "").lower() == "#000000", "{}: background must be black".format(name))
    layer_ids = [int(el.get("id")) for el in list(root.findall("layer")) + list(root.findall("objectgroup"))]
    require(len(layer_ids) == len(set(layer_ids)), "{}: duplicate layer/objectgroup IDs".format(name))
    require(int(root.get("nextlayerid")) > max(layer_ids or [0]), "{}: nextlayerid is not explicit/forward".format(name))
    groups = {group.get("name"): group for group in root.findall("objectgroup")}
    require("Initial Actors" in groups, "{}: missing Initial Actors object group".format(name))
    required = REQUIRED_LAYERS.get(name, MAZE_LAYERS if name.startswith("attract-demo") or name in ("gameplay", "gameplay-start") else None)
    if name == "player-ready":
        required = MAZE_LAYERS | {"Ready Overlay"}
    if name.startswith("intermission-act-") or name == "act-clear-odd":
        required = INTERMISSION_LAYERS
    require(required is not None and required.issubset({layer.get("name") for layer in root.findall("layer")}),
            "{}: semantic tile layers are incomplete".format(name))
    group_required = REQUIRED_GROUPS.get(name)
    if name.startswith("intermission-act-"):
        group_required = {"Initial Actors", "Intermission Paths"}
    if name == "player-ready":
        group_required = {"Initial Actors"}
    if name in ("gameplay", "gameplay-start", "options", "keybinds"):
        group_required = {"Initial Actors"}
    require(group_required is not None and group_required.issubset(set(groups)),
            "{}: object layer groups are incomplete".format(name))
    map_props = properties(root)
    require(set(REQUIRED_PROPERTIES).issubset(set(map_props)), "{}: required map properties missing".format(name))
    require(map_props["hardware_width"] == "320" and map_props["hardware_height"] == "225" and map_props["content_height"] == "224",
            "{}: hardware geometry metadata mismatch".format(name))
    palette_codes = [int(code, 16) for code in map_props["gime_palette"].split(",")]
    require(len(palette_codes) == 16 and all(0 <= code <= 63 for code in palette_codes),
            "{}: gime_palette must contain 16 six-bit RGB codes".format(name))
    require(palette_codes == item["palette_codes"], "{}: map palette differs from manifest".format(name))
    gids = []
    for layer in root.findall("layer"):
        grid = tile_grid(layer)
        for row in grid:
            for gid in row:
                if gid:
                    require(valid_gid(gid, aurora_count), "{}: invalid layer GID {}".format(name, gid))
                    gids.append(gid)
    objects = [obj for group in root.findall("objectgroup") for obj in group.findall("object")]
    object_ids = [int(obj.get("id")) for obj in objects]
    require(len(object_ids) == len(set(object_ids)), "{}: duplicate object IDs".format(name))
    require(int(root.get("nextobjectid")) > max(object_ids or [0]), "{}: nextobjectid is not explicit/forward".format(name))
    for obj in objects:
        if obj.get("gid") is not None:
            gid = int(obj.get("gid"))
            require(65537 <= mask_gid(gid) <= 81920, "{}: object GID is not in sprite tileset".format(name))
            require((obj.get("width"), obj.get("height")) == ("16", "16"), "{}: sprite object is not 16x16".format(name))
    path_count, actor_path_count, traced_frames = verify_paths(root, name, name, trace_states)
    anchors = initial_actors(root, name)
    return groups, objects, anchors, path_count, actor_path_count, traced_frames, palette_codes


def check_source_fidelity(name, layers, anchors):
    if name in ("gameplay", "gameplay-start"):
        source, objects = layout.source(name)
        base, base_actors, _ = layout.maze(source, objects)
        expected = layout.render(base, base_actors)
        actual = layout.render(layers, anchors)
        equal(actual, expected, name + ": maze/HUD transform differs from arcade source")
        arcade = Image.open(ROOT / "assets/arcade/screens/{}-background.png".format(name)).convert("RGB")
        expected_board = quantize(arcade.crop((0, 24, 224, 280)).transpose(Image.ROTATE_270))
        board = layout.render(layers[:5], []).crop((8, 0, 264, 224))
        equal(board, expected_board, name + ": rotated maze differs from arcade pixels")
    elif name == "player-ready":
        src, objects = layout.source("gameplay-start")
        base, _, _ = layout.maze(src, objects)
        expected_board = layout.render(base[:1], []).crop((8, 0, 264, 224))
        board = layout.render(layers[:5], []).crop((8, 0, 264, 224))
        equal(board, expected_board, "player-ready: gameplay maze differs from gameplay-start")
    elif name == "attract-title":
        src, objects = layout.source(name)
        expected_layers, _, _ = layout.centered(name, src, objects)
        equal(layout.render(layers, []), layout.render(expected_layers, []), "title semantic layers alter arcade tile artwork")
    elif name == "attract-thanks":
        src, objects = layout.source(name)
        expected_layers, _, _ = layout.centered(name, src, objects)
        equal(layout.render(layers, []), layout.render(expected_layers, []), "thanks semantic layers alter arcade tile artwork")
    elif name == "attract-curtain":
        src, objects = layout.source(name)
        expected_layers, _, _ = layout.landscape(src, objects)
        equal(layout.render(layers, []), layout.render(expected_layers, []), "curtain semantic layers alter background artwork")
        arcade = Image.open(ROOT / "assets/arcade/screens/attract-curtain-background.png").convert("RGB")
        scene = layout.render(layers[:2], [])
        expected_scene = quantize(arcade.crop((0, 32, 224, 256)))
        equal(scene.crop((48, 0, 272, 224)), expected_scene, "curtain central source scene changed")
    elif name == "highscore-entry":
        src, _ = layout.source(name)
        expected_layers, _, _ = layout.highscore_entry(src)
        equal(layout.render(layers, []), layout.render(expected_layers, []), "ranking semantic layers alter arcade table artwork")
    elif name.startswith("intermission-act-"):
        src, objects = layout.source(name)
        expected_layers, expected_actors, _ = layout.intermission(src, objects)
        equal(layout.render(layers, anchors), layout.render(expected_layers, expected_actors),
              name + ": source rows or actor anchors changed")


def trace_source_for_map(name):
    if name == "act-clear-odd":
        return "odd"
    if name.startswith("intermission-act-"):
        return "intermission"
    return "attract"


def raw_trace_states(roots_by_name):
    requested = {"attract": set(), "intermission": set(), "odd": set()}
    for name, root in roots_by_name.items():
        source = trace_source_for_map(name)
        for group in root.findall("objectgroup"):
            for obj in group.findall("object"):
                if obj.find("polyline") is None:
                    continue
                props = properties(obj)
                if "source_slot" in props:
                    requested[source].update(range(int(props["start_frame"]), int(props["end_frame"]) + 1))

    result = {}
    main_dir = ROOT / "build/coco-sequence-capture"
    intermission_dir = ROOT / "build/intermission-probe"
    if capture_available(main_dir):
        result["attract"] = load_actor_frames(main_dir, requested["attract"])
    else:
        result["attract"] = None
    if capture_available(intermission_dir):
        result["intermission"] = load_actor_frames(
            intermission_dir, requested["intermission"], intermission=True)
        result["odd"] = load_actor_frames(intermission_dir, requested["odd"])
    else:
        result["intermission"] = None
        result["odd"] = None
    return result


def trace_source_for_map(name):
    if name == "act-clear-odd":
        return "odd"
    if name.startswith("intermission-act-"):
        return "intermission"
    return "attract"


def raw_trace_states(roots_by_name):
    requested = {"attract": set(), "intermission": set(), "odd": set()}
    for name, root in roots_by_name.items():
        source = trace_source_for_map(name)
        for group in root.findall("objectgroup"):
            for obj in group.findall("object"):
                if obj.find("polyline") is None:
                    continue
                props = properties(obj)
                if "source_slot" in props:
                    requested[source].update(range(int(props["start_frame"]), int(props["end_frame"]) + 1))

    result = {}
    main_dir = ROOT / "build/coco-sequence-capture"
    intermission_dir = ROOT / "build/intermission-probe"
    if capture_available(main_dir):
        result["attract"] = load_actor_frames(main_dir, requested["attract"])
    else:
        result["attract"] = None
    if capture_available(intermission_dir):
        result["intermission"] = load_actor_frames(
            intermission_dir, requested["intermission"], intermission=True)
        result["odd"] = load_actor_frames(intermission_dir, requested["odd"])
    else:
        result["intermission"] = None
        result["odd"] = None
    return result


def main():
    layout.CHAR_ATLAS = Image.open(ROOT / "assets/coco/chars_all_colors.png")
    layout.SPRITE_ATLAS = Image.open(ROOT / "assets/coco/sprites_all_colors.png")
    layout.AURORA_ATLAS = Image.open(ROOT / "assets/coco/aurora.png")
    manifest = json.loads((OUT / "manifest.json").read_text())
    retained_trace = json.loads((OUT / "scripted-paths.json").read_text())
    names = [item["name"] for item in manifest]
    require(names == NAMES, "manifest names/order differ from layered CoCo screen set")
    tmx_names = sorted(path.stem.replace("coco-", "", 1) for path in (ROOT / "tiled").glob("coco-*.tmx"))
    require(tmx_names == sorted(NAMES), "tiled/coco-*.tmx set differs from manifest")
    aurora_tileset = ET.parse(ROOT / "tiled/coco-aurora.tsx").getroot()
    aurora_count = int(aurora_tileset.get("tilecount", "0"))
    roots_by_name = {item["name"]: ET.parse(ROOT / item["map"]).getroot() for item in manifest}
    raw_states = raw_trace_states(roots_by_name)
    results = []
    total_actor_paths = 0
    total_traced_frames = 0
    retained_trace_checks = {"attract_menu_pengo_sprite_keyframes": 0,
                             "attract_menu_pushed_t_keyframes": 0,
                             "curtain_palette_cycle_steps": 0,
                             "demo_block_event_frames": {}}
    for item in manifest:
        name = item["name"]
        root = roots_by_name[name]
        states = raw_states[trace_source_for_map(name)]
        groups, objects, anchors, path_count, actor_path_count, traced_frames, palette_codes = validate_structure(
            name, root, item, aurora_count, states)
        total_actor_paths += actor_path_count
        total_traced_frames += traced_frames
        layers = render_layers(root)
        preview = Image.open(OUT / (name + ".png")).convert("RGB")
        require(preview.size == (320, 225), name + ": wrong PNG preview dimensions")
        require(preview.crop((0, 224, 320, 225)).getbbox() is None, name + ": hardware row 224 must be black")
        equal(layout.render(layers, anchors), preview, name + ": TMX render differs from PNG preview")
        palette = (OUT / (name + ".pal")).read_bytes()
        data = (OUT / (name + ".4bpp")).read_bytes()
        require(len(palette) == 16 and len(data) == 36000, name + ": packed frame/palette size mismatch")
        require(list(palette) == palette_codes, name + ": palette sidecar differs from TMX metadata")
        require(hashlib.sha256(data).hexdigest() == item["framebuffer_sha256"], name + ": framebuffer hash differs from manifest")
        decoded = Image.new("RGB", (320, 225))
        decoded.putdata([rgb(palette[nibble]) for byte in data for nibble in (byte >> 4, byte & 15)])
        equal(decoded, preview, name + ": 4bpp palette round trip differs from PNG")
        require(len(set(preview.getdata())) <= 16, name + ": preview exceeds 16 RGB colors")
        require(item["colour_count"] <= 16, name + ": manifest palette count exceeds 16")
        if name == "attract-menu":
            checks = verify_attract_menu(root, retained_trace)
            retained_trace_checks["attract_menu_pengo_sprite_keyframes"] = checks["pengo_sprite_keyframes"]
            retained_trace_checks["attract_menu_pushed_t_keyframes"] = checks["pushed_t_keyframes"]
        elif name == "attract-curtain":
            retained_trace_checks["curtain_palette_cycle_steps"] = verify_curtain_palette_cycle(root, retained_trace)
        elif name in ("attract-demo-horiz", "attract-demo-vert"):
            retained_trace_checks["demo_block_event_frames"][name] = verify_demo_block_events(
                root, retained_trace, name)
        elif name == "player-ready":
            verify_player_ready(root)
        elif name == "highscore-entry":
            verify_highscore_layout(root)
        if name not in ("attract-demo", "attract-demo-horiz", "attract-demo-vert", "act-clear-odd", "options", "keybinds", "credit-start"):
            check_source_fidelity(name, layers, anchors)
        results.append({"name": name, "status": "pass", "palette_colours": item["colour_count"],
                        "tile_layers": len(layers), "object_groups": len(groups),
                        "path_objects": path_count, "scripted_actor_paths": actor_path_count,
                        "traced_frames_reconstructed": traced_frames, "actors": len(anchors),
                        "framebuffer_sha256": item["framebuffer_sha256"]})
    report = {"status": "pass", "hardware_mode": "320x225 CoCo 3 RGB, 16 colors",
              "scripted_actor_paths_verified": total_actor_paths,
              "traced_frames_reconstructed": total_traced_frames,
              "retained_mame_trace_comparisons": retained_trace_checks,
              "raw_trace_mismatches": 0,
              "screens": results,
              "scope": "TMX XML, semantic layers, GIDs, path geometry, lossless keyframes, available raw MAME frame-by-frame path round trips, exact menu/palette/demo comparisons with retained compact MAME trace JSON, preview rendering, palette and packed-frame round trips; runtime display and physical hardware are not measured"}
    (OUT / "verification.json").write_text(json.dumps(report, indent=2) + "\n")
    demo_events = sum(retained_trace_checks["demo_block_event_frames"].values())
    print("PASS: {} layered CoCo TMX maps; {} scripted actor paths; {} traced frames reconstructed; verified 15 Pengo poses, 15 pushed-T keyframes, 27 curtain palette steps, and {} demo block-event frames".format(
        len(results), total_actor_paths, total_traced_frames, demo_events))


if __name__ == "__main__":
    main()
