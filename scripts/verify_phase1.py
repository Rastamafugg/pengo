#!/usr/bin/env python3
"""Verify the Phase 1 live memory, bus transactions, IRQs, and clock in emulators."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import tempfile
import time

from build_gmc import ASSETS_MAX, BANK_BYTES, BUILD, FRAME_BYTES, RESIDENT_MAX, ROOT, TITLE, sha256

ROM = BUILD / "pengo.rom"
RECEIPT = BUILD / "phase1-verification.json"
STATE_WORDS = ("FRAMES", "FB_COMMIT_SEQ", "FB_SIM_SEQ", "SCOPE_IRQ_HITS",
               "SCOPE_SEQ", "FB_MISSED_COMMITS")
STATE_BYTES = ("SCOPE_FAULTS", "FB_RENDER_PENDING", "FB_FRONT_ID", "FB_BACK_ID",
               "RUNTIME_READY", "RUNTIME_ERROR")
BANK_SITES = ("boot_select_signature2", "boot_select_signature3",
              "boot_select_resident", "boot_select_stream")
BOOT_OK = bytes.fromhex("a55ab202b3030005")
OFFSETS = (0xA0, 0xB4)


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def symbols(stage):
    return {name: int(value, 16) for name, value in re.findall(
        r"^Symbol: (\w+) .* = (\w+)$", (BUILD / f"pengo-{stage}.map").read_text(), re.M)}


class Remote:
    def __init__(self, port, process):
        deadline = time.monotonic() + 10
        while True:
            try:
                self.socket = socket.create_connection(("127.0.0.1", port), timeout=1)
                break
            except OSError:
                if time.monotonic() >= deadline or process.poll() is not None:
                    raise
                time.sleep(0.01)
        self.socket.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.socket.settimeout(10)
        self.stream = self.socket.makefile("rb")
        self.socket.sendall(b"+")

    def cmd(self, command):
        body = command.encode("ascii")
        self.socket.sendall(b"$" + body + f"#{sum(body) & 255:02x}".encode())
        prefix = self.stream.read(1)
        while prefix == b"+":
            prefix = self.stream.read(1)
        require(prefix == b"$", f"GDB did not reply to {command}: {prefix!r}")
        reply = bytearray()
        while True:
            byte = self.stream.read(1)
            if byte == b"#":
                break
            require(byte, f"truncated GDB packet for {command}")
            reply.extend(byte)
        require(int(self.stream.read(2), 16) == sum(reply) & 255,
                f"GDB checksum mismatch for {command}")
        self.socket.sendall(b"+")
        return reply.decode("ascii")

    def registers(self):
        data = bytes.fromhex(self.cmd("g")[:28])
        return dict(cc=data[0], a=data[1], dp=data[3], sp=int.from_bytes(data[10:12], "big"),
                    pc=int.from_bytes(data[12:14], "big"))

    def read(self, address, count):
        result = bytearray()
        for offset in range(0, count, 256):
            size = min(count - offset, 256)
            data = bytes.fromhex(self.cmd(f"m{address + offset:x},{size:x}"))
            require(len(data) == size, f"short GDB memory read at {address + offset:#06x}")
            result.extend(data)
        return bytes(result)

    def write(self, address, data):
        require(self.cmd(f"M{address:x},{len(data):x}:{data.hex()}") == "OK",
                f"GDB could not write at {address:#06x}")

    def point(self, address, enable=True, kind=0, size=1):
        require(self.cmd(f"{'Z' if enable else 'z'}{kind},{address:x},{size:x}") == "OK",
                f"GDB could not set/remove point at {address:#06x}")

    def stop_at(self, address, command="c"):
        report = self.cmd(command)
        require(report.startswith(("S", "T")), f"GDB did not stop: {report}")
        regs = self.registers()
        require(regs['pc'] == address, f"expected PC {address:#06x}, stopped at {regs}, {report}")
        return regs

    def monitor(self, command):
        return self.cmd(f"qRcmd,{command.encode().hex()}")

    def close(self):
        self.stream.close()
        self.socket.close()


@contextmanager
def xroar(binary, rom, name, options=(), phase=1):
    with socket.socket() as unused_port:
        unused_port.bind(("127.0.0.1", 0))
        port = unused_port.getsockname()[1]
    log = BUILD / f"phase{phase}-xroar-{name}.log"
    with log.open("wb") as output:
        process = subprocess.Popen([
            binary, "-ui", "null", "-ao", "null", "-machine", "coco3", "-ram", "512",
            "-ram-init", "random", "-cart-type", "gmc", "-cart-rom", str(rom),
            "-cart-autorun", "-tv-input", "rgb", "-gdb", "-gdb-ip", "127.0.0.1",
            "-gdb-port", str(port), "-trace-timing", *options,
        ], stdout=output, stderr=subprocess.STDOUT, cwd=ROOT)
        remote = None
        try:
            remote = Remote(port, process)
            remote.cmd("?")
            yield remote, log
        finally:
            if remote:
                remote.close()
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


def read_state(remote, sym):
    start, end = sym['PHASE1_STATE_START'], sym['PHASE1_STATE_END']
    raw = remote.read(start, end - start)
    return {key: int.from_bytes(raw[sym[key]-start:sym[key]-start+size], "big")
            for keys, size in ((STATE_WORDS, 2), (STATE_BYTES, 1)) for key in keys}


def pages(remote):
    return [value & 63 for value in remote.read(0xFFA0, 8)]


def expected_map(back, par7):
    first = (0x28, 0x2D)[back]
    return [0x38, *range(first, first + 5), 0x3E, par7]


def pattern_b():
    return bytes(0x20 + (row % 16) + column for row in range(224) for column in range(160)) + bytes(160)


def verify_frame(remote, back, frame):
    name = "AB"[back]
    live = remote.read(0x2000, FRAME_BYTES)
    guard = remote.read(0xACA0, 16)
    expected_guard = bytes(range(OFFSETS[back] & 0xF0, (OFFSETS[back] & 0xF0) + 16))
    require(live == frame, f"framebuffer {name}: expected {sha256(frame)}, got {sha256(live)}")
    row204 = live[204 * 160:205 * 160]
    require(remote.read(0x9F80, 128) + remote.read(0xA000, 32) == row204,
            f"framebuffer {name}: row 204 does not cross at $A000")
    if back == 1:
        require(all(row204) and row204[127:129] == b"\xab\xac",
                "Buffer B: row 204 boundary pattern mismatch")
    require(remote.read(0xAC00, 160) == bytes(160), f"framebuffer {name}: bottom row not black")
    require(guard == expected_guard, f"framebuffer {name}: guard modified")
    (BUILD / f"phase1-frame-{name}.4bpp").write_bytes(live)
    return dict(bytes=len(live), sha256=sha256(live), row204_sha256=sha256(row204),
                row204_at_boundary=row204[127:129].hex(), row224_black=True, guard=guard.hex())


def monitor_cycles(remote):
    result = remote.monitor("cycles")
    if not result or result.startswith("E"):
        return None
    match = re.fullmatch(r"(\d+) cycles\s*", bytes.fromhex(result).decode("ascii"))
    return int(match[1]) if match else None


def trace_records(log):
    return [(int(pc, 16), code, int(accumulator, 16), int(ticks))
            for pc, code, accumulator, ticks in re.findall(
                r"^([0-9a-f]{4})\| ([0-9a-f]+)\s+.*?\ba=([0-9a-f]{2})\b.*?\bdt=(\d+)$",
                log.read_text(), re.M)]


def verify_xroar(binary, boot, run, rom, frames):
    relocated = lambda name: boot['LOADER_RAM'] + boot[name] - boot['loader_start']
    unexpected_bank = BUILD / "phase1-unexpected-bank-write.sna"
    unexpected_bank.unlink(missing_ok=True)
    options = ("-trap", f"pc={boot['boot_entry']:#x}", "-trap-range", "1-1", "-trap-trace-n", "15",
               "-trap", "write=0xff40", "-trap-trace-n", "1",
               "-trap", "write=0xff40", "-trap-range", "9", "-trap-snap", str(unexpected_bank),
               "-trap", "write=0xff41", "-trap-trace-n", "6",
               "-trap", "write=0xff01", "-trap-trace-n", "1",
               "-trap", "write=0xff03", "-trap-trace-n", "1",
               "-trap", "write=0xff23", "-trap-trace-n", "1",
               "-trap", f"pc={relocated('boot_allram'):#x}", "-trap-range", "1-1", "-trap-trace-n", "2",
               "-trap", f"pc={run['init_video']:#x}", "-trap-range", "1-1", "-trap-trace-n", "88")
    frame_references = (TITLE.with_suffix(".4bpp").read_bytes(), pattern_b())
    palette = TITLE.with_suffix(".pal").read_bytes()
    window_info, framebuffer_info = {}, {}
    commits = []
    vector = bytes([0x7E]) + run['vbord_irq'].to_bytes(2, "big")
    with xroar(binary, ROM, "canonical", options) as (remote, log):
        for address in (relocated('boot_halt'), run['runtime_fault_halt'], run['scope_restored']):
            remote.point(address)
        remote.stop_at(run['scope_restored'])
        require(remote.read(0, len(BOOT_OK)) == BOOT_OK, "XRoar: boot proof or bank signatures differ")
        before = read_state(remote, run)
        back = before['FB_BACK_ID']
        require(pages(remote) == expected_map(back, 0x3F), "default physical map mismatch")
        for name, address, size in (("resident", 0xC000, RESIDENT_MAX), ("assets", 0xE000, ASSETS_MAX)):
            assembled = (BUILD / f"pengo-{name}.bin").read_bytes()
            bank_offset = BANK_BYTES + address - 0xC000
            expected = assembled.ljust(size, b"\xff")
            live = remote.read(address, size)
            require(rom[bank_offset:bank_offset + size] == live == expected,
                    f"{name}: live physical RAM, ROM bank 1 and assembled bytes differ")
            window_info[name] = dict(payload_bytes=len(assembled), payload_sha256=sha256(assembled),
                                     window_bytes=size, live_window_sha256=sha256(live))
        require(rom[2 * BANK_BYTES:2 * BANK_BYTES + 16] != remote.read(0xC000, 16),
                "resident still reads from the last-selected cartridge bank")
        remote.write(0xDFFF, b"\x69")
        try:
            require(remote.read(0xDFFF, 1) == b"\x69", "resident window is not writable RAM")
        finally:
            remote.write(0xDFFF, b"\xff")
        require(remote.read(0xDFFF, 1) == b"\xff", "resident RAM probe did not restore original byte")
        require(remote.read(0xFFF8, 2) == bytes.fromhex("fef7") and remote.read(0xFEF7, 3) == vector,
                "CPU IRQ vector does not target the forced RAM trampoline")
        require(bytes(value & 63 for value in remote.read(0xFFB0, 16)) == palette,
                "live GIME palette differs from core asset")
        require(not before['RUNTIME_ERROR'] and before['RUNTIME_READY'] == 0xA5,
                "runtime not ready")
        require(before['FB_MISSED_COMMITS'] == before['SCOPE_FAULTS'] == before['FB_RENDER_PENDING'] == 0,
                "runtime reported a failed startup frame or scope")

        remote.point(run['scope_restored'], False)
        for address, size in ((0xFF40, 1), (0xFF9D, 1), (0x2000, 0xA000)):
            remote.point(address, kind=2, size=size)
        raw_tick_reply = remote.monitor("event_ticks")
        require(remote.monitor("trace 1") == "OK", "XRoar tracing unavailable")
        remote.stop_at(run['calibration_start'], "s")
        first_nop_cycle = monitor_cycles(remote)
        for address in range(run['calibration_start'] + 1, run['calibration_end'] + 1):
            remote.stop_at(address, "s")
        last_nop_cycle = monitor_cycles(remote)
        require(remote.monitor("trace 0") == "OK", "could not disable XRoar tracing")
        framebuffer_info['AB'[back]] = verify_frame(remote, back, frame_references[back])

        for ordinal in range(1, frames + 1):
            inspect_irq = ordinal in (1, frames)
            if inspect_irq:
                remote.point(run['vbord_irq'])
                irq = remote.stop_at(run['vbord_irq'])
                remote.point(run['vbord_irq'], False)
                require(irq['sp'] == 0x1FF2 and irq['dp'] == 0 and irq['cc'] & 0x10,
                        "IRQ is not using fixed direct page and stack")
                require(pages(remote) == expected_map(back, 0x34) and remote.read(0xFEF7, 3) == vector,
                        "IRQ did not enter through the same forced vector under PAR7=$34")
                expected_scope = (before['SCOPE_SEQ'] + ordinal - 1) & 0xFFFF
                require(remote.read(0xE000, 2) == expected_scope.to_bytes(2, "big"),
                        "scoped RAM sentinel missing at IRQ entry")
            committed = remote.stop_at(run['vbord_offset_write'] + 3)
            require(committed['a'] == OFFSETS[back], "wrong value on actual GIME $FF9D write")
            front, back = back, back ^ 1
            if inspect_irq:
                remote.point(run['scope_irq_return'])
                returned = remote.stop_at(run['scope_irq_return'])
                remote.point(run['scope_irq_return'], False)
                require(returned['sp'] == 0x1FFE and returned['cc'] & 0x10 == 0,
                        "IRQ did not restore stack or unmasked IRQ state")
                require(pages(remote) == expected_map(back, 0x34) and remote.read(0xFEF7, 3) == vector,
                        "IRQ clobbered scoped PAR7 or its forced vector")
                require(remote.read(0xE000, 2) == expected_scope.to_bytes(2, "big"),
                        "scoped RAM sentinel changed over IRQ")
            remote.point(run['scope_restored'])
            remote.stop_at(run['scope_restored'])
            remote.point(run['scope_restored'], False)
            after = read_state(remote, run)
            require(pages(remote) == expected_map(back, 0x3F), "wrong BACK pages or PAR7 not restored")
            require(after['FB_FRONT_ID'] == front and after['FB_BACK_ID'] == back,
                    "FRONT/BACK owners did not exchange")
            require(all(after[key] == (before[key] + ordinal) & 0xFFFF for key in STATE_WORDS[:-1]),
                    f"missed IRQ, commit, simulation or scope sequence: {before} -> {after}")
            require(not any(after[key] for key in ('FB_MISSED_COMMITS', 'SCOPE_FAULTS',
                                                  'FB_RENDER_PENDING', 'RUNTIME_ERROR')),
                    f"runtime fault or missed commit: {after}")
            if ordinal in (1, frames - 1, frames):
                framebuffer_info['AB'[back]] = verify_frame(remote, back, frame_references[back])
            commits.append(dict(sequence=after['FB_COMMIT_SEQ'], voff1=committed['a'], front=front, back=back))

    trace = trace_records(log)
    require(not unexpected_bank.exists(), "more than eight $FF40 bus writes since power-on")
    writes = [(pc, value) for pc, code, value, _ in trace if code == "b7ff40"]
    require(writes == [(relocated(name), bank) for name, bank in
                       zip(BANK_SITES[:3] + (BANK_SITES[3],) * 5, (2, 3, 1, 2, 3, 2, 3, 2))],
            f"unexpected $FF40 writes: {writes}")
    allram = next((number for number, row in enumerate(trace)
                   if row[:2] == (relocated('boot_allram'), "b7ffdf")), -1)
    require(allram >= 0 and not any(row[1] == "b7ff40" for row in trace[allram:]),
            "all-RAM handoff missing or $FF40 rewritten after handoff")
    boot_io = [(code, value) for _, code, value, _ in trace[:allram] if code in ("b7ff90", "b7ffde")]
    require(boot_io == [("b7ff90", 0x6C), ("b7ffde", 0x6C)],
            "native INIT0 (MMU, IRQ, forced FExx RAM, SCS) must be written before cartridge TY clear")
    video_writes = {code[-4:]: value if code.startswith("b7") else 0
                    for pc, code, value, _ in trace if run['init_video'] <= pc < run['phase1_ready']
                    and re.fullmatch(r"(?:b7|7f)ff(?:92|98|99|9a|9c|9d|9e|9f)", code)}
    require(video_writes == {'ff92': 8, 'ff98': 0x80, 'ff99': 0x7E, 'ff9a': 0, 'ff9c': 0,
                             'ff9d': 0xA0, 'ff9e': 0, 'ff9f': 0},
            f"GIME hardware write trace mismatch: {video_writes}")
    psg_writes = [(number, value) for number, (_, code, value, _) in enumerate(trace) if code == "b7ff41"]
    require([value for _, value in psg_writes] == [0x9F, 0xBF, 0xDF, 0xFF] * 3,
            "cold and runtime PSG mute sequence differs")
    require(all([row[1] for row in trace[number + 1:number + 6]] == ["12"] * 4 + ["39"]
                for number, _ in psg_writes), "one or more PSG writes lacks four NOPs and an RTS")
    audio_select = [(code, value) for _, code, value, _ in trace[allram:]
                    if code in ("b7ff01", "b7ff03", "b7ff23", "b7ff41")]
    mute = [("b7ff41", value) for value in (0x9F, 0xBF, 0xDF, 0xFF)]
    require(audio_select == [("b7ff01", 0x34), ("b7ff23", 0x34), ("b7ff03", 0x3C)]
            + mute + [("b7ff23", 0x3C)] + mute,
            "cartridge SND select or runtime mute/master-enable order differs")
    nop_ticks = [ticks for pc, code, _, ticks in trace
                 if run['calibration_start'] <= pc < run['calibration_end'] and code == "12"]
    require(nop_ticks == [16] * 4, f"expected four 16-tick NOPs, got {nop_ticks}")
    monitor_delta = (last_nop_cycle - first_nop_cycle if first_nop_cycle is not None
                     and last_nop_cycle is not None else None)
    require(monitor_delta == 4, f"XRoar monitor cycles did not measure four fixed-rate units: {monitor_delta}")
    require(raw_tick_reply and bytes.fromhex(raw_tick_reply).startswith(b"unknown monitor command"),
            "XRoar raw event_ticks monitor reply changed; review calibration")
    return dict(windows=window_info, boot_proof=BOOT_OK.hex(), ty_all_ram=True,
                boot_bank_values=[value for _, value in writes], bank_writes_after_handoff=0,
                forced_irq_vector=vector.hex(), scope_irq_hits=frames, scope_faults=0, frames=frames,
                commit_samples=commits, missed_commits=0, framebuffer_writes_during_flips=0,
                front_write_faults=0, framebuffers=framebuffer_info, gime_writes=video_writes,
                live_palette=palette.hex(), palette_sha256=sha256(palette), psg_mute_writes=len(psg_writes),
                pia_cartridge_route_and_double_mute=True,
                clock=dict(source="XRoar -trace-timing, GDB monitor trace", nop_event_ticks=nop_ticks,
                           cpu_cycles_per_nop=2, event_ticks_per_cpu_cycle=8,
                           monitor_cycles_delta_for_four_nops=monitor_delta,
                           raw_event_ticks_exposed_by_gdb=False))


def alias_fixture(boot, rom, phase=1):
    image = bytearray(rom)
    # Phase 6 loads the resident through the stream loop.
    sites = tuple(name for name in BANK_SITES
                  if phase != 6 or name != "boot_select_resident")
    for name in sites:
        start = boot[name] - 0xC000
        require(image[start:start + 3] == b"\xb7\xff\x40", f"unexpected bank STA encoding at {name}")
        image[start + 2] = 0x44
    path = BUILD / f"phase{phase}-mirror-probe.rom"
    path.write_bytes(image)
    return path


def verify_xroar_alias(binary, path, boot, run):
    with xroar(binary, path, "mirror") as (remote, _):
        remote.point(boot['LOADER_RAM'] + boot['boot_halt'] - boot['loader_start'])
        remote.point(run['scope_restored'])
        remote.stop_at(run['scope_restored'])
        require(remote.read(0, len(BOOT_OK)) == BOOT_OK, "XRoar $FF44 alias did not reproduce canonical boot")
        return dict(port="FF44", boot_proof=BOOT_OK.hex(), reached_resident=True)


def verify_mame(binary, rompath, alias, boot_symbols, run, rom, phase=1):
    boot_expected = BOOT_OK[:-1] + bytes((8 if phase == 4 else 5 if phase == 1 else 6,))
    offsets = {key: run[key] for key in STATE_WORDS + STATE_BYTES}
    fields = ", ".join(f"space:read_{'u16' if key in STATE_WORDS else 'u8'}({value})"
                       for key, value in offsets.items())
    script = BUILD / f"phase{phase}-mame-probe.lua"
    script.write_text(f"""
