"""Compile window-local Phase 2 art from retained arcade and Tiled sources."""
from functools import lru_cache
from itertools import groupby
import json
from pathlib import Path
import xml.etree.ElementTree as ET

from PIL import Image

from gmc_lzss import compress

ROOT = Path(__file__).resolve().parents[1]
WINDOW = 0xE000
LIMIT = 0x1E00
STRIDE = 160
FIXED_PENS = (0, 4, 5, 1, 2, 9, 3, 6, 8, 7, 10, 11, 14, 15, 12)
BODY_SLOT = 15
BODY_PENS = (3, 2, 6, 7, 10, 11, 12, 13) * 2
SHADE = {(0, 222, 255): 0x19, (222, 222, 0): 0x30}
BLOCKS = [("empty", None, 9), ("ice", 0x18, 9), ("egg_flash", 0x18, 12),
          *((f"break_{step}", 0x60 + 4 * step, 9) for step in range(8)),
          ("diamond", 0x1C, 9), ("diamond_flash", 0x1C, 12)]
WALLS = {"vertical": (0x10, 0x10), "horizontal": (0x11, 0x11),
         "vertical_shaken": (0x15, 0x14), "vertical_shaken_reverse": (0x14, 0x15),
         "horizontal_shaken": (0x12, 0x13), "horizontal_shaken_reverse": (0x13, 0x12),
         "corner": (0x11,)}
GLYPHS = {**{chr(code): code for code in range(0x30, 0x3A)},
          **{chr(code): code for code in range(0x41, 0x5B)},
          "SPACE": 0x20, "PERIOD": 0x3A, "COMMA": 0x3B, "QUOTE": 0x3C,
          "BANG": 0x3D, "APOSTROPHE": 0x3E, "DASH": 0x3F, "BEE": 0x16,
          "LIFE_TL": 0x24, "LIFE_TR": 0x25, "LIFE_BL": 0x26, "LIFE_BR": 0x27}
SCORE_SPRITES = {100: 0x20, 400: 0x21, 1600: 0x22, 3200: 0x23, 6400: 0x24}
ADAPTED_SCORES = (500, 5000, 10000)
SCREEN_GROUPS = {
    0x39: ("attract-curtain", "attract-thanks"),
    0x3A: ("attract-title", "gameplay-start", "player-ready", "highscore-entry", "credit-start"),
    0x3B: (*[f"intermission-act-{act}" for act in range(2, 17, 2)], "gameplay", "attract-demo"),
}
PRESENTATION_SCREEN_GROUPS = {
    0x39: SCREEN_GROUPS[0x39],
    0x3A: ("attract-title", "highscore-entry", "attract-menu"),
    0x1F: ("attract-demo-vert", "attract-demo-horiz", "player-ready"),
    0x3B: (*SCREEN_GROUPS[0x3B][:-1], "gameplay-start", "act-clear-odd"),
}


def u16(value):
    return value.to_bytes(2, "big")


def packed(pixels):
    pairs = iter(pixels)
    return bytes((high << 4) | low for high, low in zip(pairs, pairs))


def gime(rgb):
    red, green, blue = (round(channel / 85) for channel in rgb)
    return ((red & 2) << 4) | ((green & 2) << 3) | ((blue & 2) << 2) | (
        (red & 1) << 2) | ((green & 1) << 1) | (blue & 1)


@lru_cache(maxsize=None)
def arcade(name):
    return json.loads((ROOT / "assets/arcade" / f"{name}.json").read_text())


def palettes():
    prom = arcade("palette")
    results = []
    for body in BODY_PENS:
        rgbs = [tuple(prom[pen]) for pen in (*FIXED_PENS, body)]
        codes = bytes(SHADE.get(rgb, gime(rgb)) for rgb in rgbs)
        if len(set(codes)) != len(set(rgbs)):
            raise ValueError("distinct arcade RGB pens collide in gameplay palette")
        results.append(codes)
    return results


def tile_slots(code, attr):
    lookup = arcade("color_lookup")[attr]
    return rotate([[FIXED_PENS.index(lookup[pixel]) for pixel in row] for row in arcade("chars")[code]])


