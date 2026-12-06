# FastShot - SPDX-License-Identifier: GPL-3.0-or-later
"""Experimental recording from the camera's preview stream (0.4.0-50 .. -52).

On the Xperia 10 III with Sailfish 5.2 the camera's own recording start fails in every app
(Camera2Client startRecordingL -22). The preview stream works, so FastShot runs its own
GStreamer pipeline on droidcamsrc's viewfinder pad instead. QML releases its camera first and
takes it back afterwards. One pipeline at a time:

  video  start()/stop(): -> H.264 encoder -> MP4 (+ microphone if an AAC encoder is there);
         snap() saves the current frame as a photo while recording (-52)
  burst  burst_start()/burst_stop(): full preview frames as JPEGs, BURST_FPS a second (-52)

Both send a small picture for the screen about 5 times a second ("stream_preview"). Nothing here
was run on the phone when it was written: each start tries several pipeline variants and
remembers the first that plays.
"""
import glob
import os
import re
import struct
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
PREVIEW_FPS = 5
BURST_FPS = 10               # full-size JPEGs a second in a fast burst (software JPEG encoder)
AAC = ("droidaenc", "avenc_aac", "voaacenc", "fdkaacenc", "faac")

_lock = threading.Lock()
_rec = {"pipe": None, "kind": "", "path": "", "started": 0.0, "error": "", "variant": "",
        "pattern": "", "rotation": 0, "frames": 0}
_last = {"tried": [], "used": "", "error": ""}
_Gst = None


def _send(*args):
    if pyotherside is not None:
        pyotherside.send(*args)


LOG_FILE = os.path.join(os.path.dirname(STATE_FILE), "stream.log")   # 0.4.0-58: what happened


def note(text, fresh=False):
    """One timed line in stream.log (QML calls it too); fresh=True starts the file anew."""
    try:
        os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)
        with open(LOG_FILE, "w" if fresh else "a") as f:
            f.write("%s %s\n" % (time.strftime("%H:%M:%S"), text))
    except OSError:
        pass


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


def _template_caps(element, pad):
    """The caps a pad template of an element allows, short (Camera info: why a link fails)."""
    try:
        factory = _gst().ElementFactory.find(element)
        if factory is None:
            return ""
        for t in factory.get_static_pad_templates():
            if t.name_template == pad:
                text = t.get_caps().to_string()
                return text if len(text) < 400 else text[:400] + "..."
    except Exception as exc:
        return "? (%s)" % exc
    return ""


def probe():
    """Which GStreamer parts this phone has (Camera info)."""
    try:
        _gst()
    except Exception as exc:
        return "GStreamer not usable from Python: %s" % exc
    parts = []
    for n in ("droidcamsrc", "droidvenc", "x264enc", "mp4mux", "h264parse", "pulsesrc", "jpegenc",
              "valve", "appsink"):
        parts.append("%s %s" % (n, "yes" if _have(n) else "no"))
    parts.append("aac " + (_first(AAC) or "none"))
    if _have("droidcamsrc"):
        parts.append("droidcamsrc properties: " + _src_props())
    for name, pad in (("droidcamsrc", "vfsrc"), ("droidvenc", "sink")):
        caps = _template_caps(name, pad)
        if caps:
            parts.append("%s %s takes %s" % (name, pad, caps))
    text = ", ".join(parts)
    if _last["used"]:
        text += "; worked: " + _last["used"]
    elif _last["error"]:
        text += "; last error: " + _last["error"]
    return text


# --------------------------------------------------------------------------- pipeline parts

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


def _snap_branch():
    """Photo while recording (0.4.0-52): closed valve; snap() opens it for one full frame."""
    return ("queue leaky=downstream max-size-buffers=1 ! valve name=snapvalve drop=true ! "
            "videoconvert ! jpegenc quality=92 ! appsink name=snapsink max-buffers=1 drop=true "
            "sync=false async=false ")


def _can_preview():
    return _have("jpegenc") and _have("multifilesink") and _have("videoscale")


