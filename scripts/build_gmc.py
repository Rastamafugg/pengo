#!/usr/bin/env python3
"""Assemble and pack the 64 KiB Game Master Cartridge image."""
import argparse
import hashlib
import json
from pathlib import Path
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
    from build_phase2_assets import make_assets

    BUILD.mkdir(parents=True, exist_ok=True)
    rom_path = BUILD / "pengo.rom"
    manifest_path = BUILD / "pengo-gmc-manifest.json"
    for path in (rom_path, manifest_path, BUILD / f"phase{mode}-verification.json"):
        path.unlink(missing_ok=True)
    pages, tables, asset_manifest = make_assets()
    if set(pages) != {0x35, 0x36, 0x37, 0x39, 0x3A, 0x3B, 0x3F}:
        raise ValueError("invalid boot asset page ownership")
    if len(pages[0x3F]) % 2:
        raise ValueError("core asset payload must be word-aligned for the bootstrap copy")
    for page, data in pages.items():
        checked_payload(f"physical page ${page:02X}", data, ASSETS_MAX)
        (BUILD / f"pengo-page-{page:02x}.bin").write_bytes(data)
    if mode == 3:
        tables = tables[:tables.index("fixture_grid")]
    (BUILD / "pengo-phase2-assets.inc").write_text("\n".join(tables) + "\n")
    resident = checked_payload("resident", assemble("resident", "main.s", mode), RESIDENT_MAX, b"\0\0")
    cart = Cartridge()
    for bank, signature in SIGNATURES.items():
        cart.put(f"bank-{bank}-signature", bank, SIGNATURE_OFFSET, signature)
    cart.put("resident", 1, 0, resident, physical_page=0x3E)
    cart.put("core-assets", 1, RESIDENT_MAX, pages[0x3F], physical_page=0x3F)
    (BUILD / "pengo-assets.bin").write_bytes(pages[0x3F])
    offsets = {2: SIGNATURE_OFFSET + 2, 3: SIGNATURE_OFFSET + 2}
    lines = [f"BANK_{bank}_SIGNATURE equ ${value.hex()}" for bank, value in SIGNATURES.items()]
    lines += [f"BANK_SIGNATURE_ADDRESS equ ${0xC000 + SIGNATURE_OFFSET:04x}",
              f"CORE_ASSET_BYTES equ {len(pages[0x3F])}", "BOOT_STREAM_COUNT equ 6", "boot_stream_table"]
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
        rom_readable_free_bytes=remaining, phase5_audio_reserve_bytes=3594,
        rom_free_after_audio_reserve=remaining - 3594,
        segments=sorted(cart.segments, key=lambda item: (item['bank'], item['start'])),
        assets=asset_manifest, game_phase=mode,
    )
    if remaining < 3594:
        raise ValueError("Phase 5 audio reservation does not fit in readable cartridge space")
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    rom_path.write_bytes(cart.image)
    print(f"Built {len(cart.image)} bytes: resident {len(resident)}, bootstrap {len(bootstrap)}, "
          f"{remaining} readable ROM bytes free before Phase 5 audio")


def main():
    global BUILD
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--phase1", action="store_true")
    mode.add_argument("--phase2", action="store_true")
    args = parser.parse_args()
    if args.phase1:
        BUILD = BUILD / "phase1"
        phase1()
    elif args.phase2:
        BUILD = BUILD / "phase2"
        phase_assets(2)
    else:
        phase_assets(3)


if __name__ == "__main__":
    main()
