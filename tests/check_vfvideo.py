"""Off-device check of vfvideo's pipeline choice (the phone's elements are faked).
Run: python tests/check_vfvideo.py"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import vfvideo  # noqa: E402

have = {"droidcamsrc", "droidvenc", "mp4mux", "h264parse", "pulsesrc", "avenc_aac"}
vfvideo._have = lambda n: n in have
v = vfvideo._variants(0, 1920, 1080, True)
names = [n for n, _ in v]
assert names[0] == "mode 2, droidmem caps, droidvenc, avenc_aac", names[0]
assert all("x264enc" not in n for n in names)
assert "src.vfsrc ! video/x-raw(memory:DroidMediaQueueBuffer),width=1920,height=1080 ! queue ! droidvenc" in v[0][1]
assert "pulsesrc" in v[0][1] and "pulsesrc" not in v[1][1]       # each variant also without sound
assert len(v) == 2 * 3 * 2, len(v)

have.add("x264enc")
names = [n for n, _ in vfvideo._variants(1, 1280, 720, False)]
assert not any("droidmem caps, x264enc" in n for n in names)
assert all(n.endswith("no sound") for n in names)

have.discard("droidvenc")
have.discard("x264enc")
assert vfvideo._variants(0, 1920, 1080, True) == []
print("VFVIDEO_OK", len(v), "variants")
