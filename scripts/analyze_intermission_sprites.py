#!/usr/bin/env python3
"""Summarize visible intermission sprite changes from a retained MAME RAM trace."""
import argparse
import json
from pathlib import Path
import re
from PIL import Image

ROOT=Path(__file__).resolve().parents[1]
ACTS={
    'act-2':(1800,2760), 'act-4':(3240,4320), 'act-6':(4680,5760),
    'act-8':(6360,7440), 'act-10':(7680,8520), 'act-12':(8880,9840),
    'act-14':(10200,11160), 'act-16':(11520,12360),
}

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--capture-dir',type=Path,default=ROOT/'build/intermission-probe')
    ap.add_argument('--out',type=Path,default=ROOT/'build/intermission-probe/intermission-actors.json')
    args=ap.parse_args(); capture=args.capture_dir.resolve()
    ram=(capture/'ram.bin').read_bytes()
    if len(ram)%4096:raise ValueError('RAM trace is not a whole number of frames')
    frames=len(ram)//4096
    atlas=Image.open(ROOT/'assets/arcade/sprites_all_colors.png').convert('RGBA')
    latches=[0]*8;positions=[0]*16;events={}
    for line in (capture/'events.tsv').read_text().splitlines():
        m=re.match(r'(\d+)\t([LP]) ([0-9A-F]+) ([0-9A-F]+)',line)
        if m:events.setdefault(int(m[1]),[]).append((m[2],int(m[3],16),int(m[4],16)))

    def visible_sprites(data):
        actors=[]
        for off in [14,12,10,8,6,4,2,0]:
            packed=data[0xff0+off]
            code=(packed>>2)+64*latches[7]
            attr=(data[0xff1+off]&31)+32*latches[6]+64*latches[2]
            sx=272-positions[off+1]; sy=positions[off]-31
            x,y=224-sy-16,sx
            index=attr*128+code
            cell=atlas.crop(((index%64)*16,(index//64)*16,(index%64)*16+16,(index//64)*16+16))
            bbox=cell.getbbox()
            if bbox is None or y<100 or y>=272 or x+16<=0 or x>=224:continue
            if bbox[1]+y>=272 or bbox[3]+y<=16:continue
            actors.append(dict(slot=off//2,code=code,palette=attr,x=x,y=y,
                               flip_x=bool(packed&2),flip_y=bool(packed&1)))
        return actors

    actor_states={}
    for frame in range(1,frames+1):
        for kind,addr,value in events.get(frame,[]):
            if kind=='L':latches[addr-0x9040]=value&1
            else:positions[addr-0x9020]=value
        actor_states[frame]=visible_sprites(ram[(frame-1)*4096:frame*4096])

    result={'frame_rate':'2000/33 Hz','capture_rom_sha256':json.loads((capture/'manifest.json').read_text()).get('rom_sha256'),
            'source_capture_manifest_sha256':__import__('hashlib').sha256((capture/'manifest.json').read_bytes()).hexdigest(),
            'actor_vertical_filter_pixels':[100,271],'acts':{}}
    for name,(start,end) in ACTS.items():
        if end>frames:continue
        chorus=int(name.split('-')[1])<=8
        changes=[];previous={};first_actor=None;last_actor=None;tracks={}
        for frame in range(start,end+1):
            scene=[a for a in actor_states[frame] if
                   ((chorus and 3<=a['palette']<=8 and a['y']==168) or
                    (not chorus and a['palette'] in (9,11,16) and a['y']>=152))]
            current={a['slot']:a for a in scene}
            if current:
                first_actor=frame if first_actor is None else first_actor
                last_actor=frame
            delta=[]
            for slot in sorted(set(previous)|set(current)):
                if previous.get(slot)!=current.get(slot):
                    delta.append(current.get(slot,dict(slot=slot,visible=False)))
                    if slot in current:
                        actor=current[slot];track=tracks.setdefault(slot,dict(palette=actor['palette'],positions=[],sprite_frames=[]))
                        if not track['positions'] or track['positions'][-1][1:]!=[actor['x'],actor['y']]:
                            track['positions'].append([frame,actor['x'],actor['y']])
                        if not track['sprite_frames'] or track['sprite_frames'][-1][1]!=actor['code']:
                            track['sprite_frames'].append([frame,actor['code']])
            if delta:changes.append(dict(frame=frame,actors=delta))
            previous=current
        duration=(last_actor-first_actor+1) if first_actor else 0
        result['acts'][name]=dict(window_frames=[start,end],visible_actor_frames=[first_actor,last_actor] if first_actor else None,
                                  visible_duration_frames=duration,
                                  visible_duration_seconds=round(duration*33/2000,3),
                                  state_changes=changes,actor_tracks=tracks)
    args.out.parent.mkdir(parents=True,exist_ok=True)
    args.out.write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({name:{'window_frames':v['window_frames'],'visible_actor_frames':v['visible_actor_frames'],
                           'visible_duration_frames':v['visible_duration_frames'],
                           'visible_duration_seconds':v['visible_duration_seconds'],
                           'sprite_state_changes':len(v['state_changes'])} for name,v in result['acts'].items()},indent=2))

if __name__=='__main__':main()
