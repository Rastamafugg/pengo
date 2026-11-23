#!/usr/bin/env python3
"""Capture Pengo video RAM, rotated video, and ordered Namco writes in MAME 0.220.

Run in WSL from the repository root. Commercial ROMs remain outside this repo.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def parse_frames(value):
    if not value:
        return []
    return sorted({int(part.strip()) for part in value.split(',') if part.strip()})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--rom', type=Path, default=Path.home() / 'mame/roms/pengo.zip')
    ap.add_argument('--frames', type=int, default=7200)
    ap.add_argument('--coin-frame', type=int, default=4800)
    ap.add_argument('--start-frame', type=int, default=None,
                    help='Frame to press 1P start; defaults to coin frame + 30')
    ap.add_argument('--samples', default='',
                    help='Comma-separated exact frame numbers to save as MAME video')
    ap.add_argument('--sample-interval', type=int, default=120,
                    help='Also save video every N frames; use 0 to disable')
    ap.add_argument('--input-plan', choices=('default', 'idle', 'rapid'), default='default',
                    help='Joystick plan after start: original path, idle, or rapid sweep/push')
    ap.add_argument('--easy', action='store_true',
                    help='Set the MAME difficulty DIP switch to Easy before boot')
    ap.add_argument('--five-lives', action='store_true',
                    help='Set the MAME lives DIP switch to five before boot')
    ap.add_argument('--rack-test', action='store_true',
                    help='Enable the MAME Rack Test (Cheat) DIP switch before boot')
    ap.add_argument('--skip-frames', default='',
                    help='Comma-separated frames to pulse the Rack Test (Cheat) DIP switch')
    ap.add_argument('--score-tens', type=int, default=0,
                    help='Inject a displayed score in tens of points for a high-score-entry capture')
    ap.add_argument('--score-frame', type=int, default=None,
                    help='Frame to inject --score-tens; defaults to start frame + 400')
    ap.add_argument('--out', type=Path, default=ROOT / 'build/capture')
    args = ap.parse_args()
    if args.frames <= 0 or args.sample_interval < 0:
        ap.error('--frames must be positive and --sample-interval non-negative')
    sample_frames = parse_frames(args.samples)
    if not args.samples and args.coin_frame == 4800 and args.frames >= 4805:
        sample_frames.append(4805)
        sample_frames = sorted(set(sample_frames))
    skip_frames = parse_frames(args.skip_frames)
    if any(frame < 1 or frame > args.frames for frame in sample_frames + skip_frames):
        ap.error('sample and skip frame numbers must be within --frames')
    start_frame = args.start_frame if args.start_frame is not None else args.coin_frame + 30
    score_frame = args.score_frame if args.score_frame is not None else start_frame + 400
    if args.score_tens < 0 or args.score_tens > 999999:
        ap.error('--score-tens must be between 0 and 999999')
    if args.score_tens and not (1 <= score_frame <= args.frames):
        ap.error('--score-frame must be within --frames when --score-tens is set')
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    lua = r'''
local machine = manager:machine()
local cpu = machine.devices[":maincpu"]
local space = cpu.spaces.program
local debugger = machine:debugger()
local video = machine:video()
local frame, cursor = 0, 0
local log = assert(io.open("OUT/events.tsv", "w"))
local ram = assert(io.open("OUT/ram.bin", "wb"))
local program = assert(io.open("OUT/program.bin", "wb"))
for a=0,0x7fff do program:write(string.char(space:read_u8(a))) end
program:close()
local function frameset(text)
  local result={}
  for n in string.gmatch(text,"[^,]+") do result[tonumber(n)]=true end
  return result
end
local sample_frames=frameset("SAMPLE_FRAMES")
local skip_frames=frameset("SKIP_FRAMES")
local score_tens=SCORE_TENS
local function field(tag,mask)
  for _,f in pairs(machine:ioport().ports[tag].fields) do
    if f.mask == mask then return f end
  end
  error("missing field "..tag.." mask "..mask)
end
local function set_dip(mask,value)
  field(":DSW0",mask).user_value=value
end
local coin, start = field(":IN0",0x10), field(":IN1",0x20)
local left, right, up, down, push = field(":IN0",4), field(":IN0",8),field(":IN0",1),field(":IN0",2),field(":IN0",0x80)
local rack=field(":DSW0",0x20)
if EASY then set_dip(0xc0,0xc0) end
if FIVE_LIVES then set_dip(0x18,0) end
if RACK_TEST then rack.user_value=0 end
cpu:debug():wpset(space,"w",0x9000,0x20,nil,'printf "S %04X %02X %04X\\n", wpaddr, wpdata, pc ; g')
cpu:debug():wpset(space,"w",0x9040,8,nil,'printf "L %04X %02X %04X\\n", wpaddr, wpdata, pc ; g')
cpu:debug():wpset(space,"w",0x9020,16,nil,'printf "P %04X %02X %04X\\n", wpaddr, wpdata, pc ; g')
emu.register_frame_done(function()
  frame = frame + 1
  local console = debugger.consolelog
  while cursor < #console do
    cursor = cursor + 1
    local line = console[cursor]
    if line then log:write(frame,"\t",line,"\n") end
  end
  local bytes = {}
  for a=0x8000,0x8fff do bytes[#bytes+1] = string.char(space:read_u8(a)) end
  ram:write(table.concat(bytes))
  if (SAMPLE_INTERVAL > 0 and frame % SAMPLE_INTERVAL == 0) or sample_frames[frame] then
    local w,h = video:size()
    log:write(string.format("%d\tV %d %d\n",frame,w,h))
    local f=assert(io.open(string.format("OUT/frame-%05d.bgra",frame),"wb"))
    f:write(video:pixels()); f:close()
  end
  if frame == COIN_FRAME then coin:set_value(1) end
  if frame == COIN_FRAME+3 then coin:set_value(0) end
  if frame == START_FRAME then start:set_value(1) end
  if frame == START_FRAME+5 then start:set_value(0) end
  if score_tens > 0 and frame == SCORE_FRAME then
    local digits=string.format("%06d",score_tens)
    for i=1,6 do space:write_u8(0x8802+i,string.byte(digits,i)) end
    space:write_u8(0x880e,score_tens%256)
    space:write_u8(0x880f,math.floor(score_tens/256))
  end
  if skip_frames[frame] then rack:set_value(1) end
  if skip_frames[frame-1] then rack:set_value(0) end
  if INPUT_PLAN == "default" and frame > COIN_FRAME+180 then
    local phase = math.floor((frame-COIN_FRAME-180)/120)%4
    left:set_value(phase==0 and 1 or 0); up:set_value(phase==1 and 1 or 0)
    right:set_value(phase==2 and 1 or 0); down:set_value(phase==3 and 1 or 0)
    push:set_value(frame%60<5 and 1 or 0)
  elseif INPUT_PLAN == "rapid" and frame > START_FRAME+5 then
    local phase = math.floor((frame-START_FRAME-5)/18)%4
    left:set_value(phase==0 and 1 or 0); up:set_value(phase==1 and 1 or 0)
    right:set_value(phase==2 and 1 or 0); down:set_value(phase==3 and 1 or 0)
    push:set_value(frame%8<4 and 1 or 0)
  elseif INPUT_PLAN == "idle" or frame <= START_FRAME+5 then
    left:set_value(0); up:set_value(0); right:set_value(0); down:set_value(0); push:set_value(0)
  end
  if frame == FRAME_LIMIT then
    debugger:command("dasm OUT/pengo-z80.asm,0,8000")
    log:close(); ram:close(); machine:exit()
  end
end)
'''
    lua = lua.replace('OUT', out.as_posix())
    lua = lua.replace('SAMPLE_FRAMES', ','.join(map(str, sample_frames)))
    lua = lua.replace('SKIP_FRAMES', ','.join(map(str, skip_frames)))
    lua = lua.replace('SAMPLE_INTERVAL', str(args.sample_interval))
    lua = lua.replace('COIN_FRAME', str(args.coin_frame))
    lua = lua.replace('START_FRAME', str(start_frame))
    lua = lua.replace('SCORE_FRAME', str(score_frame))
    lua = lua.replace('SCORE_TENS', str(args.score_tens))
    lua = lua.replace('FRAME_LIMIT', str(args.frames))
    lua = lua.replace('INPUT_PLAN', json.dumps(args.input_plan))
    lua = lua.replace('EASY', 'true' if args.easy else 'false')
    lua = lua.replace('FIVE_LIVES', 'true' if args.five_lives else 'false')
    lua = lua.replace('RACK_TEST', 'true' if args.rack_test else 'false')
    with tempfile.TemporaryDirectory(prefix='pengo-mame-') as tmp:
        script = out / 'capture.lua'
        script.write_text(lua)
        cmd = ['mame', 'pengo', '-rompath', str(args.rom.parent), '-skip_gameinfo',
               '-nothrottle', '-video', 'none', '-sound', 'none', '-debug', '-debugger', 'none',
               '-autoboot_delay', '0', '-autoboot_script', str(script),
               '-cfg_directory', tmp, '-nvram_directory', tmp,
               '-seconds_to_run', str(int(args.frames/60)+10)]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=180,
                                env=dict(os.environ, SDL_AUDIODRIVER='dummy'))
        (out/'mame.log').write_text(result.stdout+result.stderr)
        if result.returncode or '[LUA ERROR]' in result.stdout+result.stderr or not (out/'ram.bin').exists() or (out/'ram.bin').stat().st_size != args.frames*4096:
            raise RuntimeError('MAME capture failed; inspect build/capture/mame.log')
    manifest = dict(driver='pengo', frames=args.frames, coin_frame=args.coin_frame,
                    start_frame=start_frame, exact_samples=sample_frames,
                    sample_interval=args.sample_interval, input_plan=args.input_plan,
                    difficulty='easy' if args.easy else 'default',
                    lives=5 if args.five_lives else 'default', rack_test=args.rack_test,
                    skip_frames=skip_frames, forced_score_tens=args.score_tens or None,
                    forced_score_frame=score_frame if args.score_tens else None,
                    mame_version=subprocess.check_output(['mame','-version'],text=True).splitlines()[0],
                    rom_sha256=hashlib.sha256(args.rom.read_bytes()).hexdigest(), command=cmd,
                    ram_record_bytes=4096, ram_base=0x8000,
                    frame_rate='2000/33 Hz',
                    input_description='coin and start pulses; joystick plan runs after start')
    (out/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    print(f'Captured {args.frames} frames at {out}')


if __name__ == '__main__':
    main()
