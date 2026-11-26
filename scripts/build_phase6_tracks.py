'''Compile lossless CoCo TMX actor tracks for the native Phase 6 player.'''
from collections import defaultdict
from functools import lru_cache
from itertools import groupby
import xml.etree.ElementTree as ET

from PIL import Image

from build_phase2_assets import LIMIT, ROOT, decode_sparse, packed, screen_tiles, sparse
from build_coco_screens import gime_code


SCENES = ('attract-curtain', 'act-clear-odd',
          *(f'intermission-act-{act}' for act in range(2, 17, 2)),
          'attract-demo-horiz', 'attract-demo-vert', 'attract-menu', 'attract-title')
VECTORS = ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (-1, 1), (1, -1),
           (-1, -1), (2, 0), (-2, 0), (0, 2), (0, -2), (1, 2), (-1, 2), (2, 1))
HIDDEN = (0, 0, 0, 0, 0)
HIDDEN_ID = (0, 0, 0)
DATA_PAGES = (*range(0x0C, 0x10), *range(0x1C, 0x1F))
NATIVE_SCENES = SCENES
PLAYER_PAGE = 0x0B


def properties(node):
    return {item.get('name'): item.get('value', item.text) for item in node.findall('properties/property')}


def read_scene(name):
    path = ROOT / 'tiled' / f'coco-{name}.tmx'
    root = ET.parse(path).getroot()
    palette = bytes(int(value, 16) for value in properties(root)['gime_palette'].split(','))
    if len(palette) != 16 or palette[0] or max(palette) > 63:
        raise ValueError(f'{name}: invalid GIME palette')
    tracks = [[] for _ in range(6)]
    seen = {}
    for obj in root.findall('objectgroup/object'):
        attr = properties(obj)
        if 'keyframes' not in attr:
            continue
        slot = int(attr['source_slot']) - 1
        if tracks[slot]:
            if attr['keyframes'] == seen[slot]:
                continue
            raise ValueError(f'{name}: conflicting duplicate track')
        seen[slot] = attr['keyframes']
        if not 0 <= slot < len(tracks) or attr['keyframes_format'] != 'frame:dx:dy:gid:flipx:flipy':
            raise ValueError(f'{name}: invalid track slot or format')
        origin_x, origin_y = int(obj.get('x')), int(obj.get('y'))
        for record in attr['keyframes'].split(';'):
            frame, dx, dy, gid, flip_x, flip_y = map(int, record.split(':'))
            if tracks[slot] and frame <= tracks[slot][-1][0]:
                raise ValueError(f'{name}: unordered keyframes in slot {slot + 1}')
            if not gid and (dx, dy, flip_x, flip_y) != (0, 0, 0, 0):
                raise ValueError(f'{name}: noncanonical hidden record')
            x, y = origin_x + dx, origin_y + dy
            if gid and not (0 <= x <= 304 and 0 <= y <= 224 and flip_x in (0, 1) and flip_y in (0, 1)):
                raise ValueError(f'{name}: unsupported position or flip in {record}')
            tracks[slot].append((frame, (x, y, gid, flip_x, flip_y) if gid else HIDDEN))
    if name == "attract-menu" and tracks[4][-1][0] < 4900:
        tracks[4].append((4900, tracks[4][-1][1]))
    first = min(track[0][0] for track in tracks if track)
    last = max(int(properties(obj).get("end_frame", 0)) for obj in root.findall("objectgroup/object"))
    last = max(last, max(track[-1][0] for track in tracks if track))
    if name == "attract-curtain":
        first, last = 1606, 2405
    elif name == "attract-title":
        first, last = 649, 1605
    elif name.startswith('attract-demo-'):
        from build_phase6_events import events
        first = int(events(root)[0]['frame']) - 1
        last = int(properties(root)['demo_end_frame'])
    return root, palette, tracks, first, last


def expand_track(track, first, last):
    records = dict(track)
    state = HIDDEN
    for frame in range(first, last + 1):
        if track and frame > track[-1][0]:
            state = HIDDEN
        state = records.get(frame, state)
        yield state


