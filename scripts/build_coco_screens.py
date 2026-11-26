#!/usr/bin/env python3
"""Adapt editable arcade maps to 320x225 CoCo RGB layouts, using existing art.

Tiled content is 40x28 8-pixel cells (224 lines); hardware scanline 225 is black.
Arcade maps remain immutable. Tile rotation uses Tiled's diagonal/horizontal flags.
"""
from collections import Counter
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import sys
import xml.etree.ElementTree as ET
from PIL import Image, ImageDraw

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'assets/coco/screens'
H,V,D=0x80000000,0x40000000,0x20000000
BASE_MASK=0x0fffffff
NAMES=['attract-menu','attract-thanks','attract-title','attract-curtain','attract-demo','gameplay-start','gameplay','player-ready',
       'credit-start','highscore-entry',*[f'intermission-act-{act}' for act in (2,4,6,8,10,12,14,16)]]
INTERMISSION_NAMES={f'intermission-act-{act}' for act in (2,4,6,8,10,12,14,16)}
CREDIT_ROWS=[(row,row) for row in range(28)]
HIGHSCORE_ROWS=[(4,2),(6,4),(8,6),(13,9),(16,12),(19,15),(22,18),(25,21),(28,24)]
INTERMISSION_ROWS=[(0,0),(1,1),(2,2),(5,4),(8,6),(10,8),(12,10),(14,12),(16,14),(18,16),
                   (19,18),(20,19),(21,20),(22,21),(35,27)]

def source(name):
    source_name='attract-title' if name=='attract-menu' else name
    root=ET.parse(ROOT/f'tiled/{source_name}.tmx').getroot()
    flat=[int(x) for x in root.find('layer/data').text.replace('\n','').split(',')]
    return [flat[y*28:(y+1)*28] for y in range(36)], [dict(o.attrib) for o in root.findall('objectgroup/object')]

def coco_rgb(rgb):
    return tuple(min(255,round(v/85)*85) for v in rgb)

