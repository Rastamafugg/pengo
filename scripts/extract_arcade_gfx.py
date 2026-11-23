#!/usr/bin/env python3
"""Decode both Pengo graphics banks and PROM colours using MAME's layouts."""
import argparse
import hashlib
import json
from pathlib import Path
import zipfile
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]

def decode(data, count, size):
    xs = [64,65,66,67,0,1,2,3] if size == 8 else [64,65,66,67,128,129,130,131,192,193,194,195,0,1,2,3]
    ys = [y*8 if y < 8 else (y+24)*8 for y in range(size)]
    stride = 128 if size == 8 else 512
    def bit(pos):
        return (data[pos//8] >> (7-pos%8)) & 1
    return [[[sum(bit(n*stride+xs[x]+ys[y]+p*4) << (1-p) for p in range(2))
              for x in range(size)] for y in range(size)] for n in range(count)]

def sheet(tiles, size, palette, lookup=None, cols=16, transparent=False):
    count = len(tiles)*(len(lookup) if lookup else 1)
    im = Image.new('RGBA' if transparent else 'RGB',(cols*size, ((count+cols-1)//cols)*size))
    for attr in range(len(lookup) if lookup else 1):
        for n,tile in enumerate(tiles):
            index=attr*len(tiles)+n
            cell=Image.new(im.mode,(size,size))
            indices=[lookup[attr][p] if lookup else p for row in tile for p in row]
            cell.putdata([tuple(palette[i])+(0 if i%16==0 else 255,) if transparent else tuple(palette[i]) for i in indices])
            # Arcade driver ROT90: expose all art in the upright player orientation.
            cell=cell.transpose(Image.ROTATE_270)
            im.paste(cell,((index%cols)*size,(index//cols)*size))
    return im

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--rom',type=Path,default=Path.home()/'mame/roms/pengo.zip')
    ap.add_argument('--out',type=Path,default=ROOT/'assets/arcade')
    a=ap.parse_args(); a.out.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(a.rom) as z:
        banks=[z.read('ep1640.92'),z.read('ep1695.105')]
        prom=z.read('pr1633.78'); lut=z.read('pr1634.88')
        wave=z.read('pr1635.51')
        files={n:hashlib.sha256(z.read(n)).hexdigest() for n in z.namelist()}
    def weighted(bits,res):
        return round(255*sum(b/r for b,r in zip(bits,res))/sum(1/r for r in res))
    palette=[(weighted([(v>>b)&1 for b in range(3)],[1000,470,220]),
              weighted([(v>>b)&1 for b in range(3,6)],[1000,470,220]),
              weighted([(v>>b)&1 for b in range(6,8)],[470,220])) for v in prom]
    # MAME pacman_palette consumes the first 256 lookup bytes, duplicated into
    # two palette banks. The remaining lookup PROM bytes are not addressed.
    lookup=[[(lut[(attr&63)*4+p]&15) | (16 if attr&64 else 0) for p in range(4)] for attr in range(128)]
    chars=sum([decode(b[:4096],256,8) for b in banks],[])
    sprites=sum([decode(b[4096:],64,16) for b in banks],[])
    for name,tiles,size in [('chars',chars,8),('sprites',sprites,16)]:
        (a.out/(name+'.json')).write_text(json.dumps(tiles)+'\n')
        sheet(tiles,size,[(p*85,)*3 for p in range(4)]).save(a.out/(name+'_raw2bpp.png'))
        sheet(tiles,size,palette,lookup,128 if size==8 else 64, name=='sprites').save(a.out/(name+'_all_colors.png'))
        for bank in range(2):
            count=256 if size==8 else 64
            sheet(tiles[bank*count:(bank+1)*count],size,palette,[lookup[bank*32+1]]).save(a.out/f'{name}_bank{bank}.png')
    for name,data in [('palette',palette),('color_lookup',lookup),('waveforms',[list(wave[n:n+32]) for n in range(0,256,32)]),
                      ('rom-manifest',dict(driver='pengo',rom_sha256=hashlib.sha256(a.rom.read_bytes()).hexdigest(),files=files,
                        source='https://github.com/mamedev/mame/tree/mame0220/src/mame',orientation='ROT90 clockwise',
                        tile_count=512,sprite_count=128,color_attributes=128))]:
        (a.out/(name+'.json')).write_text(json.dumps(data,indent=2)+'\n')
    tiled=ROOT/'tiled'; tiled.mkdir(exist_ok=True)
    for name,size,count,cols in [('chars',8,65536,128),('sprites',16,16384,64)]:
        (tiled/f'{name}.tsx').write_text(f'<?xml version="1.0" encoding="UTF-8"?>\n<tileset version="1.10" name="pengo-{name}" tilewidth="{size}" tileheight="{size}" tilecount="{count}" columns="{cols}"><image source="../assets/arcade/{name}_all_colors.png" width="{cols*size}" height="{((count+cols-1)//cols)*size}"/></tileset>\n')
    (ROOT/'pengo.tiled-project').write_text(json.dumps({'folders':['tiled'],'automappingRulesFile':'','extensionsPath':''},indent=2)+'\n')
    print('Decoded 512 tiles, 128 sprites, 128 colour attributes and 8 waveforms')

if __name__=='__main__': main()
