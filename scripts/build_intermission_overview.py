#!/usr/bin/env python3
"""Build a labeled overview of the retained intermission screen maps."""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


ROOT = Path(__file__).resolve().parents[1]
SCREEN_DIR = ROOT / "assets/arcade/screens"
OUTPUT = SCREEN_DIR / "intermissions-overview.png"
ACTS = (2, 4, 6, 8, 10, 12, 14, 16)
THUMBNAIL = (336, 432)
LABEL_HEIGHT = 28
MARGIN = 20
GAP = 16
COLUMNS = 4


def main():
    rows = (len(ACTS) + COLUMNS - 1) // COLUMNS
    cell_height = LABEL_HEIGHT + THUMBNAIL[1]
    width = MARGIN * 2 + COLUMNS * THUMBNAIL[0] + (COLUMNS - 1) * GAP
    height = MARGIN * 2 + rows * cell_height + (rows - 1) * GAP
    overview = Image.new("RGB", (width, height), (18, 22, 29))
    draw = ImageDraw.Draw(overview)
    font = ImageFont.load_default()

    for index, act in enumerate(ACTS):
        column, row = index % COLUMNS, index // COLUMNS
        x = MARGIN + column * (THUMBNAIL[0] + GAP)
        y = MARGIN + row * (cell_height + GAP)
        label = f"ACT {act} INTERMISSION"
        draw.text((x, y + 5), label, fill=(235, 239, 245), font=font)
        source = SCREEN_DIR / f"intermission-act-{act}-composed.png"
        if not source.is_file():
            raise FileNotFoundError(source)
        image = Image.open(source).convert("RGB")
        if image.size != (224, 288):
            raise ValueError(f"{source} has unexpected dimensions {image.size}")
        image = image.resize(THUMBNAIL, Image.NEAREST)
        overview.paste(image, (x, y + LABEL_HEIGHT))

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    overview.save(OUTPUT, optimize=True)
    print(f"Wrote {OUTPUT} ({width}x{height})")


if __name__ == "__main__":
    main()
