# FastShot - SPDX-License-Identifier: GPL-3.0-or-later
"""Experimental video recording from the camera's preview stream (0.4.0-50).

On the Xperia 10 III with Sailfish 5.2 the camera's own recording start fails in every app
(Camera2Client startRecordingL -22). The preview stream works, so this records that instead:
our own GStreamer pipeline, droidcamsrc's viewfinder pad -> a video encoder -> MP4, with the
microphone if an AAC encoder is there. QML releases its camera before start() and takes it
back after stop(). Nothing here was run on the phone when it was written: start() tries
several pipeline variants and remembers the first that plays.
"""
import glob
import os
import tempfile
import threading
import time

try:
    import pyotherside
except ImportError:          # tests
    pyotherside = None

# the app's own data folder under Sailjail (OrganizationName/ApplicationName)
STATE_FILE = os.path.expanduser("~/.local/share/harbour/fastshot/vfvideo-variant")
START_WAIT = 6.0             # seconds for one variant to reach PLAYING
STOP_WAIT = 6.0              # seconds for the MP4 to be finished after the end of stream
VIDEO_BITRATE = 12000000     # bits/s for 1080p

_lock = threading.Lock()
_rec = {"pipe": None, "path": "", "started": 0.0, "error": "", "variant": "", "watch": None}
_last = {"tried": [], "used": "", "error": ""}
_Gst = None


def _send(*args):
    if pyotherside is not None:
        pyotherside.send(*args)


def _gst():
    global _Gst
    if _Gst is None:
        import gi
        gi.require_version("Gst", "1.0")
        from gi.repository import Gst
        Gst.init(None)
        _Gst = Gst
    return _Gst


def _have(name):
    return _gst().ElementFactory.find(name) is not None


def _first(names):
    for n in names:
        if _have(n):
            return n
    return ""


def probe():
    """Which GStreamer parts this phone has (Camera info)."""
    try:
        _gst()
    except Exception as exc:
        return "GStreamer not usable from Python: %s" % exc
    parts = []
    for n in ("droidcamsrc", "droidvenc", "x264enc", "mp4mux", "h264parse", "pulsesrc", "jpegenc"):
        parts.append("%s %s" % (n, "yes" if _have(n) else "no"))
    parts.append("aac " + (_first(AAC) or "none"))
    text = ", ".join(parts)
    if _last["used"]:
        text += "; worked: " + _last["used"]
    elif _last["error"]:
        text += "; last error: " + _last["error"]
    return text


AAC = ("droidaenc", "avenc_aac", "voaacenc", "fdkaacenc", "faac")


PREVIEW_FPS = 5


def preview_pattern():
    return os.path.join(tempfile.gettempdir(), "fastshot-preview-%05d.jpg")


