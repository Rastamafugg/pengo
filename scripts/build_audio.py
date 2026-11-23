#!/usr/bin/env python3
"""Translate Namco cue captures into the LadyBug GMC command ABI and WAVs."""
from array import array
import argparse
import hashlib
import gzip
import json
import math
from pathlib import Path
import re
import wave
import shutil
from ladybug_tester_font import FONT, fcb

ROOT=Path(__file__).resolve().parents[1]
KEYS='0123456789ABCDEFGHIJKLMNO'

def voices(reg):
    result=[]
    for ch in range(3):
        frequency=(reg[16] if ch==0 else 0)+sum(reg[17+5*ch+i]<<(4+4*i) for i in range(4))
        result.append((frequency*96000/(32768*32),reg[21+5*ch],reg[5+5*ch]&7))
    return result

def translate(state):
    result=[]
    for freq,vol,w in state:
        period=max(1,min(1023,round(4_000_000/(32*freq)))) if freq else 1
        att=min(15,max(0,round(-10*math.log10(vol/15)))) if vol and freq else 15
        result.append((period,att))
    return result

def wav(path, states, waves, square=False):
    rate=24000; pcm=array('h'); phase=[0.0]*3
    hz=60 if square else 2000/33
    for frame,state in enumerate(states):
        n=int((frame+1)*rate/hz)-int(frame*rate/hz)
        if square:
            pairs=translate(state)
            state=[(4_000_000/(32*p),0 if a==15 else 15*10**(-a/10),0) for p,a in pairs]
        for _ in range(n):
            sample=0
            for ch,(freq,vol,table) in enumerate(state):
                v=(7.5 if phase[ch]<0.5 else -7.5) if square else waves[table][int(phase[ch]*32)]-7.5
                sample+=v*vol
                phase[ch]=(phase[ch]+freq/rate)%1
            pcm.append(round(sample*75))
    with wave.open(str(path),'wb') as w:
        w.setnchannels(1);w.setsampwidth(2);w.setframerate(rate);w.writeframes(pcm.tobytes())