def rotate(rows):
    return [list(column) for column in zip(*rows[::-1])]


def block_pixels(base, attr):
    if base is None:
        return [[0] * 16 for _ in range(16)]
    return rotate(upright_quartet(base, attr))


def upright_quartet(base, attr):
    tiles = [tile_slots(base + offset, attr) for offset in range(4)]
    return [left + right for pair in (tiles[:2], tiles[2:]) for left, right in zip(*pair)]


def wall_pixels(name, codes):
    tiles = [tile_slots(code, 9) for code in codes]
    if len(tiles) == 1:
        return rotate(tiles[0])
    return rotate([left + right for left, right in zip(*tiles)] if name.startswith("vertical") else
                  tiles[0] + tiles[1])


def glyph_mask(code):
    return bytes(sum((pixel != 0) << (7 - col) for col, pixel in enumerate(row))
                 for row in rotate(arcade("chars")[code]))


def sprite_sources():
    variants = []
    for group, base, attr in (("pengo_walk", 0, 11), ("pengo_push", 6, 11),
                              ("bee_walk", 0x12, 1), ("bee_dig", 0x26, 1),
                              ("bee_break", 0x2C, 1), ("bee_squashed", 0x0C, 1)):
        for direction, delta, mirror in (("up", 0, False), ("down", 2, False),
                                         ("left", 4, False), ("right", 4, True)):
            for frame in range(2):
                variants.append((f"{group}_{direction}_{frame}", base + delta + frame, attr, mirror))
    variants.extend((name, code, attr, False) for name, code, attr in (
        ("pengo_death_0", 0x1A, 11), ("pengo_death_1", 0x1B, 11),
        ("pengo_celebrate_0", 0x1E, 11), ("pengo_celebrate_1", 0x1F, 11),
        ("bee_stunned_0", 0x18, 1), ("bee_stunned_1", 0x19, 1)))
    variants.extend((f"bee_hatch_{frame}", 0x37 - frame, 1, False) for frame in range(6))
    variants.extend((f"score_{score}", code, 28, False) for score, code in SCORE_SPRITES.items())
    return variants


def sprite_pixels(source):
    name, code, attr, mirror = source
    raw = rotate(arcade("sprites")[code])
    lookup = arcade("color_lookup")[attr]
    slots = [BODY_SLOT if name.startswith("bee_") and pen == 2 else FIXED_PENS.index(color)
             for pen, color in enumerate(lookup)]
    return [[slots[pixel] for pixel in (row[::-1] if mirror else row)] for row in raw]


def popup_pixels(score):
    if score == 500:
        return upright_quartet(0x98, 0x10)
    rows = [[0] * 16 for _ in range(16)]
    digits = str(score)
    step = 3 if len(digits) == 5 else 4
    start = (16 - (step * (len(digits) - 1) + 3)) // 2
    for digit, value in enumerate(digits):
        glyph = rotate(arcade("chars")[ord(value)])
        occupied = [(x, y) for y, row in enumerate(glyph) for x, pixel in enumerate(row) if pixel]
        left, right = min(x for x, _ in occupied), max(x for x, _ in occupied)
        top, bottom = min(y for _, y in occupied), max(y for _, y in occupied)
        for y in range(5):
            for x in range(3):
                if glyph[top + round(y * (bottom - top) / 4)][left + round(x * (right - left) / 2)]:
                    rows[5 + y][start + digit * step + x] = FIXED_PENS.index(6)
    return rows


def sparse(rows, odd):
    stream = bytearray()
    previous = 0
    for y, row in enumerate(rows):
        pixels = [0] * odd + row + [0] * odd
        pairs = zip(pixels[::2], pixels[1::2])
        for mask, run in groupby(enumerate(pairs), lambda pair: tuple(map(bool, pair[1]))):
            if not any(mask):
                continue
            items = list(run)
            for values in ([items] if all(mask) else [[item] for item in items]):
                target = y * STRIDE + values[0][0]
                delta = target - previous
                while delta >= 255:
                    stream.extend((0x80, 255))
                    delta -= 255
                count = len(values)
                stream.extend((count if all(mask) else (0x81 if mask[0] else 0x82), delta))
                stream.extend(high * 16 + low for _, (high, low) in values)
                previous = target + count
    return bytes(stream + b"\0\0")


