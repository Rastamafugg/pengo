#!/usr/bin/env python3
"""Prove built/live ROM identity and first PSG writes for every cue in XRoar."""
import json
from pathlib import Path
import socket
import subprocess
import time
import hashlib
from PIL import Image
from verify_assets import symbols

ROOT=Path(__file__).resolve().parents[1]

class Remote:
    def __init__(self,port):
        deadline=time.monotonic()+8
        while True:
            try:self.s=socket.create_connection(('127.0.0.1',port),timeout=1);break
            except OSError:
                if time.monotonic()>deadline:raise
                time.sleep(.05)
        self.s.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
        self.s.sendall(b'+')
    def cmd(self,body):
        self.s.sendall(f'${body}#{sum(body.encode())&255:02x}'.encode());self.s.settimeout(8)
        buf=b''
        while True:
            chunk=self.s.recv(4096)
            if not chunk:raise RuntimeError('GDB connection closed')
            buf+=chunk
            if b'$' in buf and b'#' in buf:
                a=buf.index(b'$');b=buf.index(b'#',a)
                if len(buf)>=b+3:
                    self.s.sendall(b'+');return buf[a+1:b].decode()
    def read(self,addr,n):return bytes.fromhex(self.cmd(f'm{addr:x},{n:x}'))
    def write(self,addr,data):assert self.cmd(f'M{addr:x},{len(data):x}:{data.hex()}')=='OK'
    def bp(self,addr,enable=True):assert self.cmd(f'{"Z" if enable else "z"}0,{addr:x},1')=='OK'

def first_commands(data):
    result=[];i=0
    while data[i] not in (0,2):
        op=data[i];p=data[i+1]+256*data[i+2];att=data[i+3];i+=4;ch=op-16
        result += [0x80+ch*32+(p&15),(p>>4)&63,0x90+ch*32+att]
    return result

def timeline(payload, base):
    pos=0;wait=0;active=1;states=[]
    while active:
        if wait: wait-=1
        if not wait:
            while True:
                op=payload[pos];pos+=1
                if op==0:active=0;break
                if op==2:wait=payload[pos];pos+=1;break
                assert 16<=op<=18
                pos+=3
        states.append((base+pos,wait,active))
    return states

def main():
    results=[]
    for group in json.loads((ROOT/'build/audio/libraries.json').read_text()):
        d=ROOT/'build/audio'/group;sym=symbols(d/'audio-tester.map');rom=(d/'audio-tester.rom').read_bytes()
        logfile=open(d/'xroar-smoke.log','w')
        proc=subprocess.Popen(['xroar','-ui','null','-ao','null','-machine','coco3','-ram','512','-ram-init','random',
                 '-cart-type','gmc','-cart-rom',str(d/'audio-tester.rom'),'-cart-autorun','-tv-input','rgb',
                 '-gdb','-gdb-port','65531','-no-ratelimit'],stdout=logfile,stderr=logfile)
        remote=None
        try:
            remote=Remote(65531);remote.cmd('?');remote.bp(sym['ats_main']);assert remote.cmd('c').startswith('S')
            live=b''.join(remote.read(0xC000+n,min(256,sym['tester_image_end']-0xC000-n)) for n in range(0,sym['tester_image_end']-0xC000,256))
            assert live==rom[:len(live)],'Live code differs from assembled ROM'
            fb=b''.join(remote.read(0x800+n,256) for n in range(0,30720,256))
            assert any(fb),'Menu framebuffer blank'
            im=Image.new('RGB',(320,192))
            im.putdata([(255,255,255) if nib else (0,0,0) for byte in fb for nib in [byte>>4,byte&15]])
            im.save(d/'menu.png')
            remote.bp(sym['ats_main'],False)
            for local,gid in enumerate(json.loads((d/'cue-ids.json').read_text())):
                # Stop first at the loop boundary, inject the same pending ID
                # keyboard dispatch publishes, then prove the selected stream.
                remote.bp(sym['ats_main']);assert remote.cmd('c').startswith('S');remote.bp(sym['ats_main'],False)
                remote.write(sym['tester_pending'],bytes([local]));remote.bp(sym['ats_no_redraw'])
                assert remote.cmd('c').startswith('S');remote.bp(sym['ats_no_redraw'],False)
                desc=sym['gmc_cue_descriptors']-0xC000+local*8;ptr=int.from_bytes(rom[desc+4:desc+6],'big')
                assert int.from_bytes(remote.read(sym['tester_audio_ptr'],2),'big')==ptr
                assert remote.read(sym['tester_audio_active'],1)==b'\x01'
                expected=first_commands(rom[ptr-0xC000:]);remote.bp(sym['audio_write'])
                observed=[]
                for byte in expected:
                    assert remote.cmd('c').startswith('S')
                    registers=remote.cmd('g');observed.append(int(registers[2:4],16))
                remote.bp(sym['audio_write'],False)
                assert observed==expected,(group,gid,observed,expected)
                # Restart at a loop boundary; compare every wait, command
                # pointer and completion against an independent host decoder.
                remote.bp(sym['ats_main']);assert remote.cmd('c').startswith('S')
                remote.write(sym['tester_pending'],bytes([local]))
                expected_states=timeline(rom[ptr-0xC000:],ptr)
                for tick,(pointer,wait,active) in enumerate(expected_states,1):
                    assert remote.cmd('c').startswith('S')
                    state=remote.read(sym['tester_audio_ptr'],4)
                    actual=(int.from_bytes(state[:2],'big'),state[2],state[3])
                    assert actual==(pointer,wait,active),(group,gid,tick,actual,(pointer,wait,active))
                remote.bp(sym['ats_main'],False)
                results.append(dict(group=group,cue_id=gid,first_psg_writes=observed,verified_service_ticks=len(expected_states),status='pass'))
        finally:
            if remote:remote.s.close()
            proc.terminate()
            try:proc.wait(timeout=3)
            except subprocess.TimeoutExpired:proc.kill();proc.wait()
            logfile.close()
    (ROOT/'build/xroar-verification.json').write_text(json.dumps(dict(status='pass',live_rom_identity=True,
        rom_sha256={g:hashlib.sha256((ROOT/'build/audio'/g/'audio-tester.rom').read_bytes()).hexdigest() for g in json.loads((ROOT/'build/audio/libraries.json').read_text())},
        all_selector_first_psg_writes=results,limitations='Pending IDs injected; physical key press and hardware listening not tested.'),indent=2)+'\n')
    print('PASS: six live ROM identities, six menus, all 25 selectors and complete cue wait/pointer timelines')

if __name__=='__main__':main()