local cpu = manager:machine().devices[':maincpu']
local space = cpu.spaces['program']
local bytes = function(address, count)
    local reply = ''
    for offset = 0, count - 1 do
        reply = reply .. string.format('%02x', space:read_u8(address + offset))
    end
    return reply
end
local reported = false
emu.register_frame_done(function()
    if reported then return end
    local failure = space:read_u8({run['BOOT_ERROR']})
    if (space:read_u8({run['BOOT_FLAG']}) == 0 and failure >= 2 and failure <= 4) or
       (space:read_u8({run['BOOT_FLAG']}) == 0xa5 and space:read_u8({run['RUNTIME_READY']}) == 0xa5
        and space:read_u16({run['FB_COMMIT_SEQ']}) >= 8) then
        local state = {{{fields}}}
        local line = {{'PENGO', bytes(0, {len(boot_expected)}), bytes(0xc000, 16), string.format('%04x', cpu.state['PC'].value)}}
        for _, value in ipairs(state) do line[#line + 1] = tostring(value) end
        print(table.concat(line, ' '))
        reported = true
    end
end, 'phase1')
""")
    results = {}
    for name, path in (("canonical", ROM), ("mirror", alias)):
        with tempfile.TemporaryDirectory(dir=BUILD, prefix=f"phase{phase}-mame-") as settings:
            process = subprocess.run([
                binary, "coco3", "-ext", "games_master", "-cart", str(path), "-ramsize", "512K",
                "-rompath", str(rompath), "-skip_gameinfo", "-video", "none", "-sound", "none",
                "-nothrottle", "-debug", "-debugger", "none", "-autoboot_delay", "0",
                "-autoboot_script", str(script), "-cfg_directory", settings, "-nvram_directory", settings,
                "-seconds_to_run", "6",
            ], capture_output=True, text=True, timeout=40, cwd=BUILD,
                env=dict(os.environ, SDL_AUDIODRIVER="dummy"))
        log = BUILD / f"phase{phase}-mame-{name}.log"
        log.write_text(process.stdout + process.stderr)
        reply = next((line.split()[1:] for line in process.stdout.splitlines() if line.startswith("PENGO ")), None)
        require(process.returncode == 0 and "[LUA ERROR]" not in log.read_text() and reply,
                f"MAME {name} did not complete the Lua probe: {log}")
        boot, prefix, pc = map(lambda value: value.lower(), reply[:3])
        state = dict(zip(offsets, map(int, reply[3:])))
        require(len(state) == len(offsets), f"MAME {name} emitted incomplete runtime state")
        if name == "canonical":
            require(boot == boot_expected.hex() and prefix == rom[BANK_BYTES:BANK_BYTES + 16].hex(),
                    "MAME $FF40: bank proofs or live resident identity failed")
            program_counter = int(pc, 16)
            in_low_module = (phase == 4 and run['low_module_start'] <= program_counter < run['low_module_end'])
            require((in_low_module or run[f'phase{phase}_loop'] <= program_counter
                     < (run['map_back'] if phase == 1 else 0xE000))
                    and state['RUNTIME_READY'] == 0xA5 and state['FB_COMMIT_SEQ'] >= 8
                    and not any(state[key] for key in ('RUNTIME_ERROR', 'SCOPE_FAULTS', 'FB_MISSED_COMMITS')),
                    f"MAME $FF40 did not reach the running resident: {state}, PC={pc}")
        else:
            halt = boot_symbols['LOADER_RAM'] + boot_symbols['boot_halt'] - boot_symbols['loader_start']
            require(boot.startswith("0000") and boot[12:16] == "0200" and halt <= int(pc, 16) <= halt + 2,
                    f"MAME $FF44 did not fail cleanly at bank 2 signature: {boot}, PC={pc}")
        results[name] = dict(port="FF40" if name == "canonical" else "FF44", boot_proof=boot,
                             live_prefix=prefix, pc=pc, boot_error=int(boot[12:14], 16),
                             reached_resident=name == "canonical")
        if name == "canonical":
            results[name]['state'] = state
    return results


def main():
    global BUILD, ROM, RECEIPT
    BUILD = BUILD / "phase1"
    ROM = BUILD / "pengo.rom"
    RECEIPT = BUILD / "phase1-verification.json"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frames", type=int, default=120)
    parser.add_argument("--xroar", default="xroar")
    parser.add_argument("--mame", default="mame")
    parser.add_argument("--mame-rompath", type=Path, default=Path.home() / "mame/roms")
    args = parser.parse_args()
    if not 4 <= args.frames <= 4096:
        parser.error("--frames must be between 4 and 4096")

    RECEIPT.unlink(missing_ok=True)
    result = dict(status="fail")
    try:
        rom = ROM.read_bytes()
        manifest = json.loads((BUILD / "pengo-gmc-manifest.json").read_text())
        result['rom_sha256'] = sha256(rom)
        require(len(rom) == 65536 and result['rom_sha256'] == manifest['rom_sha256'],
                "ROM size or manifest digest mismatch")
        result['base_commit'] = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, cwd=ROOT).strip()
        result['xroar_version'] = subprocess.check_output([args.xroar, "--version"], text=True).splitlines()[0]
        result['mame_version'] = subprocess.check_output([args.mame, "-version"], text=True).splitlines()[0]
        require(result['mame_version'].startswith("0.220 "), "MAME bank discriminator requires 0.220")
        boot, run = symbols("bootstrap"), symbols("resident")
        result['xroar'] = verify_xroar(args.xroar, boot, run, rom, args.frames)
        alias = alias_fixture(boot, rom)
        result['mirror_probe_sha256'] = sha256(alias.read_bytes())
        result['xroar_mirror'] = verify_xroar_alias(args.xroar, alias, boot, run)
        result['mame'] = verify_mame(args.mame, args.mame_rompath.resolve(), alias, boot, run, rom)
        result['status'] = "pass"
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        result['error'] = str(error)
        raise SystemExit(f"Phase 1 verification failed: {error}") from error
    finally:
        RECEIPT.write_text(json.dumps(result, indent=2) + "\n")
    print(f"PASS: {args.frames} XRoar Vbord commits, full A/B and live RAM hashes, "
          "16 event ticks per NOP, MAME 0.220 $FF40 / $FF44 discrimination")


if __name__ == "__main__":
    main()
