local machine = manager:machine()
local cpu = machine.devices[":maincpu"]
local ram = cpu.spaces.program
local debugger = machine:debugger()
local frame, cursor, baseline, survivor = 0, 0, 0, 0

local function input(port, mask)
    for _, field in pairs(machine:ioport().ports[port].fields) do
        if field.mask == mask then return field end
    end
    error(port)
end

local coin, start = input(":IN0", 0x10), input(":IN1", 0x20)
local push, up = input(":IN0", 0x80), input(":IN0", 0x01)
local function trace(pc, condition)
    cpu:debug():bpset(pc, condition, 'printf "FLEE %04X %04X %02X %02X\n", pc, w@8822, b@8d98, b@8d1f ; g')
end
trace(0x33E6, "b@8d98==1")
trace(0x33F9, "b@8d98==2 && b@8ddd==0")
trace(0x3AAB, "b@8d98==2")
trace(0x3403, "b@8d98==1")
trace(0x340A, "b@8d98==1")
trace(0x348C, "b@8d98==1")
trace(0x34F3, "b@8d98==1")
trace(0x3D2C, "b@8d98==1 && (b@8824 & 3f)==0")
trace(0x3D66, "b@8d98==1")

emu.register_frame_done(function()
    frame = frame + 1
    local log = debugger.consolelog
    while cursor < #log do
        cursor = cursor + 1
        local row = log[cursor]
        if row and row:match("^FLEE ") and frame > 5400 then
            print(frame .. " " .. row)
        end
    end
    if frame == 4800 then coin:set_value(1) end
    if frame == 4803 then coin:set_value(0) end
    if frame == 4830 then start:set_value(1) end
    if frame == 4835 then start:set_value(0) end
    if frame == 5400 then
        ram:write_u8(0x8d98, 2)
        ram:write_u8(0x8ddd, 0)
        ram:write_u8(0x8d5f, 0)
        ram:write_u8(0x8d7f, 0)
        ram:write_u16(0x8d80, 0x7018)
        ram:write_u8(0x8d84, 2)
        ram:write_u8(0x8d9f, 2)
        ram:write_u8(0x8d8f, 0)
        ram:write_u8(0x8dbf, 0)
        ram:write_u16(0x8d00, 0x4018)
        ram:write_u8(0x8d1f, 2)
        push:set_value(1)
        print("5400 FIXTURE two walkers, no reserve; wall push then contact via controls")
        baseline = ram:read_u8(0x8d98)
    end
    if frame == 5402 then push:set_value(0) end
    if frame == 5430 then up:set_value(1) end
    if frame > 5400 and ram:read_u8(0x8d3f) ~= survivor then
        survivor = ram:read_u8(0x8d3f)
        print(string.format("%d SURVIVOR %02X %04X", frame, survivor, ram:read_u16(0x8822)))
    end
    if frame > 5400 and ram:read_u8(0x8d98) ~= baseline then
        baseline = ram:read_u8(0x8d98)
        up:set_value(0)
        print(string.format("%d COUNT %d %04X", frame, baseline, ram:read_u16(0x8822)))
        if baseline == 0 then machine:exit() end
    end
    if frame == 7600 then machine:exit() end
end)
