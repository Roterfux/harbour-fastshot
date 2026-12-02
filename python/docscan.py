"""Document scanner for FastShot, Pillow only (no numpy, no OpenCV on the phone).

find_corners(): a guess of the page's four corners, from a small copy: the page is taken to be
the biggest bright area around the middle of the photo. The user corrects the corners in the app.
scan(): cuts out and straightens the page (perspective), in the photo's own colours (0.4.0-43:
the user found the white-paper/black-text look too harsh), and saves DOC_<name>.jpg plus a PDF.
"""

import os

from PIL import Image, ImageDraw, ImageFilter, ImageOps

SMALL = 320                      # side of the copy used to find the page
MAX_SIDE = 3000                  # longest side of the saved page
DEFAULT = [0.08, 0.08, 0.92, 0.08, 0.92, 0.92, 0.08, 0.92]   # tl, tr, br, bl as fractions
PDF_DPI = 200


def _upright(path, mode, draft=None):
    im = Image.open(path)
    if draft:
        im.draft(mode, draft)                  # fast JPEG decode at reduced size
    return ImageOps.exif_transpose(im).convert(mode)


def _otsu(hist):
    total = sum(hist)
    sum_all = sum(i * h for i, h in enumerate(hist))
    best, best_t, w0, s0 = -1.0, 128, 0, 0
    for t in range(256):
        w0 += hist[t]
        if w0 == 0 or w0 == total:
            continue
        s0 += t * hist[t]
        m0 = s0 / w0
        m1 = (sum_all - s0) / (total - w0)
        between = w0 * (total - w0) * (m0 - m1) ** 2
        if between > best:
            best, best_t = between, t
    return best_t


def find_corners(path):
    """[tl_x, tl_y, tr_x, tr_y, br_x, br_y, bl_x, bl_y] as fractions of the upright photo."""
    try:
        im = _upright(path, "L", (SMALL * 2, SMALL * 2))
    except OSError:
        return list(DEFAULT)
    im.thumbnail((SMALL, SMALL))
    w, h = im.size
    g = im.filter(ImageFilter.GaussianBlur(2))
    t = _otsu(g.histogram())
    mask = g.point(lambda v: 255 if v > t else 0)
    mask = mask.filter(ImageFilter.MinFilter(5))      # cut thin bright links to the background

    # Seed: the bright pixel nearest to the middle
    px = mask.load()
    seed = None
    for r in range(0, min(w, h) // 2, 2):
        for dx, dy in ((0, 0), (r, 0), (-r, 0), (0, r), (0, -r), (r, r), (-r, -r), (r, -r), (-r, r)):
            x, y = w // 2 + dx, h // 2 + dy
            if 0 <= x < w and 0 <= y < h and px[x, y] == 255:
                seed = (x, y)
                break
        if seed:
            break
    if seed is None:
        return list(DEFAULT)
    ImageDraw.floodfill(mask, seed, 128)

    best = {"tl": None, "tr": None, "br": None, "bl": None}
    score = {"tl": None, "tr": None, "br": None, "bl": None}
    count = 0
    data = mask.getdata()
    for i, v in enumerate(data):
        if v != 128:
            continue
        count += 1
        x, y = i % w, i // w
        for key, s in (("tl", -x - y), ("br", x + y), ("tr", x - y), ("bl", y - x)):
            if score[key] is None or s > score[key]:
                score[key], best[key] = s, (x, y)
    area = count / float(w * h)
    if area < 0.15 or area > 0.97:              # no clear page: let the user place the corners
        return list(DEFAULT)
    out = []
    for key, (gx, gy) in ((k, best[k]) for k in ("tl", "tr", "br", "bl")):
        # the MinFilter pulled the edge in by 2 px: push the corner back out a little
        gx += -2 if key in ("tl", "bl") else 2
        gy += -2 if key in ("tl", "tr") else 2
        out += [min(1.0, max(0.0, gx / float(w - 1))), min(1.0, max(0.0, gy / float(h - 1)))]
    return out


def _solve(a, b):
    """Gaussian elimination for the 8x8 perspective system."""
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(m[r][c]))
        m[c], m[p] = m[p], m[c]
        if abs(m[c][c]) < 1e-12:
            raise ValueError("corners on one line")
        for r in range(n):
            if r != c:
                f = m[r][c] / m[c][c]
                for k in range(c, n + 1):
                    m[r][k] -= f * m[c][k]
    return [m[i][n] / m[i][i] for i in range(n)]


def _perspective(dst, src):
    """Coefficients for Image.transform: maps output points dst to photo points src."""
    a, b = [], []
    for (x, y), (u, v) in zip(dst, src):
        a.append([x, y, 1, 0, 0, 0, -u * x, -u * y]); b.append(u)
        a.append([0, 0, 0, x, y, 1, -v * x, -v * y]); b.append(v)
    return _solve(a, b)


def _dist(p, q):
    return ((p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2) ** 0.5


def scan(path, corners, dest_dir=None, rotate=0):
    """One page and its own PDF. Returns [jpg, pdf], or ["", reason]."""
    jpg, why = scan_page(path, corners, dest_dir, rotate)
    if not jpg:
        return ["", why]
    return [jpg, make_pdf([jpg])]


def make_pdf(jpgs):
    """One PDF of the page JPEGs, named after the first page. Returns its path."""
    pages = [Image.open(j).convert("RGB") for j in jpgs]
    pdf = os.path.splitext(jpgs[0])[0] + ".pdf"
    pages[0].save(pdf, "PDF", resolution=PDF_DPI, save_all=True, append_images=pages[1:])
    return pdf


def scan_page(path, corners, dest_dir=None, rotate=0):
    """Cut out and straighten the page, colours unchanged, turned clockwise by `rotate`
    degrees (multiple of 90). Saves DOC_<name>.jpg; returns [jpg, ""] or ["", reason]."""
    try:
        im = _upright(path, "RGB")
    except OSError as e:
        return ["", str(e)]
    if not corners or len(corners) != 8:
        return ["", "need 4 corners"]
    w, h = im.size
    pts = [(corners[i] * (w - 1), corners[i + 1] * (h - 1)) for i in range(0, 8, 2)]
    tl, tr, br, bl = pts
    ow = max(_dist(tl, tr), _dist(bl, br))
    oh = max(_dist(tl, bl), _dist(tr, br))
    if ow < 50 or oh < 50:
        return ["", "page too small"]
    k = min(1.0, MAX_SIDE / max(ow, oh))
    ow, oh = int(ow * k), int(oh * k)
    try:
        coeffs = _perspective([(0, 0), (ow, 0), (ow, oh), (0, oh)], pts)
    except ValueError as e:
        return ["", str(e)]
    page = im.transform((ow, oh), Image.PERSPECTIVE, coeffs, Image.BICUBIC, fillcolor=(255, 255, 255))
    if int(rotate) % 360:
        page = page.rotate(-(int(rotate) % 360), expand=True)     # PIL turns counter-clockwise

    dest_dir = dest_dir or os.path.dirname(path)
    base = "DOC_" + os.path.splitext(os.path.basename(path))[0]
    jpg = _free(dest_dir, base, ".jpg")
    page.save(jpg, "JPEG", quality=90, dpi=(PDF_DPI, PDF_DPI))
    return [jpg, ""]


def _free(directory, base, ext):
    name = os.path.join(directory, base + ext)
    n = 2
    while os.path.exists(name) or os.path.exists(os.path.splitext(name)[0] + ".pdf"):
        name = os.path.join(directory, "%s_%d%s" % (base, n, ext))
        n += 1
    return name