def _preview_branch(w, h):
    """A small copy for the screen (0.4.0-51): QML cannot show our pipeline directly, so a few
    JPEGs a second go to /tmp and QML shows the newest. Needs plain (not droid-memory) frames."""
    pw, ph = max(2, (w // 4) & ~1), max(2, (h // 4) & ~1)
    return ("queue leaky=downstream max-size-buffers=1 ! videorate drop-only=true ! videoscale ! "
            "videoconvert ! video/x-raw,format=I420,width=%d,height=%d,framerate=%d/1 ! "
            "jpegenc quality=70 ! multifilesink name=pv location=\"%s\" post-messages=true max-files=4 "
            % (pw, ph, PREVIEW_FPS, preview_pattern()))


def _variants(device, w, h, audio, preview=False):
    """(name, pipeline text without the file sink) in the order they are tried: with a preview
    first (when wanted), then the same without."""
    venc = []
    if _have("droidvenc"):
        venc.append(("droidvenc", "droidvenc name=venc"))
    if _have("x264enc"):
        venc.append(("x264enc", "videoconvert ! x264enc name=venc speed-preset=ultrafast tune=zerolatency "
                                "bitrate=%d" % (VIDEO_BITRATE // 1000)))
    caps = [
        ("droidmem", "video/x-raw(memory:DroidMediaQueueBuffer),width=%d,height=%d ! " % (w, h)),
        ("raw", "video/x-raw,width=%d,height=%d ! " % (w, h)),
        ("any", ""),
    ]
    aenc = _first(AAC) if audio else ""
    can_preview = preview and _have("jpegenc") and _have("multifilesink") and _have("videoscale")
    out = []
    for mode in (2, 1):                        # 2 = video mode, 1 = image mode
        for cname, cap in caps:
            for vname, vtext in venc:
                if vname == "x264enc" and cname == "droidmem":
                    continue                   # software encoder cannot read the droid buffers
                src = "droidcamsrc name=src camera-device=%d mode=%d src.vfsrc ! %s" % (device, mode, cap)
                enc = "queue ! %s ! h264parse name=parse ! queue ! mux. " % vtext
                looks = [(False, src + enc)]
                if can_preview and cname != "droidmem":   # droid memory cannot be scaled here
                    looks.insert(0, (True, src + "tee name=t t. ! " + enc + "t. ! " + _preview_branch(w, h)))
                for pv, video in looks:
                    name = "mode %d, %s caps, %s%s" % (mode, cname, vname, ", preview" if pv else "")
                    if aenc:
                        audio_part = ("pulsesrc ! queue ! audioconvert ! audioresample ! %s ! queue ! mux. "
                                      % aenc)
                        out.append((name + ", " + aenc, video + audio_part))
                    out.append((name + ", no sound", video))
    out.sort(key=lambda v: 0 if ", preview" in v[0] else 1)     # stable: the rest keeps its order
    return out


def _load_variant():
    try:
        with open(STATE_FILE) as f:
            return f.read().strip()
    except OSError:
        return ""


def _save_variant(name):
    try:
        os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
        with open(STATE_FILE, "w") as f:
            f.write(name)
    except OSError:
        pass


def _bus_error(pipe, timeout):
    """Wait up to `timeout` s for PLAYING; return "" when playing, else the error text."""
    Gst = _gst()
    bus = pipe.get_bus()
    end = time.time() + timeout
    mask = Gst.MessageType.ERROR | Gst.MessageType.STATE_CHANGED
    while time.time() < end:
        msg = bus.timed_pop_filtered(200 * Gst.MSECOND, mask)
        if msg is None:
            continue
        if msg.type == Gst.MessageType.ERROR:
            err, dbg = msg.parse_error()
            return "%s (%s)" % (err.message, msg.src.get_name() if msg.src else "?")
        if msg.src == pipe:
            _, new, _ = msg.parse_state_changed()
            if new == Gst.State.PLAYING:
                return ""
    return "did not start within %d s" % timeout


def _tag_rotation(pipe, rotation):
    """The MP4 says how to turn the picture, as the photos' EXIF does (same numbers)."""
    if not rotation:
        return
    Gst = _gst()
    try:
        tags = Gst.TagList.new_from_string('taglist, image-orientation=(string)"rotate-%d"' % rotation)
        parse = pipe.get_by_name("parse")
        if tags is not None and parse is not None:
            parse.get_static_pad("src").push_event(Gst.Event.new_tag(tags))
    except Exception as exc:
        print("FastShot stream video: rotation tag failed: %s" % exc)


def _watch(pipe):
    """Passes each new preview picture to QML ("stream_preview") and reports an error while
    recording (QML then stops and takes its camera back)."""
    Gst = _gst()
    bus = pipe.get_bus()
    while True:
        with _lock:
            if _rec["pipe"] is not pipe:
                return
        msg = bus.timed_pop_filtered(300 * Gst.MSECOND, Gst.MessageType.ERROR | Gst.MessageType.ELEMENT)
        if msg is None:
            continue
        if msg.type == Gst.MessageType.ELEMENT:
            s = msg.get_structure()
            if s is not None and s.get_name() == "GstMultiFileSink":
                name = s.get_string("filename")
                if name:
                    _send("stream_preview", name)
            continue
        err, _ = msg.parse_error()
        with _lock:
            if _rec["pipe"] is not pipe:
                return
            _rec["error"] = err.message
        _send("stream_error", err.message)
        return


def _clear_previews():
    for f in glob.glob(preview_pattern().replace("%05d", "*")):
        try:
            os.remove(f)
        except OSError:
            pass


def start(path, device, width, height, rotation=0, audio=True, preview=True):
    """Start recording to `path`. Returns ["", variant] on success, [error, ""] otherwise.
    The variant's name contains "preview" when small pictures for the screen are coming."""
    with _lock:
        if _rec["pipe"] is not None:
            return ["already recording", ""]
    try:
        Gst = _gst()
    except Exception as exc:
        _last["error"] = "no GStreamer: %s" % exc
        return [_last["error"], ""]
    if not _have("droidcamsrc") or not _have("mp4mux") or not _have("h264parse"):
        _last["error"] = "missing GStreamer parts (" + probe() + ")"
        return [_last["error"], ""]
    _clear_previews()
    variants = _variants(int(device), int(width), int(height), bool(audio), bool(preview))
    if not variants:
        _last["error"] = "no H.264 encoder"
        return [_last["error"], ""]
    known = _load_variant()
    variants.sort(key=lambda v: 0 if v[0] == known else 1)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    _last["tried"] = []
    error = ""
    for name, text in variants:
        try:
            pipe = Gst.parse_launch(text + "mp4mux name=mux ! filesink location=\"%s\"" % path)
        except Exception as exc:
            error = "%s: %s" % (name, exc)
            _last["tried"].append(error)
            continue
        venc = pipe.get_by_name("venc")
        if venc is not None and venc.find_property("target-bitrate") is not None:
            venc.set_property("target-bitrate", VIDEO_BITRATE)
        pipe.set_state(Gst.State.PLAYING)
        _tag_rotation(pipe, int(rotation))
        problem = _bus_error(pipe, START_WAIT)
        if problem == "":
            with _lock:
                _rec.update(pipe=pipe, path=path, started=time.time(), error="", variant=name)
            _last["used"] = name
            _last["error"] = ""
            _save_variant(name)
            t = threading.Thread(target=_watch, args=(pipe,), daemon=True)
            t.start()
            print("FastShot stream video: recording with " + name)
            return ["", name]
        error = "%s: %s" % (name, problem)
        _last["tried"].append(error)
        print("FastShot stream video: " + error)
        pipe.set_state(Gst.State.NULL)
        time.sleep(0.3)                       # let the camera close before the next try
        try:
            os.remove(path)
        except OSError:
            pass
    _last["error"] = error
    return [error, ""]


def stop():
    """End the recording. Returns [path, ""] when the file is there, else ["", error]."""
    with _lock:
        pipe, path, err = _rec["pipe"], _rec["path"], _rec["error"]
        _rec.update(pipe=None, path="", error="")
    if pipe is None:
        return ["", "not recording"]
    Gst = _gst()
    if not err:
        pipe.send_event(Gst.Event.new_eos())          # mp4mux writes its index at the end
        bus = pipe.get_bus()
        msg = bus.timed_pop_filtered(int(STOP_WAIT * 1000) * Gst.MSECOND,
                                     Gst.MessageType.EOS | Gst.MessageType.ERROR)
        if msg is None:
            err = "the file was not finished in time"
        elif msg.type == Gst.MessageType.ERROR:
            err = msg.parse_error()[0].message
    pipe.set_state(Gst.State.NULL)
    _clear_previews()
    ok = os.path.exists(path) and os.path.getsize(path) > 0
    if not ok:
        return ["", err or "no file was written"]
    return [path, err]


def recording_seconds():
    with _lock:
        return time.time() - _rec["started"] if _rec["pipe"] is not None else -1
