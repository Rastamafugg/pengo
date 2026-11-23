#!/usr/bin/env python3
"""Exercise ROM cue selectors in isolation through Pengo's own Z80 sequencer.

Selector tables: $7000/$7020/$7040 (music), $7060 (effect A),
$7070 (effect B). These intentionally overlap. IDs retain ROM identity.
Foreground is parked in the ROM input-wait loop at $1866; IRQ sound runs.
"""
import json
import os
from pathlib import Path
import subprocess
import tempfile

ROOT=Path(__file__).resolve().parents[1]

def main():
    out=ROOT/'build/cues'; out.mkdir(parents=True,exist_ok=True)
    rom=(ROOT/'build/capture/program.bin').read_bytes()
    cues=[]
    for group,table,ids in [('music',0x7000,range(10)),('effect-a',0x7060,range(1,8)),('effect-b',0x7070,range(1,9))]:
        for cue in ids:
            ptr=int.from_bytes(rom[table+cue*2:table+cue*2+2],'little')
            if ptr==0xffff: continue
            cues.append(dict(id=len(cues),group=group,selector=cue,table=table,pointer=ptr,label=f'{group}-{cue:02d}'))
    (out/'selectors.json').write_text(json.dumps(cues,indent=2)+'\n')
    entries=','.join('{'+str(c['id'])+','+str(c['selector'])+','+str(['music','effect-a','effect-b'].index(c['group']))+'}' for c in cues)
    lua=r'''
local m=manager:machine(); local cpu=m.devices[":maincpu"]; local s=cpu.spaces.program; local dbg=m:debugger()
local out=assert(io.open("OUT/events.tsv","w")); local frame,cursor,index,start=0,0,0,0
local seen={}
local cues={ENTRIES}
local slots={0x8c60,0x8c70,0x8c80,0x8c90,0x8ca0}
cpu:debug():wpset(s,"w",0x9000,32,nil,'printf "S %04X %02X %04X\\n", wpaddr, wpdata, pc ; g')
local function begin()
 index=index+1
 if index>#cues then out:close(); m:exit(); return false end
 for _,p in ipairs(slots) do for a=p,p+15 do s:write_u8(a,0) end end
 for a=0x8f00,0x8f3f do s:write_u8(a,0) end
 s:write_u8(0x8cbb,3); s:write_u8(0x8cbc,0); s:write_u8(0x8cbd,0); s:write_u8(0x8cbf,1)
 s:write_u8(0x8819,1); s:write_u8(0x9041,1)
 cpu.state.PC.value=0x1866
 local c=cues[index]
 if c[3]==0 then
   for i=1,3 do s:write_u8(slots[i],1); s:write_u8(slots[i]+1,c[2]) end
 else
   local slot=c[3]+3
   s:write_u8(slots[slot],1); s:write_u8(slots[slot]+1,c[2]); s:write_u8(0x8cbb+c[3],255)
 end
 start=frame
 seen={}
 out:write(string.format("%d\tBEGIN %d\n",frame,c[1])); return true
end
emu.register_frame_done(function()
 frame=frame+1
 local console=dbg.consolelog
 while cursor<#console do cursor=cursor+1; if console[cursor] then out:write(frame,"\t",console[cursor],"\n") end end
 if frame==600 then begin() end
 if index>0 and index<=#cues then
   local active=false
   for _,p in ipairs(slots) do if s:read_u8(p)~=0 then active=true end end
   local bytes={}
   for a=0x8c60,0x8caf do bytes[#bytes+1]=string.char(s:read_u8(a)) end
   for a=0x8f00,0x8f3f do bytes[#bytes+1]=string.char(s:read_u8(a)) end
   local key=table.concat(bytes);local loop=active and seen[key]~=nil and frame-start>4
   if frame-start>=7200 or loop or (frame-start>4 and not active) then
     local status=loop and "loop-cycle" or (active and "capped" or "completed")
     out:write(string.format("%d\tEND %d %s\n",frame,cues[index][1],status)); begin()
   else seen[key]=frame end
 end
end)
'''.replace('OUT',out.as_posix()).replace('ENTRIES',entries)
    script=out/'capture.lua'; script.write_text(lua)
    (out/'events.tsv').unlink(missing_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        cmd=['mame','pengo','-rompath',str(Path.home()/'mame/roms'),'-skip_gameinfo','-nothrottle',
             '-video','none','-sound','none','-debug','-debugger','none','-autoboot_delay','0','-autoboot_script',str(script),
             '-cfg_directory',tmp,'-nvram_directory',tmp,'-seconds_to_run','3200']
        p=subprocess.run(cmd,capture_output=True,text=True,timeout=180,env=dict(os.environ,SDL_AUDIODRIVER='dummy'))
        (out/'mame.log').write_text(p.stdout+p.stderr)
        if p.returncode or '[LUA ERROR]' in p.stdout+p.stderr or not (out/'events.tsv').exists() or 'END 24' not in (out/'events.tsv').read_text(): raise RuntimeError('cue capture failed')
    print(f'Captured {len(cues)} ROM selectors')

if __name__=='__main__': main()
