"""Pack authored three-voice GMC command streams into scoped CoCo RAM."""

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import struct


ROOT = Path(__file__).resolve().parents[1]
PAGES = (0x25, 0x26, 0x27)
PAGE_BYTES = 0x1E00
WINDOW = 0xE000
CUE_LIMIT = 64
DESCRIPTOR_BYTES = 4
MUSIC, EFFECT_A, EFFECT_B = range(3)
LOOP = 0x80
STOP = 0x40
EXCLUDED_IDS = frozenset((15, 16))
STOP_IDS = frozenset((6, 24))
GROUPS = (
    ("music", tuple(range(0, 7))),
    ("music-07", (7,)),
    ("music-08", (8,)),
    ("music-09", (9,)),
    ("effect-a", tuple(range(10, 17))),
    ("effect-b", tuple(range(17, 25))),
)


@dataclass(frozen=True)
class Cue:
    data: bytes
    sha256: str
    family: int
    priority: int
    loop: bool = False
    stop: bool = False


def validate(selector, cue):
    if not 0 <= selector < CUE_LIMIT:
        raise ValueError(f"selector {selector} outside descriptor table")
    if cue.family not in (MUSIC, EFFECT_A, EFFECT_B) or not 0 <= cue.priority <= 15:
        raise ValueError(f"cue {selector}: invalid family or priority")
    if hashlib.sha256(cue.data).hexdigest() != cue.sha256:
        raise ValueError(f"cue {selector}: SHA-256 mismatch")
    if cue.stop and (cue.loop or cue.data != b"\x00"):
        raise ValueError(f"cue {selector}: stop must be a silent end command")
    allowed_mask = (7, 2, 4)[cue.family]
    cursor = 0
    waited = False
    modified = 0
    while cursor < len(cue.data):
        opcode = cue.data[cursor]
        cursor += 1
        if opcode == 0 and cursor == len(cue.data) and (not cue.loop or (waited and not modified)):
            return
        if opcode == 2 and cursor < len(cue.data) and cue.data[cursor]:
            waited = True
            modified = 0
            cursor += 1
            continue
        if 0x10 <= opcode <= 0x12:
            voice = 1 << (opcode - 0x10)
            if (voice & allowed_mask and not (voice & modified)
                    and cursor + 3 <= len(cue.data)
                    and cue.data[cursor + 1] <= 3 and cue.data[cursor + 2] <= 15):
                modified |= voice
                cursor += 3
                continue
        if opcode == 0x1E and cursor < len(cue.data):
            voices = cue.data[cursor]
            if voices and not (voices & (~allowed_mask | modified)):
                modified |= voices
                cursor += 1
                continue
        raise ValueError(f"cue {selector}: invalid command at offset {cursor - 1}")
    raise ValueError(f"cue {selector}: missing end command")


def pack_cues(cues):
    """Return page bytes and selector offsets. Identical streams share storage."""
    if not cues:
        raise ValueError("at least one cue is required")
    for selector, cue in cues.items():
        validate(selector, cue)
    pages = {page: bytearray() for page in PAGES}
    table = pages[PAGES[0]]
    table.extend(bytes(CUE_LIMIT * DESCRIPTOR_BYTES))
    locations = {}
    selectors = {}
    for selector in sorted(cues, key=lambda entry: (-len(cues[entry].data), entry)):
        cue = cues[selector]
        if cue.data not in locations:
            available = [page for page in PAGES if len(pages[page]) + len(cue.data) <= PAGE_BYTES]
            if not available:
                raise ValueError(f"cue {selector}: {len(cue.data)} bytes do not fit in any audio page")
            page = max(available, key=lambda candidate: len(pages[candidate]))
            address = WINDOW + len(pages[page])
            locations[cue.data] = page, address
            pages[page].extend(cue.data)
        page, address = locations[cue.data]
        flags = cue.family << 4 | cue.priority
        if cue.loop:
            flags |= LOOP
        if cue.stop:
            flags |= STOP
        struct.pack_into(">BHB", table, selector * DESCRIPTOR_BYTES, page, address, flags)
        selectors[selector] = dict(page=page, address=address, flags=flags,
                                   size=len(cue.data), sha256=cue.sha256)
    return {page: bytes(data) for page, data in pages.items()}, selectors


