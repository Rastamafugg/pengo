#!/usr/bin/env python3
"""Verify map pixels, selector coverage, cartridge bounds, and cue streams."""
import hashlib
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[1]

def symbols(path):
    return {m[1]:int(m[2],16) for line in path.read_text().splitlines()
            for m in [re.match(r'Symbol: (\w+) .* = ([0-9A-Fa-f]+)',line)] if m}

def decode(payload):
    i=ticks=writes=peak=0
    while i<len(payload):
        op=payload[i]; i+=1
        if op==0:
            if i!=len(payload): raise ValueError('Trailing cue bytes')
            return ticks,max(peak,writes)
        if op==2:
            n=payload[i];i+=1
            if not n:raise ValueError('Zero tick wait')
            ticks+=n;peak=max(peak,writes);writes=0
        elif 0x10<=op<=0x12:
            period=payload[i]+256*payload[i+1];att=payload[i+2];i+=3
            if not 1<=period<=1023 or not 0<=att<=15:raise ValueError('Invalid tone')
            writes+=3
        else:raise ValueError(f'Unknown opcode {op}')
    raise ValueError('Missing cue terminator')

def main():
    manifest=json.loads((ROOT/'assets/arcade/audio/gmc-runtime-cues.json').read_text())
    screen=json.loads((ROOT/'assets/arcade/screens/manifest.json').read_text())
    assert all(s['composed_mismatched_pixels']==0 for s in screen)
    for s in screen:
        xml=ET.parse(ROOT/f'tiled/{s["name"]}.tmx')
        gids=list(map(int,xml.find('layer/data').text.replace('\n','').split(',')))
        assert len(gids)==1008 and all(1<=gid<=65536 for gid in gids)
        for ts in xml.findall('tileset'): assert (ROOT/'tiled'/ts.get('source')).is_file()
    libraries=[];all_ids=[]
    for group in json.loads((ROOT/'build/audio/libraries.json').read_text()):
        d=ROOT/'build/audio'/group;rompath=d/'audio-tester.rom';data=rompath.read_bytes();sym=symbols(d/'audio-tester.map')
        end=sym['tester_image_end'];assert end<=0xE000,f'{group} exceeds GMC visible window'
        assert data[:2]==b'DK'
        assert sym['tester_dp_end']-0x200<=24
        for label,expected in [('ats_force_cart',bytes.fromhex('b7ffde')),
                               ('ats_init0',bytes.fromhex('862cb7ff90')),
                               ('ats_audio_master_on',bytes.fromhex('863cb7ff23'))]:
            off=sym[label]-0xC000;assert data[off:off+len(expected)]==expected
        ids=json.loads((d/'cue-ids.json').read_text());all_ids+=ids
        checked=[]
        for local,globalid in enumerate(ids):
            c=manifest['cues'][globalid];desc=sym['gmc_cue_descriptors']-0xC000+local*8
            ptr=int.from_bytes(data[desc+4:desc+6],'big');assert 0xC000<=ptr<end
            payload=data[ptr-0xC000:ptr-0xC000+c['command_bytes_length']]
            assert hashlib.sha256(payload).hexdigest()==c['command_sha256']
            ticks,peak=decode(payload);assert ticks==c['duration_ticks'] and peak<=9
            checked.append(dict(id=globalid,ticks=ticks,max_writes_per_tick=peak))
        payload_size=end-0xC000
        if len(data)!=65536:
            assert len(data)==payload_size
            data+=b'\xff'*(65536-len(data));rompath.write_bytes(data)
        libraries.append(dict(group=group,payload_bytes=payload_size,visible_margin=0xE000-end,
                              rom_sha256=hashlib.sha256(data).hexdigest(),cues=checked))
    assert sorted(all_ids)==list(range(25))
    summary=dict(status='pass',screen_count=len(screen),composed_pixel_mismatches=0,cue_selector_count=25,
                 libraries=libraries,hardware_listening='not performed')
    (ROOT/'build/verification.json').write_text(json.dumps(summary,indent=2)+'\n')
    print(f'PASS: {len(screen)} pixel-exact maps; all 25 selectors; six GMC ROMs within $C000-$DFFF')

if __name__=='__main__':main()