def main():
    ap=argparse.ArgumentParser()
    capture_mode=ap.add_mutually_exclusive_group()
    capture_mode.add_argument('--retained-capture',action='store_true',help='Build from the versioned compressed trace (default)')
    capture_mode.add_argument('--refresh-capture',action='store_true',help='Replace the versioned trace with the new capture in build/cues')
    args=ap.parse_args()
    capture=ROOT/'build/cues'; out=ROOT/'assets/arcade/audio';out.mkdir(parents=True,exist_ok=True)
    sources=out/'source'; sources.mkdir(exist_ok=True)
    if args.refresh_capture:
        raw=(capture/'events.tsv').read_bytes()
        (sources/'events.tsv.gz').write_bytes(gzip.compress(raw,mtime=0))
        shutil.copyfile(capture/'selectors.json',sources/'selectors.json')
        shutil.copyfile(capture/'capture.lua',sources/'capture.lua')
        shutil.copyfile(capture/'mame.log',sources/'mame.log')
    else: raw=gzip.decompress((sources/'events.tsv.gz').read_bytes())
    cues=json.loads((sources/'selectors.json').read_text());waves=json.loads((ROOT/'assets/arcade/waveforms.json').read_text())
    events={};bounds={}
    for line in raw.decode().splitlines():
        m=re.match(r'(\d+)\tS ([0-9A-F]+) ([0-9A-F]+)',line)
        if m:events.setdefault(int(m[1]),[]).append((int(m[2],16)-0x9000,int(m[3],16)&15))
        m=re.match(r'(\d+)\t(BEGIN|END) (\d+)(?: ([\w-]+))?',line)
        if m:bounds.setdefault(int(m[3]),{})[m[2].lower()]=(int(m[1]),m[4])
    payloads=[]
    for c in cues:
        b=bounds[c['id']];start=b['begin'][0];end,status=b['end'];reg=[0]*32;states=[]
        for frame in range(start+1,end+1):
            for r,v in events.get(frame,[]):reg[r]=v
            states.append(voices(reg))
        loop_period=None
        if status=='capped':
            # Prove repetition from exact frequency, volume and waveform
            # states for at least three complete periods, not an arbitrary cut.
            for period in range(1,len(states)//3+1):
                if states[-period:]!=states[-2*period:-period] or states[-period:]!=states[-3*period:-2*period]:continue
                if all(state==states[i%period] for i,state in enumerate(states)):
                    loop_period=period;states=states[:period];status='verified-output-loop';break
            if loop_period is None:raise RuntimeError(f'Unresolved capture cap: {c["label"]}')
        pairs=[translate(s) for s in states]
        payload=[];old=None;wait=0
        def emit_wait():
            nonlocal wait
            while wait: n=min(255,wait);payload.extend([2,n]);wait-=n
        for p in pairs:
            if p!=old:
                emit_wait()
                for ch,(period,att) in enumerate(p):
                    if old is None or p[ch]!=old[ch]:payload.extend([0x10+ch,period&255,period>>8,att])
                old=p
            wait+=1
        emit_wait();payload.append(0);payloads.append(payload)
        c.update(capture_start_frame=start,capture_end_frame=end,capture_status=status,
                 captured_ticks=end-start,loop_period_ticks=loop_period,
                 duration_ticks=len(states),command_bytes_length=len(payload),command_sha256=hashlib.sha256(bytes(payload)).hexdigest(),
                 pitch_clamped_voice_ticks=sum(1 for s in states for f,v,w in s if v and f and not 1<=4_000_000/(32*f)<=1023),
                 sounded=any(v for s in states for f,v,w in s))
        wav(out/f"{c['id']:02d}-{c['label']}-namco.wav",states,waves)
        wav(out/f"{c['id']:02d}-{c['label']}-gmc.wav",states,waves,True)
    manifest=dict(schema='pengo-gmc-cues-v1',cue_count=len(cues),cues=cues,
                  command_abi='LadyBug: 00 end; 02 ticks; 10..12 period_lo period_hi attenuation',
                  descriptor_abi='8 bytes; stream pointer big endian at +4; standalone tester flags only',
                  conversion='Three Namco voices to three 4 MHz SN76489 square-wave voices. Frame states sampled at 2000/33 Hz, replayed at 60 Hz. 2 dB attenuation, clipped 10-bit periods.',
                  coverage='All 25 defined selector entries including silence. Completion/loop/cap status is recorded per cue. Semantic event names not verified.',
                  capture_sha256=hashlib.sha256(raw).hexdigest())
    (out/'gmc-runtime-cues.json').write_text(json.dumps(manifest,indent=2)+'\n')
    # Independent banks: the proven tester can see only $C000-$DFFF on GMC.
    # Split by selector family so every stream and font stays in that window.
    groups=[('music',[c for c in cues if c['group']=='music' and c['selector']<7])]
    groups += [(f'music-{i:02d}',[cues[i]]) for i in [7,8,9]]
    groups += [(g,[c for c in cues if c['group']==g]) for g in ['effect-a','effect-b']]
    for group,subset in groups:
        target=ROOT/'build/audio'/group;target.mkdir(parents=True,exist_ok=True)
        data=['; Generated GMC streams; same command ABI as LadyBug.','gmc_cue_descriptors']
        for i,c in enumerate(subset):data+=['        fcb $B3,$A0,$E0,$1F',f'        fdb gmc_cue_stream_{i:02d}','        fcb $07,$00']
        for i,c in enumerate(subset):
            data+=[f'gmc_cue_stream_{i:02d}']
            p=payloads[c['id']]
            data += [fcb(p[n:n+16]) for n in range(0,len(p),16)]
        (target/'gmc_sound_data.inc').write_text('\n'.join(data)+'\n')
        saved=out/'gmc'/group;saved.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(target/'gmc_sound_data.inc',saved/'gmc_sound_data.inc')
        assets=[f'TESTER_CUE_COUNT equ {len(subset)}','tester_cue_names']
        for i,c in enumerate(subset):assets += [f'tester_cue_name_{i:02d}',f'        fcc "{KEYS[i]} {c["label"].upper()}"','        fcb 0']
        assets+=['tester_cue_meta_ptrs']+[f'        fdb tester_cue_name_{i:02d}' for i in range(len(subset))]+['tester_glyphs']
        for code in range(32,128):
            rows=FONT.get(chr(code),'00000,00000,00000,00000,00000,00000,00000').split(',')
            assets.append(fcb([int(row,2)<<3 for row in rows]+[0]))
        (target/'audio-tester-assets.inc').write_text('\n'.join(assets)+'\n')
        (target/'menu.inc').write_text('\n'.join(sum(([f'        ldx #tester_cue_name_{i:02d}','        lda #1',f'        ldb #{2+i}', '        jsr draw_text'] for i in range(len(subset))),[]))+'\n')
        (target/'keymap.inc').write_text('\n'.join(f'        fcb {i%8},${(16 if i<8 else 32):02X},{i}' for i in range(len(subset)))+'\n        fcb 7,$08,$FE\n')
        cids=[c['id'] for c in subset]; (target/'cue-ids.json').write_text(json.dumps(cids)+'\n')
    (ROOT/'build/audio/libraries.json').write_text(json.dumps([g for g,s in groups])+'\n')
    print('Converted 25 ROM selectors into six GMC tester libraries')

if __name__=='__main__':main()
