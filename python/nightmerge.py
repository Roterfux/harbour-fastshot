# FastShot - SPDX-License-Identifier: GPL-3.0-or-later
"""Night shot merge (0.4.0-54), Pillow only. Ideas from the research of 2026-12-05:

1. Lucky frames (lucky imaging, astronomy): the night shot takes a few more photos than it
   keeps; only the sharpest are merged, the sharpest is the reference.
2. Underexpose, then lift (Google HDR+): the photos are taken about 1 EV darker so lights do not
   burn out; averaging removes the extra shadow noise, the curve (5) brings the brightness back.
   How much darker they really were comes from the EXIF exposure bias.
3. Ghost-free merge (HDR+ robust merge, astro sigma clipping): a frame adds to a pixel only where
   it agrees with the reference within the noise; moving people and cars come from the
   reference alone instead of being smeared. Averaged in floating point (no 8-bit banding).
4. Noise meter: the "agrees within the noise" limit is measured per frame from the typical
   difference to the reference (most of a picture is static: the median is noise).
5. Lift curve (the curve of Zero-DCE, Guo et al. CVPR 2020, without the network):
   x += a * x * (1 - x), repeated; dark surroundings get a larger a. Monotonic, never clips.
7. Night white balance: partial grey-edge (edges are grey on average), against orange street
   light; 60 % of the way, so a warm mood stays warm.
"""
from PIL import Image, ImageChops, ImageFilter, ImageMath, ImageStat

TAG_EXPOSURE_BIAS = 0x9204
EXIF_IFD = 0x8769
LIFT_STEPS = 8
WB_AMOUNT = 0.6


def _math(expr, **images):
    """ImageMath on any Pillow version (eval was replaced by lambda_eval in Pillow 11)."""
    if hasattr(ImageMath, "lambda_eval"):
        return ImageMath.lambda_eval(lambda a: eval(expr, {"__builtins__": {}}, a), **images)
    return ImageMath.eval(expr, **images)


# --------------------------------------------------------------------------- 1. lucky frames

TILES_X, TILES_Y = 6, 4


