"""Off-device check of vfvideo's pipeline choice (the phone's elements are faked).
Run: python tests/check_vfvideo.py"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import vfvideo  # noqa: E402

have = {"droidcamsrc", "droidvenc", "mp4mux", "h264parse", "pulsesrc", "avenc_aac"}
vfvideo._have = lambda n: n in have
vfvideo._soft.update(tried=True, lib=None)          # own encoder: see below


def _old(variants):
    """The viewfinder -> droidvenc ways of 0.4.0-50..56 (vidsrc/openh264 ones come first, -57)."""
    return [(n, t) for n, t in variants if not n.startswith("vidsrc") and "openh264" not in n]


# without the preview parts: as in 0.4.0-50
v = _old(vfvideo._variants(0, 1920, 1080, True, preview=True))
names = [n for n, _ in v]
assert names[0] == "mode 2, droidmem caps, droidvenc, avenc_aac", names[0]
assert all("x264enc" not in n and "preview" not in n for n in names)
assert "src.vfsrc ! video/x-raw(memory:DroidMediaQueueBuffer),width=1920,height=1080 ! queue ! droidvenc" in v[0][1]
assert "pulsesrc" in v[0][1] and "pulsesrc" not in v[1][1]       # each variant also without sound
assert len(v) == 2 * 3 * 2, len(v)

# with them: the preview variants come first, never with droid memory
have.update({"jpegenc", "multifilesink", "videoscale"})
v = _old(vfvideo._variants(0, 1920, 1440, True, preview=True))
names = [n for n, _ in v]
assert names[0] == "mode 2, raw caps, droidvenc, preview, avenc_aac", names[0]
pv = [n for n in names if "preview" in n]
assert len(pv) == 2 * 2 * 2 and names[:len(pv)] == pv
assert not any("droidmem" in n for n in pv)
assert "width=480,height=360,framerate=5/1" in v[0][1] and "tee name=t" in v[0][1]
assert len(v) == 2 * 3 * 2 + len(pv)
assert all("preview" not in n for n, _ in vfvideo._variants(0, 1920, 1080, True, preview=False))

assert "snapvalve" not in v[0][1]                         # no valve/appsink: no photo branch
have.update({"valve", "appsink"})
v = _old(vfvideo._variants(0, 1920, 1440, True, preview=True))
assert "valve name=snapvalve drop=true" in v[0][1] and "appsink name=snapsink" in v[0][1]
assert all("snapvalve" not in t for n, t in v if "preview" not in n)

# 0.4.0-57: the recording output first, then the own encoder (when its library loads)
full = vfvideo._variants(0, 1920, 1440, True, preview=True)
assert full[0][0] == "vidsrc, droidvenc, preview, avenc_aac", full[0][0]
assert "src.vidsrc ! queue ! droidvenc name=venc" in full[0][1] and "camera-device=0 mode=2 " in full[0][1]
assert not any("openh264" in n for n, _ in full)
have.add("appsrc")
vfvideo._soft.update(lib=object())
full = vfvideo._variants(0, 1920, 1440, True, preview=True)
soft = [n for n, _ in full if "openh264" in n]
assert soft and soft[0] == "mode 2, openh264 960p, preview, avenc_aac", soft     # 0.4.0-61
st = dict(full)[soft[0]]
assert "appsink name=frames" in st and "appsrc name=h264src" in st and "src.vfsrc ! video/x-raw,width=1280,height=960 ! " in st
assert "width=1280,height=960 ! videoconvert ! video/x-raw,format=I420" in dict(full)["mode 2, openh264 scaled, preview, avenc_aac"]
assert vfvideo.video_turn(270) == 90 and vfvideo.video_turn(90) == 270 and vfvideo.video_turn(180) == 180
assert [n for n, _ in full].index(soft[-1]) < len(full) - len(_old(full))
vfvideo._soft.update(lib=None)

# fast burst: image mode and raw caps first, preview first
b = vfvideo._burst_variants(0, 1920, 1440, "/x/FB_%04d.jpg")
assert [n for n, _ in b][0] == "mode 1, raw caps, preview", b[0][0]
assert len(b) == 8 and "framerate=10/1 ! jpegenc quality=90 ! multifilesink name=burst" in b[0][1]

# EXIF orientation without re-encoding
import io  # noqa: E402
from PIL import Image  # noqa: E402
buf = io.BytesIO()
Image.new("RGB", (40, 20), (200, 10, 10)).save(buf, "JPEG")
for rot, want in ((90, 6), (180, 3), (270, 8)):
    im = Image.open(io.BytesIO(vfvideo.with_orientation(buf.getvalue(), rot)))
    assert im.getexif().get(0x0112) == want, (rot, im.getexif())
    assert im.size == (40, 20) and im.convert("RGB").getpixel((5, 5))[0] > 150
assert vfvideo.with_orientation(buf.getvalue(), 0) == buf.getvalue()

have.add("x264enc")
names = [n for n, _ in _old(vfvideo._variants(1, 1280, 720, False))]
assert not any("droidmem caps, x264enc" in n for n in names)
assert all(n.endswith("no sound") for n in names)

have.discard("droidvenc")
have.discard("x264enc")
assert vfvideo._variants(0, 1920, 1080, True) == []
print("VFVIDEO_OK")