def encode_track(states):
    stream = bytearray()
    previous = HIDDEN_ID
    cursor = 0
    while cursor < len(states):
        x, y, pose = states[cursor]
        old_x, old_y, old_pose = previous
        dx, dy = x - old_x, y - old_y
        if pose == old_pose and (dx, dy) in VECTORS:
            vector = VECTORS.index((dx, dy))
            run = 1
            while (cursor + run < len(states) and run < (256 if not vector else 8)
                   and states[cursor + run] == (x + dx * run, y + dy * run, pose)):
                run += 1
            if run > 8:
                stream.extend((0xF1, run - 1))
            else:
                stream.append(vector * 8 + run - 1)
            previous = states[cursor + run - 1]
            cursor += run
            continue
        if not pose:
            stream.append(0xF2)
        elif old_pose and (dx, dy) in VECTORS:
            stream.extend((0x80 + VECTORS.index((dx, dy)), pose))
        else:
            stream.extend((0xF0, x >> 8, x & 255, y, pose))
        previous = states[cursor]
        cursor += 1
    return bytes(stream + b'\xff')


def decode_track(stream):
    cursor = x = y = pose = 0
    while cursor < len(stream):
        command = stream[cursor]
        cursor += 1
        if command < 0x80:
            dx, dy = VECTORS[command >> 3]
            for _ in range((command & 7) + 1):
                x, y = x + dx, y + dy
                yield x, y, pose
        elif command < 0x90:
            dx, dy = VECTORS[command & 15]
            x, y, pose = x + dx, y + dy, stream[cursor]
            cursor += 1
            yield x, y, pose
        elif command == 0xF0:
            x = int.from_bytes(stream[cursor:cursor + 2], 'big')
            y, pose = stream[cursor + 2:cursor + 4]
            cursor += 4
            yield x, y, pose
        elif command == 0xF1:
            for _ in range(stream[cursor] + 1):
                yield x, y, pose
            cursor += 1
        elif command == 0xF2:
            x = y = pose = 0
            yield HIDDEN_ID
        elif command == 0xFF and cursor == len(stream):
            return
        else:
            break
    raise ValueError('invalid Phase 6 track stream')


def rgb_components(code):
    return tuple(((code >> (bit + 3)) & 1) * 2 + ((code >> bit) & 1) for bit in (2, 1, 0))


@lru_cache(maxsize=None)
def scene_sprite_source(firstgid, source):
    path = ROOT / 'tiled' / source
    tileset = ET.parse(path).getroot()
    if (tileset.get('tilewidth'), tileset.get('tileheight')) != ('16', '16'):
        raise ValueError(f'{source}: expected a 16x16 sprite tileset')
    return (firstgid, int(tileset.get('columns')), int(tileset.get('tilecount')),
            Image.open(path.parent / tileset.find('image').get('source')).convert('RGBA'))


def sprite_pixels(root, palette, key):
    gid, flip_x, flip_y = key
    tileset = max((item for item in root.findall('tileset') if int(item.get('firstgid')) <= gid),
                  key=lambda item: int(item.get('firstgid')))
    first, columns, count, sheet = scene_sprite_source(int(tileset.get('firstgid')), tileset.get('source'))
    index = gid - first
    if index >= count:
        raise ValueError(f'invalid sprite GID {gid}')
    x, y = index % columns * 16, index // columns * 16
    image = sheet.crop((x, y, x + 16, y + 16))
    if flip_x:
        image = image.transpose(Image.FLIP_LEFT_RIGHT)
    if flip_y:
        image = image.transpose(Image.FLIP_TOP_BOTTOM)

    @lru_cache(maxsize=None)
    def quantize(code):
        if code in palette[1:] and code:
            return palette.index(code)
        source = rgb_components(code)
        return min((index for index, value in enumerate(palette) if value),
                   key=lambda index: sum((aa - bb) ** 2 for aa, bb in zip(source, rgb_components(palette[index]))))

    pixels = [quantize(gime_code(pixel[:3])) if pixel[3] else 0 for pixel in image.getdata()]
    return [pixels[start:start + 16] for start in range(0, 256, 16)]