def decode_sparse(stream, target, odd):
    cursor = dest = 0
    while cursor + 1 < len(stream):
        command, delta = stream[cursor:cursor + 2]
        cursor += 2
        dest += delta
        if command == 0x80 and delta == 255:
            continue
        if command == 0 and cursor == len(stream) and delta == 0 and dest <= 15 * STRIDE + 9:
            return target
        size = command if 1 <= command <= 8 else 1
        if (command not in (*range(1, 9), 0x81, 0x82) or dest // STRIDE > 15
                or dest % STRIDE + size > 8 + odd or cursor + size > len(stream)):
            break
        for value in stream[cursor:cursor + size]:
            mask = {0x81: 0x0F, 0x82: 0xF0}.get(command, 0)
            if value & mask:
                raise ValueError("masked sprite data overwrites a preserved nibble")
            target[dest] = (target[dest] & mask) | value
            dest += 1
        cursor += size
    raise ValueError("malformed sparse stream")


def checked_append(buffer, data, name):
    if not data or len(buffer) + len(data) > LIMIT:
        raise ValueError(f"{name}: object crosses the {LIMIT}-byte scoped page")
    address = WINDOW + len(buffer)
    buffer.extend(data)
    return address


def sprite_pages():
    pages = {page: bytearray() for page in range(0x35, 0x38)}
    records = {}
    for source in sprite_sources() + [(f"score_{score}", score, None, False) for score in ADAPTED_SCORES]:
        name, code, attr, mirror = source
        pixels = sprite_pixels(source) if attr is not None else popup_pixels(code)
        versions = []
        for odd in (0, 1):
            stream = sparse(pixels, odd)
            seed = bytes((0xDE,) * (STRIDE * 16))
            expected = bytearray(seed)
            for y, row in enumerate(pixels):
                for x, color in enumerate(row, odd):
                    if color:
                        index, shift = y * STRIDE + x // 2, 4 * (1 - x % 2)
                        expected[index] = (expected[index] & ~(15 << shift)) | (color << shift)
            if decode_sparse(stream, bytearray(seed), odd) != expected:
                raise ValueError(f"{name}: sparse stream did not match raw pixels")
            page = next((page for page, data in pages.items() if len(data) + len(stream) <= LIMIT), None)
            if page is None:
                raise ValueError(f"{name}: no scoped sprite page has room for this stream")
            address = checked_append(pages[page], stream, name)
            versions.append(dict(page=page, address=address, size=len(stream)))
        records[name] = dict(source=source[1:], versions=versions)
    return pages, records


