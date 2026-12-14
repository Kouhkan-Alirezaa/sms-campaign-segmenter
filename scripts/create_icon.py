from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "assets" / "app.ico"


def main() -> None:
    size = 512
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    navy = (22, 34, 56, 255)
    orange = (245, 130, 32, 255)
    white = (255, 255, 255, 255)
    draw.rounded_rectangle((28, 28, 484, 484), radius=112, fill=navy)
    draw.pieslice((72, 72, 440, 440), start=205, end=520, fill=orange)
    draw.ellipse((126, 126, 386, 386), fill=navy)
    draw.rounded_rectangle((145, 160, 367, 326), radius=42, fill=white)
    draw.polygon([(218, 316), (176, 374), (268, 326)], fill=white)
    for x in (190, 256, 322):
        draw.ellipse((x - 13, 230 - 13, x + 13, 230 + 13), fill=orange)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    image.save(OUTPUT, format="ICO", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print(OUTPUT)


if __name__ == "__main__":
    main()

