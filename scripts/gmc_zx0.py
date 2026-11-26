"""Classic ZX0 boot compression; bounded, independently decoded host round trip.

Compressor: Einar Saukas, BSD-3-Clause, vendored in scripts/zx0.
6809 decoder: Doug Masten, zlib license, src/zx0.s.
"""
import hashlib
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def compress(data):
    directory = ROOT / 'build/zx0'
    directory.mkdir(parents=True, exist_ok=True)
    executable = directory / 'zx0'
    sources = [ROOT / 'scripts/zx0' / name for name in
               ('zx0.c', 'memory.c', 'optimize.c', 'compress.c')]
    if not executable.exists() or any(path.stat().st_mtime > executable.stat().st_mtime for path in sources):
        subprocess.run(['cc', '-O2', *map(str, sources), '-o', str(executable)], check=True)
    digest = hashlib.sha256(data).hexdigest()
    raw = directory / (digest + '.bin')
    output = raw.with_suffix('.zx0')
    if not output.exists():
        raw.write_bytes(data)
        subprocess.run([str(executable), '-c', '-f', str(raw), str(output)], check=True,
                       stdout=subprocess.DEVNULL)
    packed = output.read_bytes()
    if decompress(packed, len(data)) != data:
        raise ValueError('ZX0 round trip differs')
    return packed


def decompress(data, expanded_length):
    cursor = 0
    mask = bits = 0
    output = bytearray()

    def byte():
        nonlocal cursor
        if cursor >= len(data):
            raise ValueError('truncated ZX0 source')
        value = data[cursor]
        cursor += 1
        return value

    def bit():
        nonlocal mask, bits
        mask >>= 1
        if not mask:
            bits, mask = byte(), 128
        return bool(bits & mask)

    def elias(first=None):
        value = 1
        stop = bit() if first is None else first
        while not stop:
            value = value * 2 + bit()
            stop = bit()
        return value

    def copy(distance, count):
        if not 0 < distance <= len(output) or len(output) + count > expanded_length:
            raise ValueError('ZX0 match exceeds declared destination')
        for _ in range(count):
            output.append(output[-distance])

    distance = 1
    literals = True
    while True:
        if literals:
            count = elias()
            if len(output) + count > expanded_length:
                raise ValueError('ZX0 literals exceed declared destination')
            output.extend(byte() for _ in range(count))
            new_offset = bit()
        else:
            new_offset = True
        if new_offset:
            high = elias()
            if high == 256:
                if len(output) != expanded_length or cursor != len(data):
                    raise ValueError('ZX0 length or trailing source mismatch')
                return bytes(output)
            low = byte()
            distance = high * 128 - (low >> 1)
            count = elias(bool(low & 1)) + 1
        else:
            count = elias()
        copy(distance, count)
        literals = not bit()