def _strip_non_owned(data, owned_voice, label):
    """Strip silent attenuation-15 commands on non-owned voices from an effect stream."""
    cursor = 0
    stripped = bytearray()
    stripped_commands = 0
    while cursor < len(data):
        opcode = data[cursor]
        cursor += 1
        if opcode == 0:
            if cursor != len(data):
                raise ValueError(f"{label}: trailing bytes after end marker")
            stripped.append(0)
            return bytes(stripped), stripped_commands
        if opcode == 2:
            if cursor >= len(data) or not data[cursor]:
                raise ValueError(f"{label}: invalid wait at offset {cursor - 1}")
            stripped.extend((2, data[cursor]))
            cursor += 1
            continue
        if 0x10 <= opcode <= 0x12:
            if cursor + 3 > len(data):
                raise ValueError(f"{label}: truncated tone at offset {cursor - 1}")
            voice = opcode - 0x10
            p_lo, p_hi, att = data[cursor:cursor + 3]
            cursor += 3
            if voice != owned_voice:
                if att != 15:
                    raise ValueError(f"{label}: non-owned voice {voice} has non-silent att {att}")
                stripped_commands += 1
            else:
                stripped.extend((opcode, p_lo, p_hi, att))
            continue
        raise ValueError(f"{label}: unexpected opcode {opcode:#04x} at offset {cursor - 1}")
    raise ValueError(f"{label}: missing end command")


def _assert_silent_stream(data, label):
    """Verify every tone command in a stop cue stream has attenuation 15."""
    cursor = 0
    while cursor < len(data):
        opcode = data[cursor]
        cursor += 1
        if opcode == 0:
            if cursor != len(data):
                raise ValueError(f"{label}: trailing bytes after end marker")
            return
        if opcode == 2:
            if cursor >= len(data) or not data[cursor]:
                raise ValueError(f"{label}: invalid wait at offset {cursor - 1}")
            cursor += 1
            continue
        if 0x10 <= opcode <= 0x12:
            if cursor + 3 > len(data):
                raise ValueError(f"{label}: truncated tone at offset {cursor - 1}")
            if data[cursor + 2] != 15:
                raise ValueError(f"{label}: stop cue has audible att {data[cursor + 2]}")
            cursor += 3
            continue
        raise ValueError(f"{label}: unexpected opcode {opcode:#04x}")
    raise ValueError(f"{label}: missing end command")


def load_pengo_cues():
    """Load, verify against manifest, filter and return active Phase 5 Cue objects."""
    manifest = json.loads((ROOT / "assets/arcade/audio/gmc-runtime-cues.json").read_text())
    entries = manifest["cues"]
    if len(entries) != 25:
        raise ValueError(f"expected 25 cue manifest entries, found {len(entries)}")
    raw_by_id = {}
    for group, ids in GROUPS:
        inc_path = ROOT / "assets/arcade/audio/gmc" / group / "gmc_sound_data.inc"
        streams = re.split(r"^gmc_cue_stream_\d+\s*$", inc_path.read_text(), flags=re.M)[1:]
        if len(streams) != len(ids):
            raise ValueError(f"{inc_path}: expected {len(ids)} streams, found {len(streams)}")
        for gid, body in zip(ids, streams):
            entry = entries[gid]
            data = bytes(int(byte, 16) for byte in re.findall(r"\$([0-9A-Fa-f]{2})", body))
            digest = hashlib.sha256(data).hexdigest()
            if len(data) != entry["command_bytes_length"] or digest != entry["command_sha256"]:
                raise ValueError(f"{entry['label']} (id {gid}): SHA-256 or length mismatch vs manifest")
            raw_by_id[gid] = (entry, data)

    cues = {}
    details = {}
    family_map = {"music": MUSIC, "effect-a": EFFECT_A, "effect-b": EFFECT_B}
    for gid in sorted(raw_by_id):
        entry, data = raw_by_id[gid]
        if gid in EXCLUDED_IDS:
            continue
        family = family_map[entry["group"]]
        if gid in STOP_IDS:
            if entry["sounded"]:
                raise ValueError(f"{entry['label']} (id {gid}): expected silent stop cue")
            _assert_silent_stream(data, entry["label"])
            payload = b"\x00"
            cues[gid] = Cue(payload, hashlib.sha256(payload).hexdigest(), family, 15, stop=True)
            details[gid] = dict(id=gid, label=entry["label"], group=entry["group"],
                                selector=entry["selector"], source_sha256=entry["command_sha256"],
                                source_bytes=len(data), stripped_non_owned_commands=0, stop=True,
                                loop=False, priority=15)
            continue
        stripped_commands = 0
        payload = data
        if family in (EFFECT_A, EFFECT_B):
            payload, stripped_commands = _strip_non_owned(data, family, entry["label"])
        loop = (gid == 8)
        priority = entry["selector"]
        cues[gid] = Cue(payload, hashlib.sha256(payload).hexdigest(), family, priority, loop=loop)
        details[gid] = dict(id=gid, label=entry["label"], group=entry["group"],
                            selector=entry["selector"], source_sha256=entry["command_sha256"],
                            source_bytes=len(data), stripped_non_owned_commands=stripped_commands,
                            stop=False, loop=loop, priority=priority,
                            duration_ticks=entry["duration_ticks"])
    return cues, details


