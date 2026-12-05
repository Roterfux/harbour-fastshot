"""Night merge (0.4.0-54) on synthetic dark frames. Run: python tests/check_nightmerge.py"""
import json
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageStat  # noqa: E402
import camworker  # noqa: E402
import nightmerge  # noqa: E402

W, H = 3000, 2000
tex = Image.effect_noise((W // 10, H // 10), 70).resize((W, H), Image.BICUBIC)
scene = Image.merge("RGB", (tex.point(lambda v: v // 5 + 12),           # dark, orange cast
                            tex.point(lambda v: v // 7 + 8),
                            tex.point(lambda v: v // 10 + 5)))
d = tempfile.mkdtemp()
shifts = [(0, 0), (9, -5), (-14, 7), (4, 11), (-6, -3), (2, 2)]
paths = []
ex = Image.Exif()
ex.get_ifd(0x8769)[0x9204] = -1.0                 # taken 1 EV darker
for i, (sx, sy) in enumerate(shifts):
    im = ImageChops.offset(scene, -sx, -sy)
    if i in (1, 3):                               # someone walks through: a bright box moves
        ImageDraw.Draw(im).rectangle((1000 + 300 * i, 800, 1200 + 300 * i, 1100), fill=(200, 190, 180))
    if i == 4:
        im = im.filter(ImageFilter.GaussianBlur(4))   # a shaken frame
    noise = Image.merge("RGB", [Image.effect_noise((W, H), 9).point(lambda v: v - 128 + 128) for _ in range(3)])
    im = ImageChops.add(im, ImageChops.subtract(noise, Image.new("RGB", (W, H), (128, 128, 128))), 1, 0)
    im = ImageChops.subtract(im, ImageChops.subtract(Image.new("RGB", (W, H), (128, 128, 128)), noise))
    p = os.path.join(d, "N%d.jpg" % i)
    im.save(p, quality=92, exif=ex.tobytes())
    paths.append(p)

single = Image.open(paths[0]).convert("L").crop((200, 200, 900, 700))
t = time.time()
out, report = camworker.night_merge(paths, d, 0.0, 4)
print("merged in %.1f s: %s" % (time.time() - t, report))
r = json.loads(report)
res = Image.open(out)
assert r["taken"] == 6 and r["kept"] == 4, r
assert r["sharpness"][4] == min(r["sharpness"]), "the shaken frame must score lowest"
assert r["under_ev"] == 1.0, r

# noise: residual against a blurred copy, single frame vs result (lift removed by scaling)
def resid(img):
    return ImageStat.Stat(ImageChops.difference(img, img.filter(ImageFilter.GaussianBlur(3)))).stddev[0]
res_l = res.convert("L").crop((200, 200, 900, 700))
gain = ImageStat.Stat(res_l).mean[0] / ImageStat.Stat(single).mean[0]
print("brightness x%.2f, noise single %.2f, merged (scaled back) %.2f" % (gain, resid(single), resid(res_l) / gain))
assert 1.5 < gain < 2.6, gain
assert resid(res_l) / gain < 0.75 * resid(single)

# ghosts: the moving box must not show up faintly in the result
for i in (1, 3):
    box = res.convert("L").crop((1050 + 300 * i, 850, 1150 + 300 * i, 1050))
    around = res.convert("L").crop((1050 + 300 * i, 1200, 1150 + 300 * i, 1400))
    print("box %d: %.1f vs around %.1f" % (i, ImageStat.Stat(box).mean[0], ImageStat.Stat(around).mean[0]))
    assert ImageStat.Stat(box).mean[0] < ImageStat.Stat(around).mean[0] + 15

# white balance moved towards grey
m = ImageStat.Stat(res.resize((300, 200))).mean
print("result means r g b", [round(v) for v in m])
assert m[0] / m[2] < 2.4
assert not [f for f in os.listdir(d) if f.startswith("N") and f != os.path.basename(out)]
print("NIGHTMERGE_OK")
