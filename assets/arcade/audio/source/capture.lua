
local m=manager:machine(); local cpu=m.devices[":maincpu"]; local s=cpu.spaces.program; local dbg=m:debugger()
local out=assert(io.open("/mnt/e/projects/pengo/build/cues/events.tsv","w")); local frame,cursor,index,start=0,0,0,0
local seen={}
local cues={{0,0,0},{1,1,0},{2,2,0},{3,3,0},{4,4,0},{5,5,0},{6,6,0},{7,7,0},{8,8,0},{9,9,0},{10,1,1},{11,2,1},{12,3,1},{13,4,1},{14,5,1},{15,6,1},{16,7,1},{17,1,2},{18,2,2},{19,3,2},{20,4,2},{21,5,2},{22,6,2},{23,7,2},{24,8,2}}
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
