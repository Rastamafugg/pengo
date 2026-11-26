"""Compile collision-checked scripted play from the retained CoCo demo map."""
from __future__ import annotations

from collections import deque
from build_phase2_assets import ROOT, sparse, screen_tiles, screen_gids
from build_phase6_assets import menu_font


DEMO_SCREENS = ("attract-demo-horiz", "attract-demo")


def compile_polish():
    """Menu font only; all presentation actors use native TMX tracks."""
    font, selected = menu_font().split("p6_menu_font_5", 1)
    (ROOT / "build/pengo-phase6-menu-selected.inc").write_text("p6_menu_font_5" + selected)
    import json, xml.etree.ElementTree as ET
    root = ET.parse(ROOT / 'tiled/coco-attract-curtain.tmx').getroot()
    from build_phase6_tracks import properties
    cycle = json.loads(properties(root)['northern_lights_palette_cycle'])
    palette = bytes(int(v, 16) for v in properties(root)['gime_palette'].split(','))
    table = ['p6_aurora_steps']
    for step in cycle['steps']:
        colors = list(palette)
        for slot, color in zip((2, 3, 1), step['gime_rgb_codes'][1:]):
            colors[slot] = color
        colors[4] = step['gime_rgb_codes'][2]
        table.extend(('        fdb ' + str(step['frame'] - cycle['start_frame'] + 1),
                      '        fcb ' + ','.join(str(v) for v in colors)))
    table.append('        fdb $FFFF')
    from build_phase6_events import compile_events
    pages, events, meta = compile_events()
    return '', font + '\n'.join(table) + '\n' + events, dict(demos=meta, sprite_names={}, aurora=cycle)

