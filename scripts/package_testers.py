#!/usr/bin/env python3
"""Package verified GMC images with their listening instructions and evidence."""
import hashlib
import json
from pathlib import Path
import zipfile

ROOT=Path(__file__).resolve().parents[1]

def main():
    static=json.loads((ROOT/'build/verification.json').read_text())
    live=json.loads((ROOT/'build/xroar-verification.json').read_text())
    repeat=json.loads((ROOT/'build/cue-repeat-verification.json').read_text())
    for library in static['libraries']:
        group=library['group']
        sha=hashlib.sha256((ROOT/'build/audio'/group/'audio-tester.rom').read_bytes()).hexdigest()
        assert sha==library['rom_sha256']==live['rom_sha256'][group]
    assert repeat['match']
    evidence=dict(date='2026-10-04',asset_checks=static,xroar_checks=live,capture_repeat=repeat)
    (ROOT/'docs/verification.json').write_text(json.dumps(evidence,indent=2)+'\n')
    out=ROOT/'build/pengo-audio-testers.zip'
    with zipfile.ZipFile(out,'w',compression=zipfile.ZIP_DEFLATED) as z:
        z.write(ROOT/'README.md','README.md')
        z.write(ROOT/'docs/verification.json','verification.json')
        z.write(ROOT/'assets/arcade/audio/gmc-runtime-cues.json','cue-manifest.json')
        for library in static['libraries']:
            group=library['group'];d=ROOT/'build/audio'/group
            z.write(d/'audio-tester.rom',f'{group}/audio-tester.rom')
            z.write(d/'menu.png',f'{group}/menu.png')
            z.write(d/'cue-ids.json',f'{group}/cue-ids.json')
    print(f'Packaged six verified GMC images: {out}')

if __name__=='__main__':main()