class Pages:
    def __init__(self, physical_pages=DATA_PAGES):
        self.physical_pages = physical_pages
        self.pages = {}
        self.records = {}

    def add(self, data):
        if data not in self.records:
            if len(data) > LIMIT:
                raise ValueError(f'oversized Phase 6 asset ({len(data)} bytes)')
            page = next((page for page in self.physical_pages
                         if len(self.pages.get(page, b'')) + len(data) <= LIMIT), None)
            if page is None:
                raise ValueError('Phase 6 asset pool is full')
            payload = self.pages.setdefault(page, bytearray())
            self.records[data] = (page, len(payload))
            payload.extend(data)
        return self.records[data]


def remap_sparse(stream, translate):
    output = bytearray()
    cursor = 0
    while cursor < len(stream):
        command, delta = stream[cursor:cursor + 2]
        output.extend((command, delta))
        cursor += 2
        count = 1 if command in (0x81, 0x82) else command if command < 0x80 else 0
        output.extend(translate(value) for value in stream[cursor:cursor + count])
        cursor += count
    return bytes(output)


def pack_template(stream):
    """Store two neutral palette indices per byte within each sparse packet."""
    output = bytearray()
    cursor = 0
    while cursor < len(stream):
        command, delta = stream[cursor:cursor + 2]
        output.extend((command, delta))
        cursor += 2
        count = 1 if command in (0x81, 0x82) else command if command < 0x80 else 0
        colors = stream[cursor:cursor + count]
        output.extend((colors[index] << 4) | (colors[index + 1] if index + 1 < count else 0)
                      for index in range(0, count, 2))
        cursor += count
    return bytes(output)


def decoration_restore(image, label):
    width, height = image[:2]
    address = int.from_bytes(image[2:4], 'big')
    writes = defaultdict(list)
    for row in range(height):
        scan = image[4 + row * width:4 + (row + 1) * width]
        for col in range(0, width, 2):
            pixel_bytes = scan[col:col + 2]
            if any(pixel_bytes):
                writes[pixel_bytes].append(row * 160 + col)
    code = [label, f'        ldx #${address:04X}']
    for pixel_bytes, offsets in writes.items():
        reg = 'd' if len(pixel_bytes) == 2 else 'a'
        code.append(f'        ld{reg} #${pixel_bytes.hex()}')
        code.extend(f'        st{reg} {offset},x' for offset in offsets)
    code.append('        rts')
    return code