def gime_code(rgb):
    r,g,b=(v//85 for v in rgb)
    return ((r>>1)<<5)|((g>>1)<<4)|((b>>1)<<3)|((r&1)<<2)|((g&1)<<1)|(b&1)

def atlas():
    lut=[min(255,round(v/85)*85) for v in range(256)]
    for name in ['chars','sprites']:
        im=Image.open(ROOT/f'assets/arcade/{name}_all_colors.png')
        channels=list(im.split())
        for i in range(3):channels[i]=channels[i].point(lut)
        im=Image.merge(im.mode,channels)
        im.save(ROOT/f'assets/coco/{name}_all_colors.png')
        ts=ET.parse(ROOT/f'tiled/{name}.tsx').getroot()
        ts.set('name',f'coco-pengo-{name}')
        ts.find('image').set('source',f'../assets/coco/{name}_all_colors.png')
        ET.ElementTree(ts).write(ROOT/f'tiled/coco-{name}.tsx',encoding='UTF-8',xml_declaration=True)

@lru_cache(maxsize=None)
def tile(gid):
    if not gid:return Image.new('RGBA',(8,8))
    base=gid&BASE_MASK
    if base<65537:
        sheet=CHAR_ATLAS;size=8;cols=128;index=base-1
    elif base<=81920:
        sheet=SPRITE_ATLAS;size=16;cols=64;index=base-65537
    else:
        sheet=AURORA_ATLAS;size=8;cols=16;index=base-81921
    cell=sheet.crop(((index%cols)*size,(index//cols)*size,(index%cols+1)*size,(index//cols+1)*size)).convert('RGBA')
    if gid&D:cell=cell.transpose(Image.TRANSPOSE)
    if gid&H:cell=cell.transpose(Image.FLIP_LEFT_RIGHT)
    if gid&V:cell=cell.transpose(Image.FLIP_TOP_BOTTOM)
    return cell

def render(layers,actors):
    im=Image.new('RGB',(320,225))
    for name,grid in layers:
        for y,row in enumerate(grid):
            for x,gid in enumerate(row):
                if gid:
                    cell=tile(gid);im.paste(cell,(x*8,y*8),cell)
    for obj in actors:
        cell=tile(int(obj['gid']));im.paste(cell,(int(obj['x']),int(obj['y'])-16),cell)
    return im

def empty():return [[0]*40 for _ in range(28)]

def copy_rect(dst,src,sx,sy,w,h,dx,dy):
    assert 0<=dx and 0<=dy and dx+w<=40 and dy+h<=28
    for y in range(h):
        for x in range(w):dst[dy+y][dx+x]=src[sy+y][sx+x]

def actor(obj,x,y):
    result=dict(obj);result['x']=str(x);result['y']=str(y+16)
    return result

def maze(src,objects):
    board=empty();hud=empty()
    for y in range(32):
        for x in range(28):board[x][32-y]=src[y+3][x]|H|D
    # Board starts at x=8. Panel is x=264..319, separated by 8 black pixels.
    for sx,sy,w,h,dx,dy in [
        (1,0,2,1,33,2),(3,0,6,1,33,3),
        (10,0,2,1,33,6),(13,0,5,1,33,7),
        (19,0,2,1,33,10),(21,0,6,1,33,11),
        (0,1,4,2,33,16),
        (1,35,5,1,33,24),(7,35,2,1,38,24),
        (17,35,6,1,33,26),(24,35,4,1,33,27)]:
        copy_rect(hud,src,sx,sy,w,h,dx,dy)
    # Stabilize labels for an authored layout; the source capture can catch
    # the active-player label in its invisible blink phase.
    for text,y in [('1P',2),('HI',6),('2P',10)]:
        for x,ch in enumerate(text):hud[y][33+x]=17*512+ord(ch)+1
    # Labels use the same ASCII character tiles as arcade score text.
    for text,y in [('LIVES',14),('BEES',20)]:
        for x,ch in enumerate(text):hud[y][33+x]=16*512+ord(ch)+1
    bees=[gid for gid in src[2] if (gid-1)%512==22]
    for x,gid in enumerate(bees):hud[21][33+x]=gid
    actors=[]
    for obj in objects:
        ox=int(obj['x']);oy=int(obj['y'])-16
        assert 0<=ox<=208 and 24<=oy<=264
        actors.append(actor(obj,8+256-(oy-24)-16,ox))
    return [('Rotated maze',board),('Arcade status panel',hud)],actors,dict(
        strategy='Clockwise maze rotation; all actor positions rotated, actor art upright',
        maze_box=[8,0,256,224],status_box=[264,0,56,224],bee_count=len(bees),
        status_note='Score labels held visible rather than reproducing the captured blink phase')

def centered(name,src,objects):
    content=empty();hud=empty();actors=[]
    copy_rect(hud,src,0,0,28,1,6,0)
    if name=='attract-title':
        copy_rect(content,src,0,3,28,8,6,2)
        # Compress the spaces between legend entries; retain each whole tile.
        for sy,dy in [(12,11),(16,14),(20,17),(24,20)]:copy_rect(content,src,0,sy,28,2,6,dy)
        copy_rect(content,src,0,29,28,3,6,24)
        for obj in objects:
            oy=int(obj['y'])-16
            sy,dy=next((sy,dy) for sy,dy in [(96,88),(128,112)] if oy==sy)
            actors.append(actor(obj,int(obj['x'])+48,dy))
    elif name=='attract-thanks':
        copy_rect(content,src,0,15,28,1,6,12)
        copy_rect(content,src,0,18,28,1,6,15)
    else:
        copy_rect(hud,src,0,1,28,2,6,1)
        copy_rect(hud,src,0,35,28,1,6,27)
        overlay_x=3 if name=='player-ready' else 6
        copy_rect(content,src,0,19,28,1,overlay_x,11)
        copy_rect(content,src,0,21,28,1,overlay_x,14)
    return [('Centred main content',content),('Arcade status',hud)],actors,dict(
        strategy='Unscaled main content centred; vertical spacing tightened',content_box=[48,0,224,224],black_side_margins=48)

def centered_rows(src,row_map):
    content=empty()
    for source_y,destination_y in row_map:
        copy_rect(content,src,0,source_y,28,1,6,destination_y)
    return content

def credited_start(src,objects):
    content=centered_rows(src,CREDIT_ROWS)
    actors=[actor(obj,int(obj['x'])+48,int(obj['y'])-16) for obj in objects]
    return [('Credited start prompt',content)],actors,dict(
        strategy='Credited start content centred at native tile size; source rows 0–27 retained',
        content_box=[48,0,224,224],black_side_margins=48,
        source_row_map=CREDIT_ROWS,actor_x_offset=48,actor_y_offset=0)

def highscore_entry(src):
    content=centered_rows(src,HIGHSCORE_ROWS)
    return [('Initials and ranking table',content)],[],dict(
        strategy='Initials and ranking rows centred at native tile size; blank vertical rows compacted',
        content_box=[48,16,224,192],black_side_margins=48,
        source_row_map=HIGHSCORE_ROWS,actor_x_offset=48,actor_y_offset=0)

def intermission(src,objects):
    content=centered_rows(src,INTERMISSION_ROWS)
    actors=[actor(obj,int(obj['x'])+48,int(obj['y'])-16-8) for obj in objects]
    return [('Compact bonus table',content)],actors,dict(
        strategy='Bonus table rows compacted at native tile size; actors shifted up 8 pixels; footer retained',
        content_box=[48,0,224,224],black_side_margins=48,
        source_row_map=INTERMISSION_ROWS,actor_x_offset=48,actor_y_offset=-8)

def landscape(src,objects):
    global AURORA_ATLAS
    scene=empty();extension=empty()
    # Retain source y=32..255, containing all mountain peaks and actors.
    copy_rect(scene,src,0,4,28,28,6,0)
    for y in range(28):
        # Reflect contiguous banks, not isolated random tiles, so every shore,
        # snow contour and sky stripe continues through the join.
        for x in range(6):
            extension[y][x]=src[y+4][5-x]^H
            extension[y][34+x]=src[y+4][27-x]^H
    # Restore the omitted top 32 sky lines without moving the mountain/ice
    # composition: fit original y=0..79 into the existing 48-line sky area.
    # Keep source y=80..95 at its existing position. Preserve the lights'
    # two cyan shades, which nearest RGB rounding otherwise collapses together.
    full_sky=empty()
    copy_rect(full_sky,src,0,0,28,12,6,0)
    for y in range(12):
        for x in range(6):
            full_sky[y][x]=src[y][5-x]^H
            full_sky[y][34+x]=src[y][27-x]^H
    arcade_atlas=Image.open(ROOT/'assets/arcade/chars_all_colors.png')
    arcade_sky=Image.new('RGB',(320,96))
    for y in range(12):
        for x,gid in enumerate(full_sky[y]):
            i=(gid&BASE_MASK)-1
            cell=arcade_atlas.crop(((i%128)*8,(i//128)*8,(i%128+1)*8,(i//128+1)*8))
            if gid&H:cell=cell.transpose(Image.FLIP_LEFT_RIGHT)
            arcade_sky.paste(cell,(x*8,y*8))
    arcade_sky.putdata([(0,170,255) if rgb==(0,222,255) else coco_rgb(rgb) for rgb in arcade_sky.getdata()])
    sky=Image.new('RGB',(320,64))
    sky.paste(arcade_sky.crop((0,0,320,80)).resize((320,48),Image.NEAREST),(0,0))
    sky.paste(arcade_sky.crop((0,80,320,96)),(0,48))
    cells=[];lookup={};aurora=empty()
    for y in range(8):
        for x in range(40):
            cell=sky.crop((x*8,y*8,(x+1)*8,(y+1)*8));key=cell.tobytes()
            if key not in lookup:lookup[key]=len(cells);cells.append(cell)
            aurora[y][x]=81921+lookup[key]
    AURORA_ATLAS=Image.new('RGB',(128,((len(cells)+15)//16)*8))
    for i,cell in enumerate(cells):AURORA_ATLAS.paste(cell,((i%16)*8,(i//16)*8))
    AURORA_ATLAS.save(ROOT/'assets/coco/aurora.png')
    ts=ET.Element('tileset',version='1.10',name='coco-pengo-aurora',tilewidth='8',tileheight='8',tilecount=str(len(cells)),columns='16')
    ET.SubElement(ts,'image',source='../assets/coco/aurora.png',width='128',height=str(AURORA_ATLAS.height))
    ET.ElementTree(ts).write(ROOT/'tiled/coco-aurora.tsx',encoding='UTF-8',xml_declaration=True)
    actors=[actor(obj,int(obj['x'])+48,int(obj['y'])-16-32) for obj in objects]
    return [('Original ice scene',scene),('Extended left and right banks',extension),('Full northern lights',aurora)],actors,dict(
        strategy='Full arcade aurora fitted into existing sky; terrain and actors preserved; reflected edge extensions',
        source_crop=[0,32,224,224],original_box=[48,0,224,224],extension_width=48,
        sky_source_height=96,sky_display_height=64,aurora_tile_count=len(cells),
        aurora_colour_note='Arcade cyan 0/222/255 maps to GIME 0/170/255 to retain the distinct aurora ribbons',
        trimmed='32 pixels of empty foreground; full sky band restored by vertical fitting; no character cropped')

def save_map(name,layers,actors,meta,palette):
    root=ET.Element('map',version='1.10',tiledversion='1.10.2',orientation='orthogonal',renderorder='right-down',
                    width='40',height='28',tilewidth='8',tileheight='8',infinite='0',backgroundcolor='#000000')
    props=ET.SubElement(root,'properties')
    for key,value in dict(source_map=f'{name}.tmx',hardware_width=320,hardware_height=225,
                          content_height=224,colour_mode='CoCo 3 RGB, 16 palette slots',
                          gime_palette=','.join(f'{c:02X}' for c in palette),layout_strategy=meta['strategy']).items():
        ET.SubElement(props,'property',name=key,value=str(value))
    ET.SubElement(root,'tileset',firstgid='1',source='coco-chars.tsx')
    ET.SubElement(root,'tileset',firstgid='65537',source='coco-sprites.tsx')
    if name=='attract-curtain':ET.SubElement(root,'tileset',firstgid='81921',source='coco-aurora.tsx')
    for i,(label,grid) in enumerate(layers,1):
        el=ET.SubElement(root,'layer',id=str(i),name=label,width='40',height='28')
        ET.SubElement(el,'data',encoding='csv').text='\n'+',\n'.join(','.join(map(str,row)) for row in grid)+'\n'
    group=ET.SubElement(root,'objectgroup',id=str(len(layers)+1),name='Characters',draworder='index')
    for i,obj in enumerate(actors,1):
        obj=dict(obj);obj['id']=str(i);ET.SubElement(group,'object',obj)
    ET.ElementTree(root).write(ROOT/f'tiled/coco-{name}.tmx',encoding='UTF-8',xml_declaration=True)

def pack(im):
    counts=Counter(im.getdata());colours=[(0,0,0)]+[rgb for rgb,n in counts.most_common() if rgb!=(0,0,0)]
    assert len(colours)<=16,('Palette overflow',len(colours))
    codes=[gime_code(c) for c in colours];codes += [0]*(16-len(codes))
    indices={rgb:i for i,rgb in enumerate(colours)}
    pixels=list(im.getdata())
    data=bytes((indices[pixels[i]]<<4)|indices[pixels[i+1]] for i in range(0,len(pixels),2))
    return data,codes,len(colours)

def main():
    global CHAR_ATLAS,SPRITE_ATLAS
    OUT.mkdir(parents=True,exist_ok=True);atlas()
    CHAR_ATLAS=Image.open(ROOT/'assets/coco/chars_all_colors.png')
    SPRITE_ATLAS=Image.open(ROOT/'assets/coco/sprites_all_colors.png')
    manifest=[]
    contact_columns=3;contact_cell_height=249
    contact_rows=(len(NAMES)+contact_columns-1)//contact_columns
    contact=Image.new('RGB',(contact_columns*320,contact_rows*contact_cell_height),(24,24,24));draw=ImageDraw.Draw(contact)
    for index,name in enumerate(NAMES):
        src,objects=source(name)
        if name=='attract-menu':layers,actors,meta=centered('attract-title',src,objects)
        elif name in ['attract-demo','gameplay-start','gameplay']:layers,actors,meta=maze(src,objects)
        elif name=='attract-curtain':layers,actors,meta=landscape(src,objects)
        elif name=='credit-start':layers,actors,meta=credited_start(src,objects)
        elif name=='highscore-entry':layers,actors,meta=highscore_entry(src)
        elif name in INTERMISSION_NAMES:layers,actors,meta=intermission(src,objects)
        else:layers,actors,meta=centered(name,src,objects)
        im=render(layers,actors);data,palette,colours=pack(im)
        im.save(OUT/f'{name}.png');im.resize((640,450),Image.NEAREST).save(OUT/f'{name}@2x.png')
        (OUT/f'{name}.4bpp').write_bytes(data)
        (OUT/f'{name}.pal').write_bytes(bytes(palette))
        save_map(name,layers,actors,meta,palette)
        meta.update(name=name,map=f'tiled/coco-{name}.tmx',width=320,height=225,colour_count=colours,
                    palette_codes=palette,framebuffer_bytes=len(data),sprite_count=len(actors),
                    framebuffer_sha256=hashlib.sha256(data).hexdigest())
        manifest.append(meta)
        x=(index%contact_columns)*320;y=(index//contact_columns)*contact_cell_height
        draw.text((x+8,y+4),name,fill='white');contact.paste(im,(x,y+24))
    contact.save(OUT/'overview.png')
    (OUT/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    from build_coco_layered_maps import run as build_layered_maps
    build_layered_maps(sys.modules[__name__])

if __name__=='__main__':main()
