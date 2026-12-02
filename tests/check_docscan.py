"""Self-check for docscan.py with a synthetic photo (Pillow only): a tilted white page with
text lines and a shadow on a dark table. Run: python tests/check_docscan.py"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "python"))
from PIL import Image, ImageDraw, ImageFilter  # noqa: E402
import docscan  # noqa: E402

W, H = 3000, 4000
TRUE = [(700, 600), (2400, 800), (2300, 3300), (500, 3100)]     # tl, tr, br, bl

img = Image.new("RGB", (W, H), (70, 55, 45))
d = ImageDraw.Draw(img)
d.polygon(TRUE, fill=(235, 232, 225))
for i in range(12):                                  # text lines inside the page
    y = 900 + i * 180
    d.line([(800, y), (2100, y + 140)], fill=(30, 30, 30), width=25)
shade = Image.linear_gradient("L").resize((W, H)).point(lambda v: 255 - v // 3)
img = Image.composite(img, Image.new("RGB", (W, H), (0, 0, 0)), shade)   # shadow towards the bottom
img = img.filter(ImageFilter.GaussianBlur(1.5))

tmp = tempfile.mkdtemp()
src = os.path.join(tmp, "IMG_test.jpg")
img.save(src, quality=92)

c = docscan.find_corners(src)
got = [(c[i] * (W - 1), c[i + 1] * (H - 1)) for i in range(0, 8, 2)]
err = max(((g[0] - t[0]) ** 2 + (g[1] - t[1]) ** 2) ** 0.5 for g, t in zip(got, TRUE))
print("corners off by at most %.0f px of %d (%.1f%%)" % (err, H, 100 * err / H))
assert err < 0.03 * H, got

jpg, pdf = docscan.scan(src, c)
assert jpg and os.path.exists(jpg) and os.path.exists(pdf), (jpg, pdf)
out = Image.open(jpg)
print("page", out.size, "pdf", os.path.getsize(pdf) // 1024, "KB")
assert abs(out.size[0] / out.size[1] - 1717 / 2510.0) < 0.05
assert out.mode == "RGB"                             # colours kept
r, g, b = out.resize((1, 1), Image.BOX).getpixel((0, 0))
print("mean colour", (r, g, b))
assert r > g > b                                     # the paper's warm tint survived (no grey)

# Turned page + a two-page PDF
j2, _ = docscan.scan_page(src, c, tmp, 90)
turned = Image.open(j2)
assert turned.size == (out.size[1], out.size[0]), turned.size
pdf2 = docscan.make_pdf([jpg, j2])
data = open(pdf2, "rb").read()
assert data.count(b"/Type /Page\n") + data.count(b"/Type /Page ") + data.count(b"/Type/Page\n") >= 2 \
    or data.count(b"/Page") - data.count(b"/Pages") >= 2, "PDF has fewer than 2 pages"
print("turned page", turned.size, "two-page pdf", len(data) // 1024, "KB")
print("DOCSCAN_OK", tmp)
