"""Subprocess entry point. Handles binary input without network or Frappe state."""

from contextlib import closing
from io import BytesIO
import sys


def raster(data, page, max_side, max_pages):
    from PIL import Image, ImageOps

    if data.startswith(b"%PDF-"):
        import pypdfium2 as pdfium
        with pdfium.PdfDocument(data) as doc:
            if not 1 <= page <= len(doc) <= max_pages:
                raise ValueError("page count")
            with closing(doc[page - 1]) as selected:
                w, h = selected.get_size()
                if not 0 < max(w, h) <= 100000 or min(w, h) <= 0:
                    raise ValueError("page dimensions")
                with closing(selected.render(scale=min(max_side / max(w, h), 4))) as bitmap:
                    image = bitmap.to_pil().copy()
    else:
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(data), formats=("PNG", "JPEG", "WEBP")) as original:
                if original.width * original.height > min(64000000, max(1000000, max_side ** 2 * 5)):
                    raise ValueError("image dimensions")
                if page != 1:
                    raise ValueError("page index")
                image = ImageOps.exif_transpose(original)
                image.thumbnail((max_side, max_side))
                image = image.convert("RGBA" if "A" in image.getbands() else "RGB")
    output = BytesIO()
    image.thumbnail((max_side, max_side))
    image.save(output, "PNG")
    return output.getvalue()


def main():
    import resource
    resource.setrlimit(resource.RLIMIT_AS, (768 * 1024 ** 2, 768 * 1024 ** 2))
    resource.setrlimit(resource.RLIMIT_CPU, (7, 8))
    page, max_side, max_pages, input_bytes = map(int, sys.argv[1:5])
    data = sys.stdin.buffer.read(input_bytes + 1)
    if not data or len(data) > input_bytes:
        raise ValueError("file size")
    sys.stdout.buffer.write(raster(data, page, max_side, max_pages))


if __name__ == "__main__":
    main()
