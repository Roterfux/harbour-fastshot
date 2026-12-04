"""Off-device check of vfvideo's pipeline choice (the phone's elements are faked).
Run: python tests/check_vfvideo.py"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import vfvideo  # noqa: E402

have = {"droidcamsrc", "droidvenc", "mp4mux", "h264parse", "pulsesrc", "avenc_aac"}
vfvideo._have = lambda n: n in have

# without the preview parts: as in 0.4.0-50
v = vfvideo._variants(0, 1920, 1080, True, preview=True)
names = [n for n, _ in v]
assert names[0] == "mode 2, droidmem caps, droidvenc, avenc_aac", names[0]
assert all("x264enc" not in n and "preview" not in n for n in names)
assert "src.vfsrc ! video/x-raw(memory:DroidMediaQueueBuffer),width=1920,height=1080 ! queue ! droidvenc" in v[0][1]
assert "pulsesrc" in v[0][1] and "pulsesrc" not in v[1][1]       # each variant also without sound
assert len(v) == 2 * 3 * 2, len(v)

# with them: the preview variants come first, never with droid memory
have.update({"jpegenc", "multifilesink", "videoscale"})
v = vfvideo._variants(0, 1920, 1440, True, preview=True)
names = [n for n, _ in v]
assert names[0] == "mode 2, raw caps, droidvenc, preview, avenc_aac", names[0]
pv = [n for n in names if "preview" in n]
assert len(pv) == 2 * 2 * 2 and names[:len(pv)] == pv
assert not any("droidmem" in n for n in pv)
assert "width=480,height=360,framerate=5/1" in v[0][1] and "tee name=t" in v[0][1]
assert len(v) == 2 * 3 * 2 + len(pv)
assert all("preview" not in n for n, _ in vfvideo._variants(0, 1920, 1080, True, preview=False))

have.add("x264enc")
names = [n for n, _ in vfvideo._variants(1, 1280, 720, False)]
assert not any("droidmem caps, x264enc" in n for n in names)
assert all(n.endswith("no sound") for n in names)

have.discard("droidvenc")
have.discard("x264enc")
assert vfvideo._variants(0, 1920, 1080, True) == []
print("VFVIDEO_OK")