def tile_sharpness(img):
    """Edge strength of each tile of a 1/4 size copy (lightly blurred first, so night noise does
    not count as detail)."""
    w, h = img.size
    small = img.convert("L").resize((max(1, w // 4), max(1, h // 4)), Image.BOX)
    edges = small.filter(ImageFilter.BoxBlur(1)).filter(ImageFilter.FIND_EDGES)
    sw, sh = edges.size
    out = []
    for ty in range(TILES_Y):
        for tx in range(TILES_X):
            box = (tx * sw // TILES_X + 2, ty * sh // TILES_Y + 2,
                   (tx + 1) * sw // TILES_X - 2, (ty + 1) * sh // TILES_Y - 2)
            out.append(ImageStat.Stat(edges.crop(box)).var[0])
    return out


def sharpness_scores(tiles):
    """One score per frame (1 = the sharpest in every tile): each tile is compared with the same
    tile of the other frames, and the median over the tiles counts, so something moving
    through a few tiles (with edges of its own) does not make a frame look sharp."""
    n = len(tiles[0])
    best = [max(t[k] for t in tiles) or 1.0 for k in range(n)]
    scores = []
    for t in tiles:
        rel = sorted(t[k] / best[k] for k in range(n))
        scores.append(rel[n // 2])
    return scores


def pick_lucky(scores, keep):
    """Indexes of the frames to merge, sharpest first: at most `keep`, at least 2, and none much
    blurrier than the best (shaken frames hurt more than they help)."""
    order = sorted(range(len(scores)), key=lambda i: -scores[i])
    best = scores[order[0]] or 1.0
    chosen = [i for i in order if scores[i] >= 0.8 * best][:max(2, keep)]
    if len(chosen) < 2:
        chosen = order[:2]
    return chosen


# --------------------------------------------------------------------------- 2. exposure

def exposure_bias(path):
    """EV the camera applied (EXIF ExposureBiasValue), or None when it does not say."""
    try:
        with Image.open(path) as im:
            ex = im.getexif()
            v = ex.get_ifd(EXIF_IFD).get(TAG_EXPOSURE_BIAS)
            if v is None:
                v = ex.get(TAG_EXPOSURE_BIAS)
        return None if v is None else float(v)
    except Exception:
        return None


def _mean_luma(img):
    w, h = img.size
    return ImageStat.Stat(img.convert("L").resize((max(1, w // 16), max(1, h // 16)), Image.BOX)).mean[0]


# --------------------------------------------------------------------------- 3 + 4. merge

def _median(hist):
    total = sum(hist)
    acc = 0
    for i, n in enumerate(hist):
        acc += n
        if acc * 2 >= total:
            return i
    return 255


def agree_mask(ref_l, frame_l):
    """255 where the frame agrees with the reference within its noise, 0 where something moved.
    Returns (mask, limit used)."""
    diff = ImageChops.difference(ref_l, frame_l).filter(ImageFilter.BoxBlur(2))
    noise = _median(diff.histogram())                 # 4. most of the picture is static
    limit = max(4, 3 * noise)
    # soft edge between 1x and 1.5x the limit, then widened a little so moving edges stay out
    lut = [255 if v <= limit else 0 if v >= 1.5 * limit else int(255 * (1.5 * limit - v) / (0.5 * limit))
           for v in range(256)]
    mask = diff.point(lut).filter(ImageFilter.MinFilter(5))
    return mask, limit


def robust_merge(ref, frames, gains):
    """Float average of the reference and the frames (each multiplied by its gain), every frame
    weighted by its agree-mask. Returns (RGB image as three F planes, [limits], [static share])."""
    ref_l = ref.convert("L")
    acc = [p.convert("F") for p in ref.split()]
    wsum = Image.new("F", ref.size, 1.0)
    limits, shares = [], []
    for img, g in zip(frames, gains):
        if g != 1.0:
            img = img.point([min(255, int(v * g + 0.5)) for v in range(256)] * 3)
        mask, limit = agree_mask(ref_l, img.convert("L"))
        limits.append(limit)
        shares.append(round(ImageStat.Stat(mask).mean[0] / 255.0, 2))
        m = _math("a / 255.0", a=mask.convert("F"))
        planes = img.split()
        for c in range(3):
            acc[c] = _math("s + m * p", s=acc[c], m=m, p=planes[c].convert("F"))
        wsum = _math("w + m", w=wsum, m=m)
    acc = [_math("s / w", s=a, w=wsum) for a in acc]
    return acc, limits, shares


# --------------------------------------------------------------------------- 5. lift

def lift(planes, under_ev):
    """Brighten with the Zero-DCE curve on the brightness, keeping the colours. `under_ev`: how
    many EV the frames were taken darker; the dark parts of the picture get a little extra."""
    w, h = planes[0].size
    y = _math("(r * 0.299 + g * 0.587 + b * 0.114) / 255.0", r=planes[0], g=planes[1], b=planes[2])
    # local brightness: 1/32 size, blurred (8-bit: blurs need it), back to full size
    small = _math("v * 255.0", v=y).convert("L").resize((max(1, w // 32), max(1, h // 32)), Image.BOX)
    local = small.filter(ImageFilter.GaussianBlur(2)).resize((w, h), Image.BILINEAR)
    local = _math("v / 255.0", v=local.convert("F"))
    # per step: (1 + a)^8 = 2^under for the darks, plus up to 0.04 where the surroundings are dark
    base = (2.0 ** (max(0.0, under_ev) / LIFT_STEPS)) - 1.0
    a = _math("%f + 0.04 * ((0.35 - l) > 0) * (0.35 - l) / 0.35" % base, l=local)
    y2 = y
    for _ in range(LIFT_STEPS):
        y2 = _math("v + k * v * (1.0 - v)", v=y2, k=a)
    gain = _math("(n + 0.002) / (o + 0.002)", n=y2, o=y)
    return [_math("p * k", p=p, k=gain) for p in planes]


# --------------------------------------------------------------------------- 7. white balance

def night_white_balance(img, amount=WB_AMOUNT):
    """Partial grey-edge: the average edge is grey. Returns (image, gains)."""
    w, h = img.size
    small = img.resize((max(1, w // 8), max(1, h // 8)), Image.BOX)
    edges = [ImageStat.Stat(p.filter(ImageFilter.FIND_EDGES)).mean[0] for p in small.split()]
    if min(edges) < 0.5:
        return img, [1.0, 1.0, 1.0]
    grey = sum(edges) / 3.0
    gains = [1.0 + amount * (max(0.7, min(1.4, grey / e)) - 1.0) for e in edges]
    norm = 3.0 / sum(gains)                      # keep the brightness
    gains = [g * norm for g in gains]
    luts = []
    for g in gains:
        luts += [min(255, int(v * g + 0.5)) for v in range(256)]
    return img.point(luts), [round(g, 3) for g in gains]


# --------------------------------------------------------------------------- all together

def merge(paths, normal_ev=0.0, keep=4, align=None):
    """Merge night-shot photos. `align(list of paths)` -> (frames, exif, size, scale) lines them
    up to the first path. Returns (RGB image, exif bytes, report dict)."""
    report = {"taken": len(paths)}
    tiles = []
    for p in paths:
        with Image.open(p) as im:
            im.draft("RGB", (im.size[0] // 2, im.size[1] // 2))
            tiles.append(tile_sharpness(im.convert("RGB")))
    scored = sharpness_scores(tiles)
    order = pick_lucky(scored, keep)
    report["kept"] = len(order)
    report["sharpness"] = [round(s, 2) for s in scored]
    chosen = [paths[i] for i in order]                 # the sharpest is the reference
    frames, exif, _, _ = align(chosen)
    ref, others = frames[0], frames[1:]
    ref_mean = _mean_luma(ref)
    gains = [max(0.7, min(1.4, ref_mean / max(1.0, _mean_luma(f)))) for f in others]
    planes, limits, shares = robust_merge(ref, others, gains)
    report["noise_limits"] = limits
    report["static_share"] = shares
    bias = exposure_bias(chosen[0])
    under = max(0.0, min(2.0, normal_ev - bias)) if bias is not None else 0.0
    report["under_ev"] = round(under, 2)
    planes = lift(planes, under)
    out = Image.merge("RGB", [p.convert("L") for p in planes])     # F -> L clips to 0..255
    out, report["wb_gains"] = night_white_balance(out)
    for f in frames:
        f.close()
    return out, exif, report
