#!/usr/bin/env python3
"""Export captured arcade backgrounds as editable Tiled layers and previews."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET
from PIL import Image, ImageChops

ROOT=Path(__file__).resolve().parents[1]
SCREENS={'attract-thanks':360,'attract-title':1560,'attract-curtain':1920,
         'attract-demo':3000,'gameplay-start':5160,'gameplay':5520,'player-ready':6840,
         'credit-start':4805}

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--capture-dir',type=Path,default=ROOT/'build/capture')
    ap.add_argument('--screens-json',type=Path,
                    help='JSON object mapping Tiled screen names to exact capture frames')
    ap.add_argument('--out',type=Path,default=ROOT/'assets/arcade/screens')
    ap.add_argument('--append-manifest',action='store_true',
                    help='Merge exported screens into the existing screen manifest')
    args=ap.parse_args()
    capture=args.capture_dir.resolve(); out=args.out.resolve(); out.mkdir(parents=True,exist_ok=True)
    screens=SCREENS
    if args.screens_json:
        screens=json.loads(args.screens_json.read_text())
        if not isinstance(screens,dict) or not screens:
            raise ValueError('--screens-json must contain a non-empty JSON object')
        screens={str(name):int(frame) for name,frame in screens.items()}
    ram=(capture/'ram.bin').read_bytes()
    sheet=Image.open(ROOT/'assets/arcade/chars_all_colors.png')
    sprites=Image.open(ROOT/'assets/arcade/sprites_all_colors.png')
    latches=[0]*8; positions=[0]*16; states={}
    events={}
    for line in (capture/'events.tsv').read_text().splitlines():
        m=re.match(r'(\d+)\t([LP]) ([0-9A-F]+) ([0-9A-F]+)',line)
        if m: events.setdefault(int(m[1]),[]).append((m[2],int(m[3],16),int(m[4],16)))
    for frame in range(1,len(ram)//4096+1):
        for kind,addr,value in events.get(frame,[]):
            if kind=='L': latches[addr-0x9040]=value&1
            else: positions[addr-0x9020]=value
        if frame in screens.values(): states[frame]=(latches[:],positions[:])
    summaries=[]
    capture_manifest_bytes=(capture/'manifest.json').read_bytes() if (capture/'manifest.json').exists() else b''
    capture_manifest=json.loads(capture_manifest_bytes) if capture_manifest_bytes else {}
    capture_provenance=json.dumps({k:v for k,v in capture_manifest.items() if k!='command'},
                                  sort_keys=True,separators=(',',':')).encode()
    capture_provenance_sha256=hashlib.sha256(capture_provenance).hexdigest() if capture_manifest else ''
    for name,frame in screens.items():
        if not 1<=frame<=len(ram)//4096:raise ValueError(f'{name}: capture frame {frame} is unavailable')
        if not (capture/f'frame-{frame:05d}.bgra').exists():
            raise FileNotFoundError(f'{name}: missing exact video capture {capture}/frame-{frame:05d}.bgra')
        data=ram[(frame-1)*4096:frame*4096]; latch,pos=states[frame]
        gids=[]; preview=Image.new('RGB',(224,288))
        # The driver's 36x28 tilemap is rotated clockwise into 28x36.
        for y in range(36):
            for x in range(28):
                col,row=y,27-x
                rr=row+2; cc=col-2
                offset=rr+((cc&31)<<5) if cc&32 else cc+(rr<<5)
                code=data[offset]+256*latch[7]
                attr=(data[1024+offset]&31)+32*latch[6]+64*latch[2]
                gid=attr*512+code+1; gids.append(gid)
                i=gid-1
                preview.paste(sheet.crop(((i%128)*8,(i//128)*8,(i%128)*8+8,(i//128)*8+8)),(x*8,y*8))
        if latch[3]:
            raise RuntimeError('Flipped cabinet capture requires explicit map flipping')
        preview.save(out/f'{name}-background.png')
        reference_bytes=(capture/f'frame-{frame:05d}.bgra').read_bytes()
        reference_sha256=hashlib.sha256(reference_bytes).hexdigest()
        ref=Image.frombytes('RGBA',(224,288),reference_bytes,'raw','BGRA').convert('RGB')
        ref.save(out/f'{name}-reference.png')
        mapel=ET.Element('map',version='1.10',tiledversion='1.10.2',orientation='orthogonal',renderorder='right-down',
                         width='28',height='36',tilewidth='8',tileheight='8',infinite='0')
        props=ET.SubElement(mapel,'properties')
        for key,value in [('driver','pengo'),('capture_frame',str(frame)),('frame_rate','2000/33 Hz'),
                          ('capture_input_plan',capture_manifest.get('input_plan','unspecified')),
                          ('capture_difficulty',capture_manifest.get('difficulty','unspecified')),
                          ('capture_lives',str(capture_manifest.get('lives','unspecified'))),
                          ('capture_rack_test',str(capture_manifest.get('rack_test','unspecified')).lower()),
                          ('capture_forced_score_tens',str(capture_manifest.get('forced_score_tens') or 'none')),
                          ('capture_rom_sha256',capture_manifest.get('rom_sha256','')),
                          ('capture_provenance_sha256',capture_provenance_sha256),
                          ('capture_reference_sha256',reference_sha256),
                          ('layer_contract','Editable background tiles and sprite objects; hidden MAME reference')]:
            ET.SubElement(props,'property',name=key,value=value)
        ET.SubElement(mapel,'tileset',firstgid='1',source='chars.tsx')
        ET.SubElement(mapel,'tileset',firstgid='65537',source='sprites.tsx')
        layer=ET.SubElement(mapel,'layer',id='1',name='Arcade background',width='28',height='36')
        ET.SubElement(layer,'data',encoding='csv').text='\n'+',\n'.join(','.join(map(str,gids[y*28:(y+1)*28])) for y in range(36))+'\n'
        actors=ET.SubElement(mapel,'objectgroup',id='2',name='Arcade sprites',draworder='index')
        composed=preview.copy()
        for off in [14,12,10,8,6,4,2,0]:
            packed=data[0xff0+off]
            code=(packed>>2)+64*latch[7]
            attr=(data[0xff1+off]&31)+32*latch[6]+64*latch[2]
            sx=272-pos[off+1]; sy=pos[off]-31
            x,y=224-sy-16,sx
            index=attr*128+code
            cell=sprites.crop(((index%64)*16,(index//64)*16,(index%64)*16+16,(index//64)*16+16))
            gid=65537+index
            if packed&2: cell=cell.transpose(Image.FLIP_LEFT_RIGHT);gid|=0x80000000
            if packed&1: cell=cell.transpose(Image.FLIP_TOP_BOTTOM);gid|=0x40000000
            for yy in [y,y-256]:
                if yy+16<=16 or yy>=272 or x+16<=0 or x>=224: continue
                obj=ET.SubElement(actors,'object',id=str(off+3+(100 if yy!=y else 0)),name=f'sprite-{off//2}',gid=str(gid),x=str(x),y=str(yy+16),width='16',height='16')
                objprops=ET.SubElement(obj,'properties')
                for key,value in [('hardware_slot',str(off//2)),('sprite_code',str(code)),
                                  ('palette_attribute',str(attr)),('register_x',str(pos[off+1])),
                                  ('register_y',str(pos[off]))]:
                    ET.SubElement(objprops,'property',name=key,value=value)
                crop=cell.copy()
                for cy in range(16):
                    if not 16<=yy+cy<272:
                        for cx in range(16): crop.putpixel((cx,cy),(0,0,0,0))
                composed.paste(crop,(x,yy),crop)
        composed.save(out/f'{name}-composed.png')
        # Keep the complete arcade frame as a toggleable reference overlay.
        overlay=ET.SubElement(mapel,'imagelayer',id='3',name='MAME reference including sprites',visible='0')
        ET.SubElement(overlay,'image',source=f'../assets/arcade/screens/{name}-reference.png',width='224',height='288')
        ET.ElementTree(mapel).write(ROOT/f'tiled/{name}.tmx',encoding='UTF-8',xml_declaration=True)
        # Non-actor title text provides an independent orientation/palette check.
        a=preview.crop((0,0,224,16)); b=ref.crop((0,0,224,16))
        diff=ImageChops.difference(a,b)
        top_errors=sum(p!=(0,0,0) for p in diff.getdata())
        full_errors=sum(p!=(0,0,0) for p in ImageChops.difference(composed,ref).getdata())
        summaries.append(dict(name=name,frame=frame,tile_count=len(gids),top_hud_mismatched_pixels=top_errors,
                              composed_mismatched_pixels=full_errors,latches=latch,
                              capture_input_plan=capture_manifest.get('input_plan','unspecified'),
                              capture_difficulty=capture_manifest.get('difficulty','unspecified'),
                              capture_lives=capture_manifest.get('lives','unspecified'),
                              capture_rack_test=capture_manifest.get('rack_test',False),
                              capture_forced_score_tens=capture_manifest.get('forced_score_tens'),
                              capture_rom_sha256=capture_manifest.get('rom_sha256'),
                              capture_provenance_sha256=capture_provenance_sha256,
                              capture_reference_sha256=reference_sha256))
    manifest_path=out/'manifest.json'
    if args.append_manifest and manifest_path.exists():
        existing=json.loads(manifest_path.read_text())
        names={s['name'] for s in summaries}
        summaries=[s for s in existing if s['name'] not in names]+summaries
    manifest_path.write_text(json.dumps(summaries,indent=2)+'\n')
    print(json.dumps(summaries,indent=2))

if __name__=='__main__': main()