def compile_tracks(scenes=SCENES, native=False):
    pages = Pages(DATA_PAGES if native else range(0x0C, 0x20))
    geometry = Pages(range(0x17, 0x1C))
    sprites = Pages((*range(1, PLAYER_PAGE), *range(0x10, 0x17))) if native else pages
    translations = {}
    materialize = {}
    decorations = {}
    metadata = {}
    track_records = []
    descriptors = ['p6_track_scenes']
    tables = ['p6_track_vectors', '        fcb ' + ','.join(str(step) for pair in VECTORS for step in pair)]
    labels = []
    title_opaque = []
    for number, name in enumerate(SCENES):
        label = name.replace('-', '_')
        labels.append(f'P6_TRACK_{label.upper()} equ {number}')
        if name not in scenes:
            descriptors.append('        fdb 0')
            continue
        root, palette, tracks, first, last = read_scene(name)
        descriptors.append(f'        fdb p6_track_{label}')
        expanded = [list(expand_track(track, first, last)) for track in tracks]
        
        decoration = '0'
        if native and name.startswith('intermission-act-'):
            _, _, frame = screen_tiles(name, palette)
            positions = {(x // 2, y) for track in expanded for x, y, gid, _, _ in track if gid}
            if any(x + 9 > 160 or y < 136 or y + 16 > 224 for x, y in positions):
                raise ValueError(f'{name}: actor erase can overlap dynamic text or the border')
            opaque = {(xx, yy) for x, y in positions for yy in range(y, y + 16) for xx in range(x, x + 9)
                      if frame[yy * 160 + xx]}
            if opaque:
                left, right = min(x for x, _ in opaque), max(x for x, _ in opaque)
                top, bottom = min(y for _, y in opaque), max(y for _, y in opaque)
                image = bytes((right - left + 1, bottom - top + 1))
                image += (0x2000 + top * 160 + left).to_bytes(2, 'big')
                image += b''.join(frame[row * 160 + left:row * 160 + right + 1] for row in range(top, bottom + 1))
                decoration = decorations.setdefault(image, f'p6_track_decor_{len(decorations)}')
        tables.extend((f'p6_track_{label}', f'        fdb {last - first + 1},p6_poses_{label},{decoration}'))
        poses = list(dict.fromkeys(state[2:] for track in expanded for state in track if state[2]))
        fixed_title_poses = {state[2:] for track in expanded for state in track
                             if state[:2] in ((104, 88), (104, 112)) and state[2]}
        pose_ids = {pose: index for index, pose in enumerate(poses, 1)}
        if len(poses) > 255:
            raise ValueError(f'{name}: sprite IDs exceed one byte')
        scene_records = []
        for track in expanded:
            states = [(x, y, pose_ids[gid, flip_x, flip_y] if gid else 0) for x, y, gid, flip_x, flip_y in track]
            motion = [(x, y, 1) for x, y, _ in states]
            stream = encode_track(motion)
            pose_stream = bytearray()
            for pose, run in groupby(state[2] for state in states):
                count = len(list(run))
                while count:
                    chunk = min(count, 256)
                    pose_stream.extend((pose, chunk - 1))
                    count -= chunk
            pose_stream = bytes(pose_stream)
            decoded_poses = [pose_stream[i] for i in range(0, len(pose_stream), 2)
                             for _ in range(pose_stream[i + 1] + 1)]
            decoded = [(x, y, *poses[pose - 1]) if pose else HIDDEN
                       for (x, y, _), pose in zip(decode_track(stream), decoded_poses)]
            if decoded != track:
                raise ValueError(f'{name}: bytecode differs from the frame-exact TMX track')
            record = {}
            track_records.append((stream, len(tables), record))
            tables.extend(('', '', '', ''))
            pose_record = {}
            track_records.append((pose_stream, len(tables) - 2, pose_record))
            record['poses'] = pose_record
            scene_records.append(record)
        tables.append(f'p6_poses_{label}')
        sprite_records = []
        for pose in poses:
            rows = sprite_pixels(root, palette, pose)
            if native:
                gid, flip_x, flip_y = pose
                colors = list(dict.fromkeys([0] + [color for row in sprite_pixels(root, palette, (gid, 0, 0)) for color in row]))
                if len(colors) > 4:
                    raise ValueError(f'{name}: sprite GID {gid} uses more than three opaque colors')
                neutral = [[colors.index(color) for color in row] for row in rows]
                colors += [0] * (4 - len(colors))
                translation = bytes(high * 16 + low for high in colors for low in colors)
                translation_label = translations.setdefault(translation, f'p6_track_lut_{len(translations)}')
            versions = []
            for odd in (0, 1):
                stream = sparse(rows, odd)
                pixels = decode_sparse(stream, bytearray(160 * 16), odd)
                expected = [color for row in rows for color in row]
                actual = [(pixels[y * 160 + (x + odd) // 2] >> (0 if (x + odd) & 1 else 4)) & 15
                          for y in range(16) for x in range(16)]
                if actual != expected:
                    raise ValueError(f'{name}: sprite stream differs from quantized pixels')
                page, offset = sprites.add(stream)
                if native and (page, offset) not in materialize:
                    template = remap_sparse(sparse(neutral, odd), lambda value: (value >> 4) * 4 + (value & 15))
                    if remap_sparse(template, translation.__getitem__) != stream:
                        raise ValueError(f'{name}: palette expansion differs from the native sparse sprite')
                    bitmap = bytes(sum(neutral[row][col + bit] << (6 - 2 * bit) for bit in range(4))
                                   for row in range(16) for col in range(0, 16, 4))
                    materialize[page, offset] = bitmap, translation_label, odd
                tables.extend((f'        fcb ${page:02X}', f'        fdb ${0xE000 + offset:04X}'))
                versions.append(dict(page=page, offset=offset, bytes=len(stream)))
            sprite_records.append(dict(gid=pose[0], flip_x=pose[1], flip_y=pose[2], versions=versions))
            if native and name == 'attract-title' and pose in fixed_title_poses:
                title_opaque.append((versions[0], packed(color for row in rows for color in row)))
        metadata[name] = dict(first=first, last=last, frames=last - first + 1, tracks=scene_records,
                              sprites=sprite_records, palette=list(palette))
    # Keep similar bytecode together within the cartridge compressor's window.
    for stream, line, record in sorted(track_records, key=lambda item: item[0]):
        page, offset = pages.add(stream)
        tables[line:line + 2] = (f'        fcb ${page:02X}', f'        fdb ${0xA000 + offset:04X}')
        record.update(page=page, offset=offset, bytes=len(stream))
    labels.extend((f'P6_TRACK_PLAYER_PAGE equ ${PLAYER_PAGE:02X}', 'P6_TRACK_TICK equ $E000'))
    if native:
        labels.append('P6_TRACK_PREPARE equ $E000')
        for template in sorted({template for template, _, _ in materialize.values()}):
            geometry.add(template)
        if set(pages.pages) & set(geometry.pages):
            raise ValueError('Phase 6 geometry and track page ownership collides')
        pages.pages.update(geometry.pages)
        prepare_start = len(tables)
        tables.append('p6_track_sprite_recipes')
        # The boot expander writes each destination page in offset order.
        for dest, recipes in groupby(sorted(materialize), key=lambda location: location[0]):
            records = list(recipes)
            tables.append(f'        fcb ${dest:02X},{len(records)}')
            for location in records:
                template, translation_label, odd = materialize[location]
                source, source_offset = geometry.records[template]
                tables.extend((f'        fcb ${source:02X}',
                               f'        fdb ${0x8000 + source_offset:04X},{translation_label}', f'        fcb {odd}'))
        tables.append('p6_track_sprite_recipes_end')
        for translation, label in translations.items():
            tables.extend((label, '        fcb ' + ','.join(str(value) for value in translation)))
        (ROOT / "build/pengo-phase6-prepare-data.inc").write_text("\n".join(tables[prepare_start:]) + "\n")
        del tables[prepare_start:]
        for image, label in decorations.items():
            tables.extend(decoration_restore(image, label))
        tables.append('p6_title_opaque')
        for index, (version, _) in enumerate(title_opaque):
            tables.extend((f"        fcb ${version['page']:02X}",
                           f"        fdb ${0xE000 + version['offset']:04X},p6_title_bitmap_{index}"))
        tables.append('        fcb 0')
        for index, (_, bitmap) in enumerate(title_opaque):
            tables.extend((f'p6_title_bitmap_{index}',
                           '        fcb ' + ','.join(str(value) for value in bitmap)))
    return pages.pages, '\n'.join(labels) + '\n', '\n'.join(descriptors + tables) + '\n', metadata, sprites.pages


if __name__ == '__main__':
    from gmc_lzss import compress

    pages, _, _, metadata, _ = compile_tracks()
    for name, scene in metadata.items():
        print(name, scene['frames'], sum(record['bytes'] for record in scene['tracks']), len(scene['sprites']))
    print('Page (expanded, compressed):', {hex(page): (len(data), len(compress(bytes(data)))) for page, data in pages.items()})