def _variants(device, w, h, audio, preview=False):
    """Video: (name, pipeline text without the file sink) in the order they are tried, with a
    preview (and the photo branch) first when wanted, then the same without."""
    venc = []
    if _have("droidvenc"):
        venc.append(("droidvenc", "droidvenc name=venc"))
    if _have("x264enc"):
        venc.append(("x264enc", "videoconvert ! x264enc name=venc speed-preset=ultrafast tune=zerolatency "
                                "bitrate=%d" % (VIDEO_BITRATE // 1000)))
    if _have("openh264enc"):
        venc.append(("openh264enc", "videoconvert ! openh264enc name=venc bitrate=%d" % VIDEO_BITRATE))
    caps = [
        ("droidmem", "video/x-raw(memory:DroidMediaQueueBuffer),width=%d,height=%d ! " % (w, h)),
        ("raw", "video/x-raw,width=%d,height=%d ! " % (w, h)),
        ("any", ""),
    ]
    # (0.4.0-55 tried converted frames for droidvenc: it only takes DroidVideoMetaData, i.e. the
    # camera's recording output - see _vidsrc_variants - so those are gone again in -57)
    aenc = _first(AAC) if audio else ""
    can_preview = preview and _can_preview()
    can_snap = can_preview and _have("valve") and _have("appsink")
    out = []
    for mode in (2, 1):                        # 2 = video mode, 1 = image mode
        for cname, cap in caps:
            for vname, vtext in venc:
                if vname != "droidvenc" and (cname == "droidmem" or "converted" in cname):
                    continue                   # software encoders convert themselves
                src = "droidcamsrc name=src camera-device=%d mode=%d src.vfsrc ! %s" % (device, mode, cap)
                enc = "queue ! %s ! h264parse name=parse ! queue ! mux. " % vtext
                looks = [(False, src + enc)]
                if can_preview and cname != "droidmem":   # droid memory cannot be scaled here
                    extra = "t. ! " + _preview_branch(w, h) + ("t. ! " + _snap_branch() if can_snap else "")
                    looks.insert(0, (True, src + "tee name=t t. ! " + enc + extra))
                for pv, video in looks:
                    name = "mode %d, %s caps, %s%s" % (mode, cname, vname, ", preview" if pv else "")
                    if aenc:
                        audio_part = ("pulsesrc ! queue ! audioconvert ! audioresample ! %s ! queue ! mux. "
                                      % aenc)
                        out.append((name + ", " + aenc, video + audio_part))
                    out.append((name + ", no sound", video))
    out.sort(key=lambda v: 0 if ", preview" in v[0] else 1)     # stable: the rest keeps its order
    # 0.4.0-64: the recording-output ways (_vidsrc_variants) are no longer tried: on the phone
    # they never gave frames, and in -63 the third one hung the camera (no preview, no Stop, no
    # photos). The own encoder comes first.
    first = _soft_variants(device, w, h, aenc, can_preview, can_snap)
    return first + out


def _audio_part(aenc):
    return ("pulsesrc name=asrc ! queue ! audioconvert ! audioresample ! %s ! queue ! mux. " % aenc) if aenc else ""


def _with_audio(out, name, video, aenc):
    if aenc:
        out.append((name + ", " + aenc, video + _audio_part(aenc)))
    out.append((name + ", no sound", video))


def _vidsrc_variants(device, w, h, aenc, can_preview, can_snap):
    """0.4.0-57: the camera's own recording output (vidsrc) straight into droidvenc, in our own
    pipeline. Most likely fails like the camera app's recording (-22): then no frames come and
    the next way is tried."""
    if not _have("droidvenc"):
        return []
    src = "droidcamsrc name=src camera-device=%d mode=2 " % device
    enc = "src.vidsrc ! queue ! droidvenc name=venc ! h264parse name=parse ! queue ! mux. "
    out = []
    if can_preview:
        extra = "t. ! " + _snap_branch() if can_snap else ""
        _with_audio(out, "vidsrc, droidvenc, preview",
                    src + "src.vfsrc ! tee name=t t. ! " + _preview_branch(w, h) + extra + enc, aenc)
    _with_audio(out, "vidsrc, droidvenc",
                src + "src.vfsrc ! queue leaky=downstream max-size-buffers=1 ! fakesink sync=false " + enc, aenc)
    return out


def _soft_variants(device, w, h, aenc, can_preview, can_snap):
    """0.4.0-57: viewfinder frames -> FastShot's own openh264 encoder (lib/libfsh264.so, fed from
    Python) -> appsrc -> MP4. The phone has no software H.264 encoder in GStreamer."""
    if _soft_lib() is None or not (_have("appsink") and _have("appsrc")):
        return []
    sw, sh = soft_size(w, h)
    # 0.4.0-61: scale first (fewer pixels to convert), then I420 for the encoder
    frames = ("queue leaky=downstream max-size-buffers=1 ! videoscale ! video/x-raw,width=%d,height=%d ! "
              "videoconvert ! video/x-raw,format=I420 ! appsink name=frames max-buffers=1 drop=true "
              "sync=false " % (sw, sh))
    enc = ("appsrc name=h264src is-live=true format=time do-timestamp=false "
           "caps=video/x-h264,stream-format=byte-stream,alignment=au ! h264parse name=parse ! queue ! mux. ")
    out = []
    # 0.4.0-61: 1080p ran at about 18 fps on the phone: first ask the camera for the smaller
    # size itself, else take its frames and scale them down
    # (0.4.0-63: the scaling way has its own name, so the remembered -57..-62 way does not keep
    # the camera-size way from ever being tried)
    # 0.4.0-64: the way that worked on the phone (camera's size, scaled here, 22 fps) first; the
    # camera-gives-720p way only after it (not tried on the phone yet)
    cams = [(" scaled", ""), (" %dp" % sh, "video/x-raw,width=%d,height=%d ! " % (sw, sh))] if (sw, sh) != (w, h) else [("", "")]
    for mode in (2, 1):
        for tag, cap in cams:
            src = "droidcamsrc name=src camera-device=%d mode=%d src.vfsrc ! %s" % (device, mode, cap)
            pw, ph = (sw, sh) if cap else (w, h)
            if can_preview:
                extra = "t. ! " + _snap_branch() if can_snap else ""
                _with_audio(out, "mode %d, openh264%s, preview" % (mode, tag),
                            src + "tee name=t t. ! " + frames + "t. ! " + _preview_branch(pw, ph) + extra + enc, aenc)
            _with_audio(out, "mode %d, openh264%s" % (mode, tag), src + frames + enc, aenc)
    out.sort(key=lambda v: 0 if ", preview" in v[0] else 1)
    return out


SOFT_MAX_W = 1280            # 0.4.0-61: own encoder's largest width (1080p was too slow)


def soft_size(w, h):
    """The size the own encoder records at: at most SOFT_MAX_W wide, even numbers."""
    if w <= SOFT_MAX_W:
        return w, h
    return SOFT_MAX_W, int(round(h * SOFT_MAX_W / float(w))) & ~1


# --------------------------------------------------------------------------- own H.264 encoder

_soft = {"lib": None, "tried": False}


def _soft_lib():
    """lib/libfsh264.so next to the python folder (FASTSHOT_H264_LIB for the tests), or None."""
    if _soft["tried"]:
        return _soft["lib"]
    _soft["tried"] = True
    import ctypes
    path = os.environ.get("FASTSHOT_H264_LIB") or os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "lib", "libfsh264.so")
    try:
        lib = ctypes.CDLL(path)
        lib.fsh_open.restype = ctypes.c_void_p
        lib.fsh_open.argtypes = [ctypes.c_int] * 5
        lib.fsh_encode.restype = ctypes.c_int
        lib.fsh_encode.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_longlong, ctypes.c_int,
                                   ctypes.c_void_p, ctypes.c_int]
        lib.fsh_close.argtypes = [ctypes.c_void_p]
        _soft["lib"] = lib
    except (OSError, AttributeError) as exc:
        print("FastShot stream video: no own H.264 encoder: %s" % exc)
    return _soft["lib"]


class _SoftEncoder:
    """Pulls I420 frames from the "frames" appsink, encodes them, pushes them to "h264src"."""

    def __init__(self, pipe, w, h):
        import ctypes
        self.pipe, self.w, self.h = pipe, w, h
        lib = _soft_lib()
        threads = max(1, min(4, os.cpu_count() or 1))
        rate = int(VIDEO_BITRATE * (w * h) / (1920.0 * 1080))
        self.handle = lib.fsh_open(w, h, 30, rate, threads)
        if not self.handle:
            raise RuntimeError("openh264 would not start for %dx%d" % (w, h))
        self.out = ctypes.create_string_buffer(w * h * 2)
        self.stop_flag = threading.Event()
        self.close_lock = threading.Lock()
        self.frames = self.encoded = 0
        self.error = ""
        self.thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self.thread.start()

    def _run(self):
        try:
            self._loop()
        except Exception as exc:
            self.error = "encoder thread: %s" % exc
        finally:
            self._close()               # 0.4.0-60: the thread owns the encoder, frees it on its way out
        if not self.stop_flag.is_set():
            # 0.4.0-60: the video ended by itself: tell the screen instead of "recording" on
            why = "own encoder stopped: " + (self.error or "push-buffer refused")
            note(why)
            with _lock:
                mine = _rec["pipe"] is self.pipe
                if mine:
                    _rec["error"] = why
            if mine:
                _send("stream_error", why)

    def _loop(self):
        import ctypes
        Gst = _gst()
        lib = _soft_lib()
        sink, src = self.pipe.get_by_name("frames"), self.pipe.get_by_name("h264src")
        need = self.w * self.h * 3 // 2
        key = 1
        while not self.stop_flag.is_set():
            sample = sink.emit("try-pull-sample", 200 * Gst.MSECOND)
            if sample is None:
                continue
            buf = sample.get_buffer()
            ok, info = buf.map(Gst.MapFlags.READ)
            if not ok:
                continue
            try:
                data = info.data if isinstance(info.data, bytes) else bytes(info.data)
            finally:
                buf.unmap(info)
            if len(data) < need:
                self.error = "frame of %d bytes, expected %d" % (len(data), need)
                continue
            self.frames += 1
            pts = buf.pts
            n = lib.fsh_encode(self.handle, data, (pts // 1000000) if pts != Gst.CLOCK_TIME_NONE else 0,
                               key, self.out, len(self.out))
            key = 0
            if n < 0:
                self.error = "openh264 error %d" % n
                continue
            if n == 0:
                continue
            ob = Gst.Buffer.new_wrapped(ctypes.string_at(self.out, n))    # only the n bytes
            ob.pts = ob.dts = pts
            ob.duration = buf.duration
            self.encoded += 1
            if self.encoded % 150 == 1:
                note("openh264: %d frames, %d encoded, %d bytes last" % (self.frames, self.encoded, n))
            if src.emit("push-buffer", ob) != Gst.FlowReturn.OK:
                if not self.stop_flag.is_set():
                    self.error = "push-buffer refused"
                return

    def _close(self):
        with self.close_lock:
            if self.handle:
                _soft_lib().fsh_close(self.handle)
                self.handle = None

    def finish(self):
        """Stop pulling, send the end of the video stream; the thread frees the encoder."""
        self.stop_flag.set()
        self.thread.join(3.0)
        try:
            self.pipe.get_by_name("h264src").emit("end-of-stream")
        except Exception:
            pass
        if not self.thread.is_alive() and self.thread.ident is None:
            self._close()                                   # never started


def _burst_variants(device, w, h, pattern):
    """Fast burst: full preview frames -> JPEG files (+ the small preview when it works)."""
    if not (_have("jpegenc") and _have("multifilesink")):
        return []
    out = []
    for mode in (1, 2):                        # image mode first: a still-picture preview
        for cname, cap in (("raw", "video/x-raw,width=%d,height=%d ! " % (w, h)), ("any", "")):
            src = "droidcamsrc name=src camera-device=%d mode=%d src.vfsrc ! %s" % (device, mode, cap)
            shots = ("queue leaky=downstream max-size-buffers=2 ! videorate drop-only=true ! videoconvert ! "
                     "video/x-raw,framerate=%d/1 ! jpegenc quality=90 ! multifilesink name=burst "
                     "location=\"%s\" post-messages=true " % (BURST_FPS, pattern))
            name = "mode %d, %s caps" % (mode, cname)
            if _can_preview():
                out.append((name + ", preview", src + "tee name=t t. ! " + shots + "t. ! " + _preview_branch(w, h)))
            out.append((name, src + shots))
    out.sort(key=lambda v: 0 if ", preview" in v[0] else 1)
    return out


# --------------------------------------------------------------------------- starting

def _state_file(kind):
    return STATE_FILE if kind == "video" else STATE_FILE + "-" + kind


def _load_variant(kind="video"):
    try:
        with open(_state_file(kind)) as f:
            return f.read().strip()
    except OSError:
        return ""


def _save_variant(name, kind="video"):
    try:
        os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
        with open(_state_file(kind), "w") as f:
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
    """Passes each new preview picture to QML ("stream_preview"), counts burst photos
    ("burst_frame") and reports an error (QML then stops and takes its camera back)."""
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
            if s is None or s.get_name() != "GstMultiFileSink":
                continue
            name = s.get_string("filename")
            src = msg.src.get_name() if msg.src else ""
            if name and src == "pv":
                _send("stream_preview", name)
            elif name and src == "burst":
                with _lock:
                    _rec["frames"] += 1
                    n = _rec["frames"]
                _send("burst_frame", n)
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


def _set_src_props(pipe, device, mode):
    """Camera number and mode on droidcamsrc, under whichever name this version uses."""
    src = pipe.get_by_name("src")
    if src is None:
        return
    for names, value in ((("camera-device", "device"), device), (("mode",), mode)):
        for n in names:
            if src.find_property(n) is not None:
                _gst().util_set_object_arg(src, n, str(value))
                break
        else:
            if value:
                raise RuntimeError("droidcamsrc has no %s property" % names[0])


def _src_props():
    """droidcamsrc's property names (Camera info)."""
    try:
        el = _gst().ElementFactory.make("droidcamsrc", None)
        return " ".join(p.name for p in el.list_properties()) if el is not None else ""
    except Exception as exc:
        return "? (%s)" % exc


def _first_data(pipe, element, timeout):
    """True when `element` puts out a buffer within `timeout` s."""
    Gst = _gst()
    got = threading.Event()

    def probe(pad, info):
        got.set()
        return Gst.PadProbeReturn.REMOVE
    el = pipe.get_by_name(element)
    if el is None:
        return False
    el.get_static_pad("src").add_probe(Gst.PadProbeType.BUFFER, probe)
    return got.wait(timeout)


def _start_extras(pipe, name, soft):
    """After PLAYING: the own encoder (started before PLAYING: the file sink waits for its
    data) must deliver, or the recording output is started. Returns "" or why not."""
    if soft is not None:
        if not _first_data(pipe, "parse", 4.0):
            return "no video came from the own encoder" + (" (%s)" % soft.error if soft.error else "")
        return ""
    if name.startswith("vidsrc"):
        try:
            pipe.get_by_name("src").emit("start-capture")
        except Exception as exc:
            return "start-capture: %s" % exc
        if not _first_data(pipe, "venc", 3.0):
            return "no frames from the camera's recording output"
    return ""


def _launch(kind, variants, tail, cleanup, rotation=0, size=(0, 0)):
    """Try the variants (the last one that worked first); keep the first that plays.
    Returns (pipe, name, error, own encoder or None)."""
    Gst = _gst()
    known = _load_variant(kind)
    variants = sorted(variants, key=lambda v: 0 if v[0] == known else 1)
    _last["tried"] = []
    error = ""
    for name, text in variants:
        note("trying: " + name)
        # 0.4.0-56: the phone's droidcamsrc refused "camera-device" in the pipeline text, so the
        # camera number and mode are set after building, and only when the element has them
        props = re.search(r"camera-device=(\d+) mode=(\d+) ", text)
        if props:
            text = text.replace(props.group(0), "", 1)
        try:
            pipe = Gst.parse_launch(text + tail)
            if props:
                _set_src_props(pipe, int(props.group(1)), int(props.group(2)))
        except Exception as exc:
            error = "%s: %s" % (name, exc)
            _last["tried"].append(error)
            continue
        venc = pipe.get_by_name("venc")
        if venc is not None and venc.find_property("target-bitrate") is not None:
            venc.set_property("target-bitrate", VIDEO_BITRATE)
        soft = None
        problem = ""
        if pipe.get_by_name("h264src") is not None:
            try:
                soft = _SoftEncoder(pipe, *size)
            except Exception as exc:
                problem = str(exc)            # 0.4.0-60: same failure path as the rest
        if problem == "":
            pipe.set_state(Gst.State.PLAYING)
            if soft is not None:
                soft.start()
            _tag_rotation(pipe, int(rotation))
            problem = _bus_error(pipe, START_WAIT)
        if problem == "":
            try:
                problem = _start_extras(pipe, name, soft)
            except Exception as exc:
                problem = str(exc)
            if problem == "":
                problem = _bus_error_now(pipe)
        if problem and soft is not None:
            soft.finish()
            soft = None
        if problem == "":
            _last["used"] = "%s: %s" % (kind, name)
            _last["error"] = ""
            _save_variant(name, kind)
            print("FastShot stream %s: running with %s" % (kind, name))
            return pipe, name, "", soft
        error = "%s: %s" % (name, problem)
        _last["tried"].append(error)
        note("failed: " + error)
        print("FastShot stream %s: %s" % (kind, error))
        if name.startswith("vidsrc"):
            try:                              # 0.4.0-60: no half-open recording left in the camera
                pipe.get_by_name("src").emit("stop-capture")
            except Exception:
                pass
        pipe.set_state(Gst.State.NULL)
        time.sleep(0.3)                       # let the camera close before the next try
        cleanup()
    if len(_last["tried"]) > 1:
        # the different reasons, each once (the variant names left out)
        reasons = []
        for t in _last["tried"]:
            r = re.sub(r"(queue|tee|capsfilter)\d+", r"\1", t.split(": ", 1)[-1])
            if r not in reasons:
                reasons.append(r)
        error = "all %d ways failed: %s" % (len(_last["tried"]), " | ".join(reasons[:4]))
    _last["error"] = "%s: %s" % (kind, error)
    return None, "", error, None


def _bus_error_now(pipe):
    """An error already waiting on the bus, or ""."""
    Gst = _gst()
    msg = pipe.get_bus().pop_filtered(Gst.MessageType.ERROR)
    if msg is None:
        return ""
    err, _ = msg.parse_error()
    return "%s (%s)" % (err.message, msg.src.get_name() if msg.src else "?")


def _begin(pipe, soft=None, **fields):
    with _lock:
        _rec.update(pipe=pipe, started=time.time(), error="", frames=0, soft=soft, **fields)
    threading.Thread(target=_watch, args=(pipe,), daemon=True).start()
    _send("stream_started", fields.get("kind", ""), fields.get("variant", ""))


def _ready_to_start():
    """"" when a pipeline may be started, else why not."""
    with _lock:
        if _rec["pipe"] is not None:
            return "already running"
    try:
        _gst()
    except Exception as exc:
        _last["error"] = "no GStreamer: %s" % exc
        return _last["error"]
    if not _have("droidcamsrc"):
        _last["error"] = "missing GStreamer parts (" + probe() + ")"
        return _last["error"]
    return ""


# --------------------------------------------------------------------------- video

def video_turn(rotation):
    """The stream frames' turn for the photos' rotation: on the phone a back-camera video tagged
    270 (as its photos) played upside down, so 90 and 270 swap. 0.4.0-62: QML does this itself
    (streamTurn) for every stream use; kept here for the tests."""
    r = int(rotation) % 360
    return (r + 180) % 360 if r in (90, 270) else r


def start(path, device, width, height, rotation=0, audio=True, preview=True):
    """Start recording to `path`. Returns ["", variant] on success, [error, ""] otherwise.
    The variant's name contains "preview" when small pictures for the screen are coming (and
    then snap() works too, if the phone has valve and appsink)."""
    note("start %s %dx%d device %s" % (os.path.basename(path), int(width), int(height), device), fresh=True)
    why = _ready_to_start()
    if why:
        note("not started: " + why)
        return [why, ""]
    if not _have("mp4mux") or not _have("h264parse"):
        _last["error"] = "missing GStreamer parts (" + probe() + ")"
        return [_last["error"], ""]
    _clear_previews()
    variants = _variants(int(device), int(width), int(height), bool(audio), bool(preview))
    if not variants:
        _last["error"] = "no H.264 encoder"
        return [_last["error"], ""]
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)

    def cleanup():
        try:
            os.remove(path)
        except OSError:
            pass
    # 0.4.0-58: fragmented MP4, so a recording stays playable when the app is closed or dies
    pipe, name, error, soft = _launch("video", variants,
                                      "mp4mux name=mux fragment-duration=2000 ! filesink async=false location=\"%s\"" % path,
                                      cleanup, rotation, soft_size(int(width), int(height)))
    if pipe is None:
        note("not started: " + error)
        return [error, ""]
    _begin(pipe, kind="video", path=path, variant=name, rotation=int(rotation), soft=soft)
    note("started: " + name + ", answer goes to the screen")
    return ["", name]


def stop():
    """End the recording. Returns [path, ""] when the file is there, else ["", error]."""
    with _lock:
        pipe, path, err, kind = _rec["pipe"], _rec["path"], _rec["error"], _rec["kind"]
        if kind != "video":
            return ["", "not recording"]
        soft = _rec.get("soft")
        _rec.update(pipe=None, path="", error="", kind="", soft=None)
    if pipe is None:
        return ["", "not recording"]
    Gst = _gst()
    if soft is not None:
        soft.finish()                                 # last frames out, then its end of stream
        _last["used"] += " (%d frames, %d encoded%s)" % (
            soft.frames, soft.encoded, ", " + soft.error if soft.error else "")
    elif _rec.get("variant", "").startswith("vidsrc"):
        try:
            pipe.get_by_name("src").emit("stop-capture")
        except Exception:
            pass
    if not err:
        # 0.4.0-61: wait for the end of stream at the muxer's output, not for the whole pipeline:
        # the camera never ends its preview branches, so that wait always ran its 6 s out
        done = threading.Event()

        def at_mux(pad, info):
            if info.get_event().type == Gst.EventType.EOS:
                done.set()
            return Gst.PadProbeReturn.OK
        mux = pipe.get_by_name("mux")
        if mux is not None:
            mux.get_static_pad("src").add_probe(Gst.PadProbeType.EVENT_DOWNSTREAM, at_mux)
        asrc = pipe.get_by_name("asrc")
        if soft is not None:
            if asrc is not None:                      # the own encoder sent its end already
                asrc.send_event(Gst.Event.new_eos())
        else:
            valve = pipe.get_by_name("snapvalve")
            if valve is not None:                     # a closed valve also stops the end of stream
                valve.set_property("drop", False)
            pipe.send_event(Gst.Event.new_eos())      # mp4mux writes its index at the end
        if not done.wait(STOP_WAIT):
            err = "the file was not finished in time"
        else:
            time.sleep(0.1)                           # the file sink writes the last bytes
    pipe.set_state(Gst.State.NULL)
    _clear_previews()
    ok = os.path.exists(path) and os.path.getsize(path) > 0
    note("stopped: %s %s" % (_last["used"], err))
    if not ok:
        return ["", err or "no file was written"]
    return [path, err]


def running_variant():
    """The way a running video recording uses, or "" (the screen asks when start's answer is late)."""
    with _lock:
        return _rec["variant"] if _rec["pipe"] is not None and _rec["kind"] == "video" else ""


def recording_seconds():
    with _lock:
        return time.time() - _rec["started"] if _rec["pipe"] is not None else -1


# --------------------------------------------------------------------------- photos

_EXIF_ORIENTATION = {90: 6, 180: 3, 270: 8}    # the photos' rotation -> EXIF orientation


def with_orientation(data, rotation):
    """JPEG bytes with an EXIF block that says how to turn the picture (no re-encoding)."""
    o = _EXIF_ORIENTATION.get(int(rotation) % 360)
    if not o or data[:2] != b"\xff\xd8":
        return data
    tiff = (b"MM\x00\x2a\x00\x00\x00\x08" + b"\x00\x01"
            + struct.pack(">HHIHH", 0x0112, 3, 1, o, 0) + b"\x00\x00\x00\x00")
    app1 = b"Exif\x00\x00" + tiff
    return data[:2] + b"\xff\xe1" + struct.pack(">H", len(app1) + 2) + app1 + data[2:]


def _free(directory, stem):
    path = os.path.join(directory, stem + ".jpg")
    n = 2
    while os.path.exists(path):
        path = os.path.join(directory, "%s_%d.jpg" % (stem, n))
        n += 1
    return path


def _write(path, data):
    with open(path + ".part", "wb") as f:
        f.write(data)
    os.replace(path + ".part", path)


def snap(dest_dir):
    """Photo while recording: the next full frame of the stream. Returns [path, ""] or ["", why]."""
    with _lock:
        pipe, kind, rotation = _rec["pipe"], _rec["kind"], _rec["rotation"]
    if pipe is None or kind != "video":
        return ["", "not recording"]
    Gst = _gst()
    valve, sink = pipe.get_by_name("snapvalve"), pipe.get_by_name("snapsink")
    if valve is None or sink is None:
        return ["", "this recording has no photo branch"]
    while sink.emit("try-pull-sample", 0) is not None:      # nothing old
        pass
    valve.set_property("drop", False)
    try:
        sample = sink.emit("try-pull-sample", 2 * Gst.SECOND)
    finally:
        valve.set_property("drop", True)
    if sample is None:
        return ["", "no picture came"]
    buf = sample.get_buffer()
    ok, info = buf.map(Gst.MapFlags.READ)
    if not ok:
        return ["", "the picture could not be read"]
    try:
        data = bytes(info.data)
    finally:
        buf.unmap(info)
    os.makedirs(dest_dir, exist_ok=True)
    path = _free(dest_dir, "IMG_%s_rec" % time.strftime("%Y%m%d_%H%M%S"))
    _write(path, with_orientation(data, rotation))
    return [path, ""]


# --------------------------------------------------------------------------- fast burst

def burst_start(work_dir, device, width, height, rotation=0):
    """Fast burst: BURST_FPS full preview frames a second as JPEGs into work_dir (a hidden
    folder) until burst_stop(). Returns ["", variant] or [error, ""]."""
    why = _ready_to_start()
    if why:
        return [why, ""]
    _clear_previews()
    os.makedirs(work_dir, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    pattern = os.path.join(work_dir, "FB_%s_%%04d.jpg" % stamp)
    variants = _burst_variants(int(device), int(width), int(height), pattern)
    if not variants:
        _last["error"] = "burst: no JPEG encoder"
        return [_last["error"], ""]

    def cleanup():
        for f in glob.glob(pattern.replace("%04d", "*")):
            try:
                os.remove(f)
            except OSError:
                pass
    pipe, name, error, _ = _launch("burst", variants, "", cleanup)
    if pipe is None:
        return [error, ""]
    _begin(pipe, kind="burst", path=stamp, pattern=pattern, variant=name, rotation=int(rotation))
    return ["", name]


def burst_stop(dest_dir):
    """End the burst; move the photos (with their EXIF turn) to dest_dir.
    Returns [count, last path, error]."""
    with _lock:
        pipe, pattern, stamp = _rec["pipe"], _rec["pattern"], _rec["path"]
        rotation, kind, err = _rec["rotation"], _rec["kind"], _rec["error"]
        if kind != "burst":
            return [0, "", "no burst"]
        _rec.update(pipe=None, path="", pattern="", error="", kind="")
    pipe.set_state(_gst().State.NULL)         # each photo is a whole file already
    _clear_previews()
    os.makedirs(dest_dir, exist_ok=True)
    count, last = 0, ""
    for src in sorted(glob.glob(pattern.replace("%04d", "*"))):
        try:
            with open(src, "rb") as f:
                data = f.read()
            if len(data) > 1000:
                count += 1
                last = _free(dest_dir, "IMG_%s_FB%03d" % (stamp, count))
                _write(last, with_orientation(data, rotation))
            os.remove(src)
        except OSError as exc:
            err = err or str(exc)
    return [count, last, err]
