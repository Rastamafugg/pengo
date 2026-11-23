#!/usr/bin/env python3
"""LadyBug GMC LZSS: LSB-first flags, 12-bit distance, 4-bit length minus three."""
from collections import defaultdict, deque

WINDOW = 4095
MIN_MATCH = 3
MAX_MATCH = 18


def compress(data: bytes) -> bytes:
    """Find a minimum-byte parse, including the cost of flag groups."""
    matches = []
    candidates = defaultdict(deque)
    for cursor in range(len(data)):
        offsets = {}
        if cursor + MIN_MATCH <= len(data):
            group = candidates[data[cursor:cursor + MIN_MATCH]]
            while group and cursor - group[0] > WINDOW:
                group.popleft()
            limit = min(MAX_MATCH, len(data) - cursor)
            longest = MIN_MATCH - 1
            for candidate in reversed(group):
                length = MIN_MATCH
                while length < limit and data[candidate + length] == data[cursor + length]:
                    length += 1
                for size in range(longest + 1, length + 1):
                    offsets[size] = cursor - candidate
                longest = max(longest, length)
                if longest == limit:
                    break
            group.append(cursor)
        matches.append(offsets)

    costs = [[0] * 8 for _ in range(len(data) + 1)]
    choices = [[(1, 0)] * 8 for _ in data]
    for cursor in range(len(data) - 1, -1, -1):
        for slot in range(8):
            next_slot = (slot + 1) % 8
            best = (1 + costs[cursor + 1][next_slot], -1, 0)
            for length, distance in matches[cursor].items():
                best = min(best, (2 + costs[cursor + length][next_slot], -length, distance))
            costs[cursor][slot] = best[0] + (slot == 0)
            choices[cursor][slot] = (-best[1], best[2])

    output = bytearray()
    cursor = 0
    while cursor < len(data):
        flag_offset = len(output)
        output.append(0)
        for bit in range(8):
            if cursor == len(data):
                break
            length, distance = choices[cursor][bit]
            if distance:
                output.extend(((distance << 4) | (length - MIN_MATCH)).to_bytes(2, "big"))
            else:
                output[flag_offset] |= 1 << bit
                output.append(data[cursor])
            cursor += length
    return bytes(output)


def decompress(stream: bytes, expanded_length: int) -> bytes:
    """Decode exactly one stream; reject invalid bounds and trailing bytes."""
    if expanded_length < 0:
        raise ValueError("expanded length must be non-negative")
    output = bytearray()
    cursor = 0
    while len(output) < expanded_length:
        if cursor == len(stream):
            raise ValueError("truncated LZSS flags")
        flags = stream[cursor]
        cursor += 1
        for bit in range(8):
            if len(output) == expanded_length:
                break
            if flags & (1 << bit):
                if cursor == len(stream):
                    raise ValueError("truncated LZSS literal")
                output.append(stream[cursor])
                cursor += 1
                continue
            if cursor + 2 > len(stream):
                raise ValueError("truncated LZSS match")
            distance, length = divmod(int.from_bytes(stream[cursor:cursor + 2], "big"), 16)
            length += MIN_MATCH
            cursor += 2
            if distance == 0 or distance > len(output):
                raise ValueError("invalid LZSS backward distance")
            if len(output) + length > expanded_length:
                raise ValueError("LZSS match overruns declared destination")
            for _ in range(length):
                output.append(output[-distance])
    if cursor != len(stream):
        raise ValueError("LZSS stream has trailing bytes")
    return bytes(output)
