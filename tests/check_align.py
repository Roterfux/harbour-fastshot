"""Stack alignment must be pixel-exact at full size (0.4.0-53). Run: python tests/check_align.py"""
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
from PIL import Image, ImageChops, ImageFilter  # noqa: E402
import camworker  # noqa: E402

W, H = 4000, 3000
base = Image.effect_noise((W // 8, H // 8), 60).resize((W, H), Image.BICUBIC)   # blotchy texture
base = Image.merge("RGB", (base, base.point(lambda v: v // 2 + 40), base.point(lambda v: 255 - v)))
d = tempfile.mkdtemp()
paths = []
shifts = [(0, 0), (13, -7), (-22, 31), (5, 4)]
for i, (sx, sy) in enumerate(shifts):
    im = ImageChops.offset(base, -sx, -sy)          # frame i is the scene moved by -shift
    noise = Image.effect_noise((W, H), 25).convert("RGB")
    im = Image.blend(im, noise, 0.15)
    p = os.path.join(d, "F%d.jpg" % i)
    im.save(p, quality=90)
    paths.append(p)

t = time.time()
frames, _, _, _ = camworker._align_and_open(paths)
print("aligned %d frames in %.1f s" % (len(frames), time.time() - t))
ref = frames[0].convert("L").crop((500, 500, 3500, 2500))
for i, f in enumerate(frames[1:], 1):
    diff = ImageChops.difference(ref, f.convert("L").crop((500, 500, 3500, 2500)))
    m = sum(i2 * n for i2, n in enumerate(diff.histogram())) / float(3000 * 2000)
    print("frame %d shift %s: mean diff after align %.1f" % (i, shifts[i], m))
    assert m < 12, m          # noise alone gives ~8-9; one pixel off gives far more on this texture
print("ALIGN_OK")
