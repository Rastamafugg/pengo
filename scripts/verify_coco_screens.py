#!/usr/bin/env python3
"""Check layouts against independent source images and decode packed frames."""
import hashlib
import json
from pathlib import Path
import xml.etree.ElementTree as ET
from PIL import Image, ImageChops
import build_coco_screens as layout

ROOT=Path(__file__).resolve().parents[1]

def rgb(code):
    return tuple((170 if code&hi else 0)+(85 if code&lo else 0) for hi,lo in [(32,4),(16,2),(8,1)])

def quantize(im):
    lut=[min(255,round(i/85)*85) for i in range(256)]
    return im.point(lut*3)

def equal(a,b,message):
    assert a.size==b.size and ImageChops.difference(a,b).getbbox() is None,message

def grid(layer):
    flat=list(map(int,layer.find('data').text.replace('\n','').split(',')))
    assert len(flat)==1120
    return [flat[y*40:(y+1)*40] for y in range(28)]

def main():
    layout.CHAR_ATLAS=Image.open(ROOT/'assets/coco/chars_all_colors.png')
    layout.SPRITE_ATLAS=Image.open(ROOT/'assets/coco/sprites_all_colors.png')
    layout.AURORA_ATLAS=Image.open(ROOT/'assets/coco/aurora.png')
    manifests=json.loads((layout.OUT/'manifest.json').read_text());results=[]
    for item in manifests:
        name=item['name'];root=ET.parse(ROOT/item['map']).getroot()
        assert (root.get('width'),root.get('height'))==('40','28')
        layers=[(layer.get('name'),grid(layer)) for layer in root.findall('layer')]
        actors=[dict(o.attrib) for o in root.findall('objectgroup/object')]
        for label,rows in layers:
            for row in rows:
                limit=81920+item.get('aurora_tile_count',0)
                assert all(0<=gid&layout.BASE_MASK<=limit for gid in row)
        for obj in actors:
            x=int(obj['x']);y=int(obj['y'])-16
            assert 0<=x<=304 and 0<=y<=208,('Actor clipped',name,obj)
            assert 65537<=int(obj['gid'])&layout.BASE_MASK<=81920
        preview=Image.open(layout.OUT/f'{name}.png').convert('RGB')
        equal(layout.render(layers,actors),preview,'TMX render differs from PNG')
        assert preview.size==(320,225)
        assert preview.crop((0,224,320,225)).getbbox() is None
        palette=(layout.OUT/f'{name}.pal').read_bytes();data=(layout.OUT/f'{name}.4bpp').read_bytes()
        assert len(palette)==16 and len(data)==36000
        assert all(code<=63 for code in palette)
        assert hashlib.sha256(data).hexdigest()==item['framebuffer_sha256']
        decoded=Image.new('RGB',(320,225))
        decoded.putdata([rgb(palette[nib]) for byte in data for nib in [byte>>4,byte&15]])
        equal(decoded,preview,'4bpp/palette decode differs from PNG')
        assert len(set(preview.getdata()))<=16
        arc=Image.open(ROOT/f'assets/arcade/screens/{name}-background.png').convert('RGB')
        if 'source_row_map' in item:
            source=quantize(Image.open(ROOT/f'assets/arcade/screens/{name}-background.png').convert('RGB'))
            composed=quantize(Image.open(ROOT/f'assets/arcade/screens/{name}-composed.png').convert('RGB'))
            expected=Image.new('RGB',(320,225),(0,0,0))
            for source_y,destination_y in item['source_row_map']:
                expected.paste(source.crop((0,source_y*8,224,(source_y+1)*8)),
                               (48,destination_y*8))
            source_root=ET.parse(ROOT/'tiled'/f'{name}.tmx').getroot()
            for obj in source_root.findall('objectgroup/object'):
                x=int(obj.get('x'));y=int(obj.get('y'))-16
                sprite=composed.crop((x,y,x+16,y+16))
                expected.paste(sprite,(x+item['actor_x_offset'],y+item['actor_y_offset']))
            equal(preview,expected,f'{name}: centered content or actor placement differs from source transform')
        if 'maze_box' in item:
            board=layout.render(layers[:1],[]).crop((8,0,264,224))
            expected=quantize(arc.crop((0,24,224,280)).transpose(Image.ROTATE_270))
            equal(board,expected,'Rotated maze lost or changed source cells')
            original=ET.parse(ROOT/f'tiled/{name}.tmx').findall('objectgroup/object')
            assert len(original)==len(actors)
            for a,b in zip(original,actors):
                x=int(a.get('x'));y=int(a.get('y'))-16
                assert int(b['x'])==8+256-(y-24)-16 and int(b['y'])-16==x
                assert a.get('gid')==b['gid'],'Actor art orientation changed'
        elif name=='attract-curtain':
            scene=layout.render(layers[:2],[])
            expected=quantize(arc.crop((0,32,224,256)))
            equal(scene.crop((48,0,272,224)),expected,'Central scene changed')
            equal(scene.crop((0,0,48,224)),expected.crop((0,0,48,224)).transpose(Image.FLIP_LEFT_RIGHT),'Left extension changed')
            equal(scene.crop((272,0,320,224)),expected.crop((176,0,224,224)).transpose(Image.FLIP_LEFT_RIGHT),'Right extension changed')
            # Reflected edge joins meet on identical pixel columns.
            equal(scene.crop((47,0,48,224)),scene.crop((48,0,49,224)),'Left join seam')
            equal(scene.crop((271,0,272,224)),scene.crop((272,0,273,224)),'Right join seam')
            full=layout.render(layers,[])
            equal(full.crop((0,64,320,225)),scene.crop((0,64,320,225)),'Terrain changed while restoring sky')
            sky_source=arc.crop((0,0,224,96))
            sky_source.putdata([(0,170,255) if p==(0,222,255) else layout.coco_rgb(p) for p in sky_source.getdata()])
            central_sky=sky_source.crop((0,0,224,80)).resize((224,48),Image.NEAREST)
            equal(full.crop((48,0,272,48)),central_sky,'Full arcade aurora not preserved in fitted sky')
            equal(full.crop((48,48,272,64)),sky_source.crop((0,80,224,96)),'Aurora convergence moved')
            equal(full.crop((47,0,48,64)),full.crop((48,0,49,64)),'Restored left sky seam')
            equal(full.crop((271,0,272,64)),full.crop((272,0,273,64)),'Restored right sky seam')
        else:
            assert preview.crop((0,0,48,225)).getbbox() is None
            assert preview.crop((272,0,320,225)).getbbox() is None
            if name=='attract-title':
                equal(preview.crop((48,16,272,80)),quantize(arc.crop((0,24,224,88))),'Logo changed or clipped')
                equal(preview.crop((48,192,272,216)),quantize(arc.crop((0,232,224,256))),'SEGA mark changed or clipped')
        results.append(dict(name=name,status='pass',palette_colours=item['colour_count'],
                            pixels=72000,framebuffer_bytes=len(data),sprites=len(actors)))
    result=dict(status='pass',hardware_mode='320x225 RGB, 16 colours',screens=results,
                scope='TMX, tile geometry, object placement, RGB palette, packed frame and preview checks; no runtime display claim')
    (layout.OUT/'verification.json').write_text(json.dumps(result,indent=2)+'\n')
    print(f'PASS: {len(manifests)} CoCo maps; native tile sizes; source-preserving layouts; lossless maze rotation; seamless scene extensions; 4bpp round trips')

if __name__=='__main__':main()
