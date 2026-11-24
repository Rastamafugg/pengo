#!/usr/bin/env python3
"""Assemble and pack the 64 KiB Game Master Cartridge image."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess

from gmc_lzss import compress, decompress

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
TITLE = ROOT / "assets/coco/screens/attract-title"
BANK_BYTES = 0x4000
READABLE = 0x3E00
RESIDENT_MAX = 0x2000
ASSETS_MAX = 0x1E00
FRAME_BYTES = 36000
SIGNATURE_OFFSET = 0x10
SIGNATURES = {2: bytes.fromhex("b202"), 3: bytes.fromhex("b303")}


def sha256(data):
    return hashlib.sha256(data).hexdigest()


class Cartridge:
    def __init__(self):
        self.image = bytearray(b"\xff" * (4 * BANK_BYTES))
        self.segments = []

    def put(self, name, bank, start, data, **metadata):
        end = start + len(data)
        if not 0 <= bank < 4 or not 0 <= start < end <= READABLE:
            raise ValueError(f"{name}: bank {bank} interval [{start:#06x}, {end:#06x}) is not CPU-readable")
        for segment in self.segments:
            if segment['bank'] == bank and start < segment['end'] and end > segment['start']:
                raise ValueError(f"{name}: overlaps {segment['name']}")
        base = bank * BANK_BYTES
        self.image[base + start:base + end] = data
        self.segments.append(dict(name=name, bank=bank, start=start, end=end,
                                  size=len(data), sha256=sha256(data), **metadata))


def assemble(name, source, mode=1):
    binary = BUILD / f"pengo-{name}.bin"
    subprocess.run([
        "lwasm", "-9", "--format=raw", f"--output={binary}", "--symbols",
        f"--list={BUILD / f'pengo-{name}.lst'}", f"--map={BUILD / f'pengo-{name}.map'}",
        *(argument for phase in range(2, mode + 1) for argument in ("-D", f"PHASE{phase}=1")),
        "-I", str(BUILD), "-I", str(ROOT / "src"), str(ROOT / "src" / source),
    ], check=True, cwd=ROOT)
    return binary.read_bytes()


def phase1():
    BUILD.mkdir(parents=True, exist_ok=True)
    rom_path = BUILD / "pengo.rom"
    manifest_path = BUILD / "pengo-gmc-manifest.json"
    for stale in (rom_path, manifest_path, BUILD / "phase1-verification.json"):
        stale.unlink(missing_ok=True)

    frame = TITLE.with_suffix(".4bpp").read_bytes()
    palette = TITLE.with_suffix(".pal").read_bytes()
    if len(frame) != FRAME_BYTES or any(frame[-160:]):
        raise ValueError("title must be a full 320x225 frame with a black bottom row")
    if len(palette) != 16 or palette[0] != 0 or any(value > 63 for value in palette):
        raise ValueError("title palette must contain 16 GIME entries starting with black")

    cart = Cartridge()
    offsets = {}
    for bank, signature in SIGNATURES.items():
        cart.put(f"bank-{bank}-signature", bank, SIGNATURE_OFFSET, signature)
        offsets[bank] = SIGNATURE_OFFSET + len(signature)

    chunks = list(range(0, FRAME_BYTES, ASSETS_MAX))
    lines = [f"BANK_{bank}_SIGNATURE equ ${value.hex()}" for bank, value in SIGNATURES.items()]
    lines += [f"BANK_SIGNATURE_ADDRESS equ ${0xC000 + SIGNATURE_OFFSET:04x}",
              f"BOOT_STREAM_COUNT equ {len(chunks)}", "boot_stream_table"]
    for chunk, start in enumerate(chunks):
        raw = frame[start:start + ASSETS_MAX]
        packed = compress(bytes(raw))
        if decompress(packed, len(raw)) != raw:
            raise ValueError(f"title chunk {chunk}: invalid LZSS round-trip")
        bank = 2 + (chunk % 2)
        source = offsets[bank]
        end = source + len(packed)
        destination = 0x2000 + start
        cart.put(f"title-chunk-{chunk}", bank, source, packed, expanded_size=len(raw),
                 expanded_sha256=sha256(raw), destination=destination)
        offsets[bank] = end
        lines += [f"        fcb {bank}", f"        fdb ${0xC000 + source:04x},${0xC000 + end:04x}",
                  f"        fdb ${destination:04x},${destination + len(raw):04x}"]
    (BUILD / "pengo-boot-streams.inc").write_text("\n".join(lines) + "\n")

    resident = assemble("resident", "main.s")
    if len(resident) > RESIDENT_MAX or resident[:2] != b"\x00\x00":
        raise ValueError("resident exceeds 8192 bytes or does not have the $C002 entry prefix")
    if len(palette) > ASSETS_MAX:
        raise ValueError("core assets exceed 7680 bytes")
    (BUILD / "pengo-assets.bin").write_bytes(palette)
    cart.put("resident", 1, 0, resident, physical_page=0x3E)
    cart.put("core-assets", 1, RESIDENT_MAX, palette, physical_page=0x3F)
    bootstrap = assemble("bootstrap", "gmc_bootstrap.s")
    if bootstrap[:2] != b"DK" or len(bootstrap) > 0x0800:
        raise ValueError("bank 0 bootstrap requires a DK header and must fit below its overflow pool")
    cart.put("bootstrap", 0, 0, bootstrap)
    if len(cart.image) != 65536:
        raise ValueError("cartridge is not exactly 65536 bytes")

    manifest = dict(
        rom_sha256=sha256(cart.image), rom_size=len(cart.image), bank_size=BANK_BYTES,
        readable_bank_bytes=READABLE, bank_intervals="zero-based, end exclusive",
        title_sha256=sha256(frame), palette_sha256=sha256(palette),
        segments=sorted(cart.segments, key=lambda item: (item['bank'], item['start'])),
    )
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    rom_path.write_bytes(cart.image)
    print(f"Built {len(cart.image)} bytes: bootstrap {len(bootstrap)}, resident {len(resident)}, "
          f"assets {len(palette)}, title {sum(offsets.values()) - 2 * (SIGNATURE_OFFSET + 2)} packed")
    print(manifest['rom_sha256'])


def checked_payload(name, data, limit, prefix=b""):
    if not 0 < len(data) <= limit or not data.startswith(prefix):
        raise ValueError(f"{name}: malformed payload or exceeds {limit} bytes")
    return data


def verify_lzss(name, raw, packed):
    if decompress(packed, len(raw)) != raw:
        raise ValueError(f"{name}: invalid LZSS round-trip")


def phase_assets(mode):
    from build_phase2_assets import bee_overlay_code, make_assets, packed_walkers, pengo_overlay_code

    BUILD.mkdir(parents=True, exist_ok=True)
    rom_path = BUILD / "pengo.rom"
    manifest_path = BUILD / "pengo-gmc-manifest.json"
    for path in (rom_path, manifest_path, BUILD / f"phase{mode}-verification.json"):
        path.unlink(missing_ok=True)
    pages, tables, asset_manifest = make_assets(fast_walkers=mode >= 4)
    expected_pages = {0x35, 0x36, 0x37, 0x39, 0x3A, 0x3B, 0x3F}
    if mode >= 4:
        (BUILD / "pengo-opaque-walks.bin").write_bytes(packed_walkers("pengo_walk_"))
        for page, name, generator in ((0x3C, "bee-overlay", bee_overlay_code),
                                      (0x3D, "pengo-overlay", pengo_overlay_code)):
            source = BUILD / f"pengo-{name}.s"
            source.write_text(generator())
            pages[page] = assemble(name, source, mode)
            expected_pages.add(page)
    audio_meta = None
    if mode >= 5:
        from build_audio_assets import pack_pengo_audio
        audio_pages, _, audio_meta = pack_pengo_audio()
        if set(audio_pages) & set(pages):
            raise ValueError("audio page ownership collides with graphics pages")
        pages.update(audio_pages)
        expected_pages.update(audio_pages)
    if set(pages) != expected_pages:
        raise ValueError("invalid boot asset page ownership")
    if len(pages[0x3F]) % 2:
        raise ValueError("core asset payload must be word-aligned for the bootstrap copy")
    for page, data in pages.items():
        checked_payload(f"physical page ${page:02X}", data, ASSETS_MAX)
        (BUILD / f"pengo-page-{page:02x}.bin").write_bytes(data)
    if mode >= 3:
        tables = tables[:tables.index("fixture_grid")]
    (BUILD / "pengo-phase2-assets.inc").write_text("\n".join(tables) + "\n")
    resident = assemble("resident", "main.s", mode)
    low_module = b""
    if mode >= 4:
        labels = dict(re.findall(r"^Symbol: (\w+) .* = (\w+)$",
                                 (BUILD / "pengo-resident.map").read_text(), re.M))
        resident_end = int(labels["resident_end"], 16) - 0xC000
        low_start = int(labels["low_module_start"], 16)
        low_end = int(labels["low_module_end"], 16)
        resident, low_module = resident[:resident_end], resident[resident_end:]
        if low_start != 0x0800 or not low_start < low_end <= 0x1800 or (
                len(low_module) != low_end - low_start or len(low_module) % 2):
            raise ValueError("low runtime module overlaps state, decode scratch or stack")
        if not (int(labels["ACTORS"], 16) + 28 <= int(labels["BEES"], 16)
                and int(labels["BEES"], 16) + 40 <= int(labels["HUD_NUMERAL_TILES"], 16)
                and int(labels["ODD_DIAMOND_TILE"], 16) + 144 <= int(labels["ACTOR_POSITIONS"], 16)
                and int(labels["ACTOR_POSITIONS"], 16) + 14 <= int(labels["HUD_GLYPH_TILES"], 16)
                and int(labels["HUD_GLYPH_TILES"], 16) + 384 <= low_start):
            raise ValueError("Phase 4 actor, HUD or fixed-code ranges overlap")
        (BUILD / "pengo-resident.bin").write_bytes(resident)
        (BUILD / "pengo-low-module.bin").write_bytes(low_module)
    resident = checked_payload("resident", resident, RESIDENT_MAX, b"\0\0")
    cart = Cartridge()
    for bank, signature in SIGNATURES.items():
        cart.put(f"bank-{bank}-signature", bank, SIGNATURE_OFFSET, signature)
    cart.put("resident", 1, 0, resident, physical_page=0x3E)
    cart.put("core-assets", 1, RESIDENT_MAX, pages[0x3F], physical_page=0x3F)
    (BUILD / "pengo-assets.bin").write_bytes(pages[0x3F])
    offsets = {2: SIGNATURE_OFFSET + 2, 3: SIGNATURE_OFFSET + 2}
    lines = [f"BANK_{bank}_SIGNATURE equ ${value.hex()}" for bank, value in SIGNATURES.items()]
    lines += [f"BANK_SIGNATURE_ADDRESS equ ${0xC000 + SIGNATURE_OFFSET:04x}",
              f"CORE_ASSET_BYTES equ {len(pages[0x3F])}", f"BOOT_STREAM_COUNT equ {len(pages) - 1}"]
    if low_module:
        start = RESIDENT_MAX + len(pages[0x3F])
        cart.put("low-module", 1, start, low_module, destination=low_start)
        lines.extend((f"LOW_MODULE_ROM equ ${0xC000 + start:04x}", f"LOW_MODULE_BYTES equ {len(low_module)}",
                      f"LOW_MODULE_RAM equ ${low_start:04x}"))
    lines.append("boot_stream_table")
    for page, raw in sorted(pages.items()):
        if page == 0x3F:
            continue
        packed = compress(bytes(raw))
        name = f"scoped-page-{page:02x}"
        verify_lzss(name, raw, packed)
        bank = min(offsets, key=offsets.get)
        start = offsets[bank]
        end = start + len(packed)
        cart.put(name, bank, start, packed, physical_page=page, expanded_size=len(raw),
                 expanded_sha256=sha256(raw), destination=0xA000)
        lines.extend((f"        fcb {bank},${page:02x}", f"        fdb ${0xC000 + start:04x},${0xC000 + end:04x}",
                      f"        fdb $A000,${0xA000 + len(raw):04x}"))
        offsets[bank] = end
    (BUILD / "pengo-boot-streams.inc").write_text("\n".join(lines) + "\n")
    bootstrap = checked_payload("bootstrap", assemble("bootstrap", "gmc_bootstrap.s", mode), 0x0800, b"DK")
    cart.put("bootstrap", 0, 0, bootstrap)
    occupied = [sum(segment['size'] for segment in cart.segments if segment['bank'] == bank) for bank in range(4)]
    remaining = 4 * READABLE - sum(occupied)
    manifest = dict(
        rom_sha256=sha256(cart.image), rom_size=len(cart.image), bank_size=BANK_BYTES,
        readable_bank_bytes=READABLE, bank_intervals="zero-based, end exclusive",
        bank_occupied_bytes=occupied, bank_free_bytes=[READABLE - size for size in occupied],
        rom_readable_free_bytes=remaining,
        segments=sorted(cart.segments, key=lambda item: (item['bank'], item['start'])),
        assets=asset_manifest, game_phase=mode,
    )
    if mode < 5:
        manifest["phase5_audio_reserve_bytes"] = 3594
        manifest["rom_free_after_audio_reserve"] = remaining - 3594
        if remaining < 3594:
            raise ValueError("Phase 5 audio reservation does not fit in readable cartridge space")
    else:
        audio_segments = [seg for seg in cart.segments if seg.get("physical_page") in (0x25, 0x26, 0x27)]
        manifest["audio_cues"] = {str(key): value for key, value in audio_meta.items()}
        manifest["audio_compressed_bytes"] = sum(seg["size"] for seg in audio_segments)
        manifest["audio_expanded_bytes"] = sum(seg["expanded_size"] for seg in audio_segments)
        manifest["engine_bytes"] = int(labels["audio_engine_end"], 16) - int(labels["audio_engine_start"], 16)
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    rom_path.write_bytes(cart.image)
    print(f"Built {len(cart.image)} bytes: resident {len(resident)}, low module {len(low_module)}, "
          f"bootstrap {len(bootstrap)}, {remaining} readable ROM bytes free")


def main():
    global BUILD
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--phase1", action="store_true")
    mode.add_argument("--phase2", action="store_true")
    mode.add_argument("--phase3", action="store_true")
    mode.add_argument("--phase4", action="store_true")
    args = parser.parse_args()
    if args.phase1:
        BUILD = BUILD / "phase1"
        phase1()
    elif args.phase2:
        BUILD = BUILD / "phase2"
        phase_assets(2)
    elif args.phase3:
        BUILD = BUILD / "phase3"
        phase_assets(3)
    elif args.phase4:
        BUILD = BUILD / "phase4"
        phase_assets(4)
    else:
        phase_assets(5)


if __name__ == "__main__":
    main()
