#!/usr/bin/env python3
"""Assemble and pack the 64 KiB Phase 1 Game Master Cartridge image."""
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


def assemble(name, source):
    binary = BUILD / f"pengo-{name}.bin"
    subprocess.run([
        "lwasm", "-9", "--format=raw", f"--output={binary}", "--symbols",
        f"--list={BUILD / f'pengo-{name}.lst'}", f"--map={BUILD / f'pengo-{name}.map'}",
        "-I", str(BUILD), "-I", str(ROOT / "src"), str(ROOT / "src" / source),
    ], check=True, cwd=ROOT)
    return binary.read_bytes()


def main():
    BUILD.mkdir(exist_ok=True)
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
        packed = compress(raw)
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


if __name__ == "__main__":
    main()
