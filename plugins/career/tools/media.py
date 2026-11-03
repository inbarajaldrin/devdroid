"""Competition image conversion on Mac and Linux (Pillow)."""
import json
import sys
from pathlib import Path

from PIL import Image, ImageOps


def main(argv):
    mode, source, *rest = argv
    with Image.open(source) as image:
        if mode == "dims":
            print(json.dumps({"w": image.width, "h": image.height}))
            return
        target = Path(rest[0])
        target.parent.mkdir(parents=True, exist_ok=True)
        if mode == "png":
            image = image.convert("RGBA")
            image.thumbnail((int(rest[1]), int(rest[1])))
            pad = max(image.size) / min(image.size) > 1.4
            if pad:
                image = ImageOps.pad(image, (max(image.size), max(image.size)), color="white")
            image.save(target, "PNG")
            print("light" if pad else "any")
        elif mode == "jpeg":
            for size, quality in ((1600, 80), (1200, 70), (900, 60)):
                output = image.convert("RGB")
                output.thumbnail((size, size))
                output.save(target, "JPEG", quality=quality)
                if target.stat().st_size <= 400_000:
                    break
            print(json.dumps(target.stat().st_size <= 400_000))
        else:
            raise ValueError("Use dims, png or jpeg.")


if __name__ == "__main__":
    main(sys.argv[1:])
