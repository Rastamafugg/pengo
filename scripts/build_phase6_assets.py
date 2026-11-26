"""Compile Phase 6 presentation sprite page ($33) and CoCo keybind name tables."""
from __future__ import annotations

import json
from pathlib import Path
import xml.etree.ElementTree as ET

from PIL import Image

from build_coco_screens import gime_code
from build_phase2_assets import (GLYPHS, LIMIT, WINDOW, checked_append, decode_sparse,
                                 glyph_mask, packed, screen_tiles, sparse, u16)

ROOT = Path(__file__).resolve().parents[1]

# CoCo 3 keyboard matrix: switch = col * 8 + row (row 7 is unused / $FF).
# Values 0..35 match GLYPH_0..GLYPH_Z; 36..55 index key_names in p6_page32.s.
# Single-glyph names use TEXT_MASKS index directly when < 43 (0..35, 37..42).
# Wait: we map:
#   0..35  -> GLYPH_0..GLYPH_Z
#   37..42 -> GLYPH_PERIOD..GLYPH_DASH (single char punctuation)
#   $80+id -> multi-character named key (AT, UP, DOWN, LEFT, RIGHT, SPACE, etc.)
KEY_NAME_CODES = [
    # Col 0 ($FE): @, H, P, X, 0, 8, ENTER, -
    0x80 + 0, 17, 25, 33, 0, 8, 0x80 + 5, 0xFF,
    # Col 1 ($FD): A, I, Q, Y, 1, 9, CLEAR, -
    10, 18, 26, 34, 1, 9, 0x80 + 6, 0xFF,
    # Col 2 ($FB): B, J, R, Z, 2, :, BREAK, -
    11, 19, 27, 35, 2, 0x80 + 7, 0x80 + 8, 0xFF,
    # Col 3 ($F7): C, K, S, UP, 3, ;, ALT, -
    12, 20, 28, 0x80 + 1, 3, 0x80 + 9, 0x80 + 10, 0xFF,
    # Col 4 ($EF): D, L, T, DOWN, 4, ,, CTRL, -
    13, 21, 29, 0x80 + 2, 4, 38, 0x80 + 11, 0xFF,
    # Col 5 ($DF): E, M, U, LEFT, 5, -, F1, -
    14, 22, 30, 0x80 + 3, 5, 42, 0x80 + 12, 0xFF,
    # Col 6 ($BF): F, N, V, RIGHT, 6, ., F2, -
    15, 23, 31, 0x80 + 4, 6, 37, 0x80 + 13, 0xFF,
    # Col 7 ($7F): G, O, W, SPACE, 7, /, SHIFT, -
    16, 24, 32, 0x80 + 14, 7, 0x80 + 15, 0x80 + 16, 0xFF,
]

KEY_NAMES = (
    "AT",       # 0
    "UP",       # 1
    "DOWN",     # 2
    "LEFT",     # 3
    "RIGHT",    # 4
    "ENTER",    # 5
    "CLEAR",    # 6
    "COLON",    # 7
    "BREAK",    # 8
    "SEMI",     # 9
    "ALT",      # 10
    "CTRL",     # 11
    "F1",       # 12
    "F2",       # 13
    "SPACE",    # 14
    "SLASH",    # 15
    "SHIFT",    # 16
)

GLYPH_LOOKUP = {
    **{str(i): i for i in range(10)},
    **{chr(ord("A") + i): 10 + i for i in range(26)},
    " ": 36, ".": 37, ",": 38, "\"": 39, "!": 40, "'": 41, "-": 42,
}


def encode_glyph_string(text):
    return [GLYPH_LOOKUP[ch] for ch in text]


def menu_font():
    """Emit precolored glyphs for the two menu colors in page $32."""
    lines = []
    for color in (3, 5):
        lines.append(f"p6_menu_font_{color}")
        for code in GLYPHS.values():
            pixels = packed(color if row & (1 << bit) else 0
                            for row in glyph_mask(code) for bit in range(7, -1, -1))
            lines.append("        fcb " + ",".join(f"${pixel:02X}" for pixel in pixels))
    return "\n".join(lines) + "\n"


def thanks_reveal_table():
    """Use the existing text tiles and leave the status and background in the cold recipe."""
    name = "attract-thanks"
    palette = (ROOT / "assets/coco/screens" / f"{name}.pal").read_bytes()
    _, tiles, _ = screen_tiles(name, palette)
    layer = ET.parse(ROOT / f'tiled/coco-{name}.tmx').find("layer[@name='Thanks Message']/data")
    gids = list(map(int, layer.text.split(',')))
    glyphs = {code: name for name, code in GLYPHS.items()}
    pixels = {code: packed(bool(mask & (1 << bit))
                           for mask in glyph_mask(code) for bit in range(7, -1, -1))
              for code in glyphs}
    rows = []
    for row in range(28):
        letters = {}
        for col in range(40):
            index = row * 40 + col
            code = (gids[index] - 1) % 512
            if code in glyphs and any(tiles[index]):
                if tiles[index] != pixels[code]:
                    raise ValueError(f"{name}: glyph pixels differ at row {row}, column {col}")
                letters[col] = glyphs[code]
        if letters:
            first, last = min(letters), max(letters)
            if any(any(tiles[row * 40 + col]) for col in range(first, last + 1) if col not in letters):
                raise ValueError(f"{name}: non-text tile in reveal span at row {row}")
            rows.append((row, first, [letters.get(col, "SPACE") for col in range(first, last + 1)]))
    if len(rows) != 2 or sum(len(letters) for _, _, letters in rows) > 60:
        raise ValueError(f"{name}: expected two reveal spans within the 240-frame screen hold")
    lines = []
    for index, (row, first, letters) in enumerate(rows, 1):
        lines.extend((f"P6_THANKS_LINE_{index} equ FB_BASE+{row}*1280+{first}*4",
                      f"P6_THANKS_LENGTH_{index} equ {len(letters)}",
                      f"p6_thanks_glyphs_{index}",
                      "        fcb " + ",".join(f"GLYPH_{letter}" for letter in letters)))
    return lines


