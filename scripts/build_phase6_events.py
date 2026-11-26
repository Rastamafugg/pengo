"""Compile the retained per-frame demo tile deltas without assigning trigger meanings."""
import json
from functools import lru_cache
from pathlib import Path
import xml.etree.ElementTree as ET

from PIL import Image
from build_phase2_assets import ROOT, LIMIT, packed
from build_phase6_tracks import properties, rgb_components
from build_coco_screens import gime_code

NAMES = ('attract-demo-horiz', 'attract-demo-vert')


def events(root):
    return sorted((properties(obj) for obj in root.findall('objectgroup/object')
                   if properties(obj).get('event') == 'demo-block-change-frame'),
                  key=lambda item: int(item['frame']))


def cell_address(change):
    col, row, sub_x, sub_y = change[:4]
    return 0x2000 + (1 + row * 2 + sub_y) * 1280 + (2 + col * 2 + sub_x) * 4


@lru_cache(maxsize=None)
def tile_pixels(gid, palette):
    sheet = Image.open(ROOT / 'assets/coco/chars_all_colors.png').convert('RGBA')
    index = gid - 1
    x, y = index % 128 * 8, index // 128 * 8
    cell = sheet.crop((x, y, x + 8, y + 8)).transpose(Image.ROTATE_270)
    def color(pixel):
        code = gime_code(pixel[:3]) if pixel[3] else 0
        if code in palette:
            return palette.index(code)
        source = rgb_components(code)
        return min(range(1, 16), key=lambda slot: sum((a-b)**2 for a,b in
                   zip(source, rgb_components(palette[slot]))))
    return packed(color(pixel) for pixel in cell.getdata())


def compile_events():
    pages = {0x12: bytearray()}
    page = 0x12
    tiles = {}
    patterns = {}
    labels, metadata = [], {}
    for name in NAMES:
        root = ET.parse(ROOT / ('tiled/coco-' + name + '.tmx')).getroot()
        palette = tuple(int(v, 16) for v in properties(root)['gime_palette'].split(','))
        source = events(root)
        first = int(source[0]['frame']) - 1
        label = name.replace('-', '_')
        labels.extend(('p6_events_' + label, '        fcb $%02X' % page,
                       '        fdb $%04X' % (0xA000 + len(pages[page]))))
        records = []
        for event in source:
            changes = json.loads(event['changes'])
            record = bytearray((int(event['frame']) - first + 1).to_bytes(2, 'big'))
            blocks = {}
            for change in changes:
                col, row, sx, sy = change[:4]
                tile = tile_pixels(change[5], palette)
                index = tiles.setdefault(tile, len(tiles))
                if index > 255:
                    raise ValueError('demo tile atlas exceeds byte IDs')
                blocks.setdefault((col << 4) | row, [None] * 4)[sy * 2 + sx] = index
            record.append(len(blocks))
            for cell, block in blocks.items():
                pattern = tuple(block)
                pattern_id = patterns.setdefault(pattern, len(patterns))
                if pattern_id > 255:
                    raise ValueError('demo block patterns exceed byte IDs')
                record.extend((cell, pattern_id))
            records.append(bytes(record))
        records.append(b'\xff\xff')
        for record in records:
            if len(pages[page]) + len(record) + 5 > LIMIT:
                if page == 0x16:
                    raise ValueError('demo event pages exceed $12-$16')
                pages[page].extend(b'\xff\xfe' + bytes((page + 1,)) + b'\xa0\x00')
                page += 1
                pages[page] = bytearray()
            pages[page].extend(record)
        metadata[name] = dict(first=first, last=int(properties(root)['demo_end_frame']),
                              event_frames=len(source), changed_cells=sum(len(json.loads(e['changes'])) for e in source))
    labels.append('p6_event_patterns')
    for pattern in patterns:
        mask = sum(1 << i for i, v in enumerate(pattern) if v is not None)
        labels.append('        fcb ' + ','.join(str(v or 0) for v in (mask, *pattern)))
    labels.append('p6_event_tiles')
    for tile in tiles:
        labels.append('        fcb ' + ','.join(str(v) for v in tile))
    from build_phase2_assets import screen_tiles
    root = ET.parse(ROOT / 'tiled/coco-attract-title.tmx').getroot()
    palette = tuple(int(v, 16) for v in properties(root)['gime_palette'].split(','))
    _, _, frame = screen_tiles('attract-title', palette)
    columns = b''.join(frame[y*160+col*4:y*160+col*4+4] for col in range(11,29) for y in range(16,80))
    if 0x14 in pages:
        raise ValueError('logo page overlaps demo events')
    pages[0x14] = bytearray(columns)
    return pages, '\n'.join(labels) + '\n', metadata