@lru_cache(maxsize=None)
def read_screen(name):
    map_path = ROOT / "tiled" / f"coco-{name}.tmx"
    tmx = ET.parse(map_path).getroot()
    if (tmx.get("width"), tmx.get("height"), tmx.get("tilewidth"), tmx.get("tileheight")) != ("40", "28", "8", "8"):
        raise ValueError(f"{name}: expected a 40x28 8-pixel map")
    tilesets = []
    for tileset in tmx.findall("tileset"):
        path = map_path.parent / tileset.get("source")
        tsx = ET.parse(path).getroot()
        image = Image.open(path.parent / tsx.find("image").get("source")).convert("RGBA")
        tilesets.append((int(tileset.get("firstgid")), int(tsx.get("columns")),
                         int(tsx.get("tilecount")), tsx.get("tilewidth"), tsx.get("tileheight"), image))

    @lru_cache(maxsize=None)
    def tile(gid):
        base = gid & 0x0FFFFFFF
        first, columns, count, width, height, sheet = next(item for item in reversed(tilesets) if item[0] <= base)
        index = base - first
        if index >= count or (width, height) != ("8", "8"):
            raise ValueError(f"{name}: tile layer contains an invalid 8x8 tile ID {base}")
        x, y = (index % columns) * 8, (index // columns) * 8
        cell = sheet.crop((x, y, x + 8, y + 8))
        for flag, operation in ((0x20000000, Image.TRANSPOSE), (0x80000000, Image.FLIP_LEFT_RIGHT),
                                (0x40000000, Image.FLIP_TOP_BOTTOM)):
            if gid & flag:
                cell = cell.transpose(operation)
        return cell

    frame = Image.new("RGB", (320, 225))
    for layer in tmx.findall("layer"):
        data = layer.find("data")
        gids = list(map(int, data.text.split(",")))
        if data.get("encoding") != "csv" or len(gids) != 1120:
            raise ValueError(f"{name}: unsupported tile layer")
        if layer.get("visible") == "0":
            continue
        for index, gid in enumerate(gids):
            if gid & 0x0FFFFFFF:
                cell = tile(gid)
                frame.paste(cell, ((index % 40) * 8, (index // 40) * 8), cell)
    if name in ('attract-demo-horiz', 'attract-demo-vert'):
        from build_phase6_events import events
        snapshot = int(tmx.find("properties/property[@name='snapshot_frame']").get('value'))
        for event in reversed(events(tmx)):
            if int(event['frame']) > snapshot:
                continue
            for col, row, sx, sy, old_gid, _ in __import__('json').loads(event['changes']):
                cell = tile(old_gid | 0xA0000000)
                frame.paste(cell, ((2 + col*2 + sx)*8, (1 + row*2 + sy)*8), cell)
    if name == 'attract-menu':
        for obj in tmx.findall("objectgroup[@name='Initial Actors']/object"):
            if obj.find("properties/property[@name='keyframes']") is not None:
                continue
            gid = int(obj.get('gid'))
            base = gid & 0x0FFFFFFF
            first, columns, count, width, height, sheet = next(item for item in reversed(tilesets) if item[0] <= base)
            index = base - first
            xx, yy = index % columns * 16, index // columns * 16
            cell = sheet.crop((xx, yy, xx + 16, yy + 16))
            if gid & 0x80000000:
                cell = cell.transpose(Image.FLIP_LEFT_RIGHT)
            if gid & 0x40000000:
                cell = cell.transpose(Image.FLIP_TOP_BOTTOM)
            frame.paste(cell, (int(obj.get('x')), int(obj.get('y')) - 16), cell)
    return frame


def screen_gids(name):
    root = ET.parse(ROOT / 'tiled' / f'coco-{name}.tmx').getroot()
    gids = [0] * 1120
    for layer in root.findall('layer'):
        if layer.get('visible') != '0':
            cells = list(map(int, layer.find('data').text.split(',')))
            if len(cells) != len(gids):
                raise ValueError(f'{name}: invalid tile layer size')
            gids = [cell or previous for cell, previous in zip(cells, gids)]
    return gids


def screen_tiles(name, palette):
    palette = list(palette)
    source = read_screen(name)
    colors = sorted({gime(rgb) for _, rgb in source.getcolors()})
    if not palette:
        palette = colors + [0] * (16 - len(colors))
    if len(palette) != 16 or set(colors) - set(palette):
        raise ValueError(f"{name}: cannot represent source with the selected 16 GIME slots")
    indices = bytes(palette.index(gime(rgb)) for rgb in source.getdata())
    tiles = [packed(indices[(y + row) * 320 + x + col] for row in range(8) for col in range(8))
             for y in range(0, 224, 8) for x in range(0, 320, 8)]
    return bytes(palette), tiles, packed(indices)


def encode_map(ids, width):
    result = bytearray()
    for index, copies in groupby(ids):
        count = len(list(copies))
        key = index.to_bytes(width, "big")
        while count:
            chunk = min(count, 255)
            if chunk * width > 2 + width:
                result.extend(bytes((255, chunk)) + key)
            else:
                result.extend(key * chunk)
            count -= chunk
    return bytes(result)


def decode_screen(data, address, size):
    start = address - WINDOW
    end = start + size
    if not 0 <= start < end <= len(data) or size < 20:
        raise ValueError("screen recipe exceeds scoped page")
    palette = bytes(data[start:start + 16])
    atlas = int.from_bytes(data[start + 16:start + 18], "big") - WINDOW
    width = data[start + 18]
    if width not in (1, 2) or not 0 < atlas < start or not palette or palette[0] or end > len(data):
        raise ValueError("invalid screen recipe header")
    cursor = start + 19
    tiles = []
    while len(tiles) < 1120 and cursor < end:
        count = 1
        if data[cursor] == 255:
            if cursor + 2 >= end:
                raise ValueError("truncated recipe run")
            count = data[cursor + 1]
            cursor += 2
        if cursor + width > end:
            raise ValueError("truncated recipe tile index")
        index = int.from_bytes(data[cursor:cursor + width], "big")
        cursor += width
        tile = bytearray()
        for row in range(8):
            entry = atlas + index * 16 + row * 2
            offset = int.from_bytes(data[entry:entry + 2], "big") - WINDOW
            if count == 0 or entry + 2 > start or not 0 <= offset <= atlas - 4:
                raise ValueError("bad recipe row or run")
            tile.extend(data[offset:offset + 4])
        tiles.extend([tile] * count)
    if len(tiles) != 1120 or cursor != end:
        raise ValueError("recipe does not cover exactly one screen")
    return palette, b"".join(tiles[group + col][row:row + 4]
                              for group in range(0, 1120, 40)
                              for row in range(0, 32, 4) for col in range(40)) + bytes(160)


def cold_page(names, gameplay, presentation_palettes=False):
    prepared = {}
    for name in names:
        act_end = name.startswith('intermission-act-') or name == 'act-clear-odd'
        if presentation_palettes and act_end:
            palette_prop = ET.parse(ROOT / 'tiled' / f'coco-{name}.tmx').find("properties/property[@name='gime_palette']")
            palette = bytes(int(value, 16) for value in palette_prop.get('value').split(','))
        elif presentation_palettes and name not in ("gameplay", "gameplay-start"):
            palette_name = name
            palette = (ROOT / "assets/coco/screens" / f"{palette_name}.pal").read_bytes()
        else:
            palette = gameplay if name != "attract-curtain" else ()
        palette, tiles, reference = screen_tiles(name, palette)
        if presentation_palettes and name == 'attract-title':
            for row in range(2,10):
                for col in range(11,29):
                    tiles[row*40+col] = bytes(32)
            reference = b''.join(tiles[row*40+col][start:start+4] for row in range(28)
                                 for start in range(0,32,4) for col in range(40)) + bytes(160)
        if presentation_palettes and act_end:
            if palette[1:3] != bytes((0x1B, 0x36)) or 0x3F not in palette:
                raise ValueError(f'{name}: expected cyan/yellow bonus slots and a white numeric slot')
            for row in range(6, 17, 2):
                for index in range(row * 40 + 8, row * 40 + 32):
                    normalized = []
                    for byte in tiles[index]:
                        for color in (byte >> 4, byte & 15):
                            if color not in (0, 1, 2):
                                raise ValueError(f'{name}: unexpected bonus row palette index {color}')
                            normalized.append(int(bool(color)))
                    tiles[index] = packed(normalized)
            reference = b''.join(b''.join(tiles[row * 40 + col][start:start + 4] for col in range(40))
                                 for row in range(28) for start in range(0, 32, 4)) + bytes(160)
        prepared[name] = palette, tiles, reference
    atlas = {tile: index for index, tile in enumerate(dict.fromkeys(
        tile for _, tiles, _ in prepared.values() for tile in tiles))}
    rows = {row: WINDOW + index * 4 for index, row in enumerate(dict.fromkeys(
        tile[start:start + 4] for tile in atlas for start in range(0, 32, 4)))}
    data = bytearray(b"".join(rows))
    atlas_address = WINDOW + len(data)
    data.extend(b"".join(u16(rows[tile[start:start + 4]]) for tile in atlas for start in range(0, 32, 4)))
    atlas_size = len(data)
    width = 1 if len(atlas) <= 255 else 2
    records = {}
    for name, (palette, tiles, reference) in prepared.items():
        recipe = palette + u16(atlas_address) + bytes((width,)) + encode_map([atlas[tile] for tile in tiles], width)
        address = checked_append(data, recipe, name)
        if decode_screen(data, address, len(recipe)) != (palette, reference):
            raise ValueError(f"{name}: recipe differs from static map pixels")
        records[name] = dict(address=address, recipe_bytes=len(recipe), recipe_lzss_bytes=len(compress(recipe)),
                             unique_tiles=len(set(tiles)), shared_atlas_bytes=atlas_size)
    return data, records


def packed_walkers(prefix):
    return b"".join(packed(pixel for row in sprite_pixels(source) for pixel in (*([0] * odd), *row, *([0] * odd)))
                    for source in sprite_sources() if source[0].startswith(prefix) for odd in (0, 1))


def overlay_code(prefix):
    from collections import Counter

    variants = [(source, odd) for source in sprite_sources() if source[0].startswith(prefix)
                for odd in (0, 1)]
    labels = [f"overlay_{source[0]}_{odd}" for source, odd in variants]
    lines = ["        org $E000", "        fdb " + ",".join(labels)]
    for label, (source, odd) in zip(labels, variants):
        lines.append(label)
        word_counts = Counter()
        row_ops = []
        for row_index, row in enumerate(sprite_pixels(source)):
            pixels = [0] * odd + row + [0] * odd
            pairs = list(zip(pixels[::2], pixels[1::2]))
            if not any(high or low for high, low in pairs):
                continue
            solids = []
            masked = []
            column = 0
            while column < len(pairs):
                high, low = pairs[column]
                value = high * 16 + low
                if high and low:
                    next_high, next_low = pairs[column + 1] if column + 1 < len(pairs) else (0, 0)
                    if next_high and next_low:
                        word = value * 256 + next_high * 16 + next_low
                        word_counts[word] += 1
                        solids.append(("W", column, word))
                        column += 2
                        continue
                    solids.append(("B", column, value))
                elif high or low:
                    masked.append((column, 0x0F if high else 0xF0, value))
                column += 1
            row_ops.append((row_index, solids, masked))
        top_words = [word for word, count in word_counts.most_common(2) if count >= 2]
        reg_u = top_words[0] if len(top_words) >= 1 else None
        reg_y = top_words[1] if len(top_words) >= 2 else None
        if reg_u is not None:
            lines.append(f"        ldu #${reg_u:04X}")
        if reg_y is not None:
            lines.append(f"        ldy #${reg_y:04X}")
        reg_a = None
        reg_b = None
        anchor = 0
        for row_index, solids, masked in row_ops:
            offset = STRIDE * row_index - anchor
            if offset:
                lines.append(f"        leax {offset},x")
                anchor += offset
            for kind, column, value in solids:
                target = ",x" if column == 0 else f"{column},x"
                if kind == "W":
                    high_byte, low_byte = value >> 8, value & 0xFF
                    if reg_a == high_byte and reg_b == low_byte:
                        lines.append(f"        std {target}")
                    elif value == reg_u:
                        lines.append(f"        stu {target}")
                    elif value == reg_y:
                        lines.append(f"        sty {target}")
                    elif reg_a == high_byte:
                        lines.extend((f"        ldb #${low_byte:02X}", f"        std {target}"))
                        reg_b = low_byte
                    elif reg_b == low_byte:
                        lines.extend((f"        lda #${high_byte:02X}", f"        std {target}"))
                        reg_a = high_byte
                    else:
                        lines.extend((f"        ldd #${value:04X}", f"        std {target}"))
                        reg_a, reg_b = high_byte, low_byte
                else:
                    if reg_a == value:
                        lines.append(f"        sta {target}")
                    elif reg_b == value:
                        lines.append(f"        stb {target}")
                    else:
                        lines.extend((f"        lda #${value:02X}", f"        sta {target}"))
                        reg_a = value
            for column, mask, value in masked:
                target = ",x" if column == 0 else f"{column},x"
                lines.append(f"        lda {target}")
                if not ((mask == 0x0F and value == 0xF0) or (mask == 0xF0 and value == 0x0F)):
                    lines.append(f"        anda #${mask:02X}")
                lines.extend((f"        ora #${value:02X}", f"        sta {target}"))
                reg_a = None
        lines.append("        rts")
    return "\n".join(lines) + "\n"


def bee_overlay_code():
    return overlay_code("bee_walk_")


def pengo_overlay_code():
    return overlay_code("pengo_walk_")


def make_assets(fast_walkers=False, presentation_palettes=False):
    act_palettes = palettes()
    core = bytearray(b"".join(act_palettes))
    lines = ["GAMEPLAY_PALETTES equ $E000", f"BEE_BODY equ {BODY_SLOT}"]
    for index, (name, base, attr) in enumerate(BLOCKS):
        lines.append(f"BLOCK_{name.upper()} equ {index}")
        address = checked_append(core, packed(pixel for row in block_pixels(base, attr) for pixel in row), name)
        if index == 0:
            lines.append(f"BLOCK_TILES equ ${address:04x}")
    for name, codes in WALLS.items():
        address = checked_append(core, packed(pixel for row in wall_pixels(name, codes) for pixel in row), name)
        lines.append(f"WALL_{name.upper()} equ ${address:04x}")
    lines.append(f"TEXT_MASKS equ ${WINDOW + len(core):04x}")
    for index, (name, code) in enumerate(GLYPHS.items()):
        lines.append(f"GLYPH_{name} equ {index}")
        checked_append(core, glyph_mask(code), name)
    pages, sprites = sprite_pages()
    if fast_walkers:
        packed_bees = packed_walkers("bee_walk_")
        address = checked_append(pages[0x37], packed_bees, "opaque bee walkers")
        lines.append(f"FAST_BEE_WALKS equ ${address:04x}")
    pages[0x3F] = core
    for index, name in enumerate(sprites):
        lines.append(f"SPRITE_{name.upper()} equ {index}")
    lines.append("sprite_table")
    for record in sprites.values():
        for version in record["versions"]:
            lines.extend((f"        fcb ${version['page']:02x}", f"        fdb ${version['address']:04x}"))
    screens = {}
    groups = PRESENTATION_SCREEN_GROUPS if presentation_palettes else SCREEN_GROUPS
    for page, names in groups.items():
        pages[page], records = cold_page(names, act_palettes[0], presentation_palettes)
        screens.update({name: dict(page=page, **record) for name, record in records.items()})
    # Preserve screen IDs when presentation palettes require regrouping the recipes.
    original_order = [name for group in SCREEN_GROUPS.values() for name in group if name in screens]
    screens = {name: screens[name] for name in (*original_order, *(name for name in screens if name not in original_order))}
    for index, name in enumerate(screens):
        lines.append(f"SCREEN_{name.upper().replace('-', '_')} equ {index}")
    lines.append("screen_table")
    for record in screens.values():
        lines.extend((f"        fcb ${record['page']:02x}", f"        fdb ${record['address']:04x}"))
    if fast_walkers:
        lines.append("hud_pixel_offsets")
        for row in range(28):
            lines.append("        fdb " + ",".join(f"${0x2000 + 132 + row * 1280 + col * 4:04x}" for col in range(7)))
    board = screen_gids('gameplay-start')
    lines.append("fixture_grid")
    for row in range(13):
        cells = []
        for col in range(15):
            index = (1 + row * 2) * 40 + 2 + col * 2
            quartet = tuple(((board[index + offset] & 0x0FFFFfff) - 1) % 512 for offset in (0, 1, 40, 41))
            try:
                cells.append({(511, 511, 511, 511): "EMPTY", (32, 32, 32, 32): "EMPTY", (26, 24, 27, 25): "ICE",
                              (30, 28, 31, 29): "DIAMOND"}[quartet])
            except KeyError as error:
                raise ValueError(f"fixture cell {col},{row}: unsupported tile quartet {quartet}") from error
        lines.append("        fcb " + ",".join(f"BLOCK_{cell}" for cell in cells))
    manifest = dict(act_palettes=[list(palette) for palette in act_palettes],
                    blocks=BLOCKS, walls=WALLS, glyphs=GLYPHS, sprites=sprites, screens=screens)
    if fast_walkers:
        manifest["opaque_bee_walks"] = dict(page=0x37, address=address, size=len(packed_bees))
    return pages, lines, manifest