def compile_presentation_sprites():
    """Compile page $33 sparse presentation sprites mapped to each screen's palette."""
    manifest = {
        m["name"]: m
        for m in json.loads((ROOT / "assets/coco/screens/manifest.json").read_text())
    }
    sprites_img = Image.open(ROOT / "assets/coco/sprites_all_colors.png")

    def sprite_rows(code, attr, flip_h, pal):
        idx = attr * 128 + code
        tile = sprites_img.crop((
            (idx % 64) * 16, (idx // 64) * 16,
            (idx % 64 + 1) * 16, (idx // 64 + 1) * 16,
        ))
        if flip_h:
            tile = tile.transpose(Image.FLIP_LEFT_RIGHT)
        rows = []
        for y in range(16):
            row = []
            for x in range(16):
                r, g, b, a = tile.getpixel((x, y))
                if a == 0:
                    row.append(0)
                else:
                    gc = gime_code((r, g, b))
                    row.append(pal.index(gc) if gc in pal else 1)
            rows.append(row)
        return rows

    specs = []
    equates = []

    def add_spec(label, code, attr, flip_h, pal_name, odd):
        idx = len(specs)
        specs.append((label, code, attr, flip_h, pal_name, odd))
        equates.append(f"{label} equ {idx}")
        return idx

    table_bytes = len(specs) * 2
    page = bytearray(table_bytes)
    stream_addrs = {}
    for idx, (label, code, attr, flip_h, pal_name, odd) in enumerate(specs):
        pal_info = manifest[pal_name]
        pal = pal_info["palette_codes"][:pal_info["colour_count"]]
        rows = sprite_rows(code, attr, flip_h, pal)
        stream = sparse(rows, odd)
        # Round-trip decode verification
        seed = bytes((0xDE,) * (160 * 16))
        expected = bytearray(seed)
        for y, row in enumerate(rows):
            for x, color in enumerate(row, odd):
                if color:
                    pos = y * 160 + x // 2
                    shift = 4 * (1 - x % 2)
                    expected[pos] = (expected[pos] & ~(15 << shift)) | (color << shift)
        if decode_sparse(stream, bytearray(seed), odd) != expected:
            raise ValueError(f"{label}: sparse decode mismatch")
        if stream not in stream_addrs:
            addr = checked_append(page, stream, label)
            stream_addrs[stream] = addr
        addr = stream_addrs[stream]
        page[idx * 2:idx * 2 + 2] = u16(addr)

    if len(page) > LIMIT:
        raise ValueError(f"Phase 6 sprite page exceeds {LIMIT} bytes ({len(page)})")

    inc_lines = ["; Auto-generated Phase 6 presentation sprite and key tables", *equates]
    inc_lines.extend(thanks_reveal_table())

    keys_lines = ["; Auto-generated CoCo 3 keybind name tables", "p6_key_name_codes"]
    for row_start in range(0, 64, 8):
        keys_lines.append("        fcb " + ",".join(f"${v:02X}" for v in KEY_NAME_CODES[row_start:row_start + 8]))
    keys_lines.append("p6_key_names")
    for i in range(len(KEY_NAMES)):
        keys_lines.append(f"        fdb p6_kname_{i}")
    for i, name in enumerate(KEY_NAMES):
        glyphs = encode_glyph_string(name)
        keys_lines.append(f"p6_kname_{i}")
        keys_lines.append("        fcb " + ",".join(str(v) for v in [len(glyphs), *glyphs]))

    return bytes(page) or b"\0", "\n".join(inc_lines) + "\n", "\n".join(keys_lines) + "\n", {
        "sprite_count": len(specs),
        "unique_streams": len(stream_addrs),
        "page_33_bytes": len(page),
    }


if __name__ == "__main__":
    BUILD = ROOT / "build"
    BUILD.mkdir(parents=True, exist_ok=True)
    page33, inc_txt, keys_txt, meta = compile_presentation_sprites()
    (BUILD / "pengo-page-33.bin").write_bytes(page33)
    (BUILD / "pengo-phase6-sprites.inc").write_text(inc_txt)
    (BUILD / "pengo-phase6-keys.inc").write_text(keys_txt)
    (BUILD / "pengo-phase6-menu-font.inc").write_text(menu_font())
    print(f"Phase 6 sprites: {meta}")
