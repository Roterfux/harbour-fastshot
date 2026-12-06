"""0.4.0-57: stream video through FastShot's own openh264 encoder, on the PC: a test picture
stands in for the camera. Needs build/host/libfsh264.so (sh tools/build-h264.sh host).
Run: python3 tests/check_softh264.py"""
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["FASTSHOT_H264_LIB"] = os.path.join(HERE, "..", "build", "host", "libfsh264.so")
sys.path.insert(0, os.path.join(HERE, "..", "python"))
import vfvideo  # noqa: E402

Gst = vfvideo._gst()
real_have = vfvideo._have
vfvideo._have = lambda n: n == "droidcamsrc" or real_have(n)
vfvideo._set_src_props = lambda pipe, device, mode: None
real_parse = Gst.parse_launch


def fake_parse(text):
    assert "droidcamsrc name=src src.vfsrc ! " in text, text
    text = text.replace("droidcamsrc name=src src.vfsrc ! ",
                        "videotestsrc name=src is-live=true pattern=ball ! "
                        "video/x-raw,format=NV21,width=1920,height=1440,framerate=30/1 ! ")
    return real_parse(text)


Gst.parse_launch = fake_parse
assert vfvideo._soft_lib() is not None, "build/host/libfsh264.so missing"

d = tempfile.mkdtemp()
path = os.path.join(d, "VID_test.mp4")
err, name = vfvideo.start(path, 0, 1920, 1440, rotation=90, audio=False, preview=True)
assert err == "", err
assert "openh264" in name and "preview" in name, name
time.sleep(3.0)
snap = vfvideo.snap(d)
assert snap[1] == "", snap
out, why = vfvideo.stop()
print("used:", vfvideo._last["used"])
assert out == path, (out, why)
size = os.path.getsize(path)
# read it back (no H.264 decoder on this PC: demux + parse only)
rd = real_parse('filesrc location="%s" ! qtdemux ! h264parse name=p ! fakesink name=f' % path)
count = [0, 0]


def counted(pad, info):
    count[0] += 1
    count[1] = max(count[1], info.get_buffer().pts)
    return Gst.PadProbeReturn.OK


rd.get_by_name("f").get_static_pad("sink").add_probe(Gst.PadProbeType.BUFFER, counted)
rd.set_state(Gst.State.PLAYING)
rd.get_bus().timed_pop_filtered(10 * Gst.SECOND, Gst.MessageType.EOS | Gst.MessageType.ERROR)
caps = rd.get_by_name("p").get_static_pad("src").get_current_caps().to_string()
rd.set_state(Gst.State.NULL)
dur = count[1] / Gst.SECOND
print("%d bytes, %d frames, last at %.2f s, %s" % (size, count[0], dur, caps[:120]))
assert count[0] > 40
assert size > 20000
assert "video/x-h264" in caps and "width=(int)1280" in caps, caps     # 0.4.0-61: at most 1280 wide
assert 2.0 < dur < 5.0, dur
print("SOFTH264_OK")