def preencode_sn76489(data):
    """Losslessly pre-encode 4-byte tone commands ($10..$12 p_lo p_hi att) into 3-byte SN76489 bytes."""
    cursor = 0
    encoded = bytearray()
    while cursor < len(data):
        opcode = data[cursor]
        cursor += 1
        if opcode == 0:
            encoded.append(0)
            break
        if opcode == 2:
            encoded.extend((2, data[cursor]))
            cursor += 1
            continue
        if 0x10 <= opcode <= 0x12:
            voice = opcode - 0x10
            p_lo, p_hi, att = data[cursor:cursor + 3]
            cursor += 3
            latch = 0x80 | (voice << 5) | (p_lo & 0x0F)
            hi_data = ((p_hi & 0x03) << 4) | (p_lo >> 4)
            vol = 0x90 | (voice << 5) | (att & 0x0F)
            encoded.extend((latch, hi_data, vol))
            continue
        if opcode == 0x1E:
            encoded.extend((0x1E, data[cursor]))
            cursor += 1
            continue
        raise ValueError(f"unexpected opcode {opcode:#04x}")
    return bytes(encoded)


def decode_sn76489(encoded):
    """Reconstruct the exact 4-byte command stream from pre-encoded SN76489 bytes."""
    cursor = 0
    decoded = bytearray()
    while cursor < len(encoded):
        opcode = encoded[cursor]
        cursor += 1
        if opcode == 0:
            decoded.append(0)
            if cursor != len(encoded):
                raise ValueError("trailing bytes after SN76489 end marker")
            return bytes(decoded)
        if opcode in (2, 0x1E):
            decoded.extend((opcode, encoded[cursor]))
            cursor += 1
            continue
        if opcode & 0x90 == 0x80:
            voice = (opcode >> 5) & 3
            if voice > 2 or cursor + 2 > len(encoded):
                raise ValueError("invalid pre-encoded SN76489 tone")
            hi_data, vol = encoded[cursor:cursor + 2]
            cursor += 2
            p_lo = ((hi_data & 0x0F) << 4) | (opcode & 0x0F)
            p_hi = (hi_data >> 4) & 3
            att = vol & 0x0F
            decoded.extend((0x10 + voice, p_lo, p_hi, att))
            continue
        raise ValueError(f"invalid pre-encoded opcode {opcode:#04x}")
    raise ValueError("missing SN76489 end marker")


def pack_pengo_audio():
    """Verify, filter, pre-encode, and pack the 22 unique used Pengo cues across $25-$27."""
    cues, details = load_pengo_cues()
    for selector, cue in cues.items():
        validate(selector, cue)

    pages = {page: bytearray() for page in PAGES}
    pages[PAGES[0]].extend(bytes(CUE_LIMIT * DESCRIPTOR_BYTES))
    locations = {}
    selectors = {}
    for selector in sorted(cues, key=lambda entry: (-len(cues[entry].data), entry)):
        cue = cues[selector]
        encoded = preencode_sn76489(cue.data)
        if decode_sn76489(encoded) != cue.data:
            raise ValueError(f"cue {selector}: SN76489 pre-encode round-trip mismatch")
        if encoded not in locations:
            available = [page for page in PAGES if len(pages[page]) + len(encoded) <= PAGE_BYTES]
            if not available:
                raise ValueError(f"cue {selector}: {len(encoded)} bytes do not fit in any audio page")
            page = min(available, key=lambda candidate: len(pages[candidate]))
            address = WINDOW + len(pages[page])
            locations[encoded] = page, address
            pages[page].extend(encoded)
        page, address = locations[encoded]
        flags = cue.family << 4 | cue.priority
        if cue.loop:
            flags |= LOOP
        if cue.stop:
            flags |= STOP
        struct.pack_into(">BHB", pages[PAGES[0]], selector * DESCRIPTOR_BYTES, page, address, flags)
        selectors[selector] = dict(page=page, address=address, flags=flags,
                                   size=len(encoded), stripped_size=len(cue.data),
                                   sha256=hashlib.sha256(encoded).hexdigest(),
                                   stripped_sha256=cue.sha256)
    for page, data in pages.items():
        if not 0 < len(data) <= PAGE_BYTES:
            raise ValueError(f"audio page ${page:02X} invalid size {len(data)}")
    for gid, info in details.items():
        info.update(selectors[gid])
    return {page: bytes(data) for page, data in pages.items()}, selectors, details
