# FastShot - SPDX-License-Identifier: GPL-3.0-or-later
"""Extra back lenses (ultra-wide, tele) on the Xperia 10 III (0.4.0-65).

Sony switched them off in /vendor/etc/camera/camxoverridesettings.txt (multiCameraEnable=FALSE):
with them on, the front camera does not work. The RPM installs a root helper
(data/multicam-helper.sh, run by harbour-fastshot-multicam.path) that flips the line and restarts
the camera service when the app writes "on" or "off" to WANT_FILE; it answers in STATE_FILE.
The app only has them on while it is open with the back camera.
"""
import os
import time

APP_DIR = os.path.expanduser("~/.local/share/harbour/fastshot")
WANT_FILE = os.path.join(APP_DIR, "multicam-want")
STATE_FILE = os.path.join(APP_DIR, "multicam-state")
CONFIG = "/vendor/etc/camera/camxoverridesettings.txt"
HELPER = "/usr/share/harbour-fastshot/data/multicam-helper.sh"


def config_now():
    """"on" / "off" as the camera config says now, "" when it cannot be read."""
    try:
        with open(CONFIG) as f:
            for line in f:
                if line.startswith("multiCameraEnable="):
                    return "on" if line.strip().split("=", 1)[1].upper() == "TRUE" else "off"
    except OSError:
        pass
    return ""


def state():
    """[setting now, helper's last answer, seconds since that answer (-1: none), helper installed]"""
    answer, age = "", -1
    try:
        with open(STATE_FILE) as f:
            parts = f.read().split(" ", 2)
        answer = " ".join([parts[0]] + ([parts[2].strip()] if len(parts) > 2 else []))
        age = int(time.time() - int(parts[1])) if len(parts) > 1 else -1
    except (OSError, ValueError, IndexError):
        pass
    return [config_now(), answer, age, os.path.exists(HELPER)]


def log(text):
    """0.4.0-68: one timed line in camera-switch.log (read over SSH when a switch goes wrong)."""
    try:
        os.makedirs(APP_DIR, exist_ok=True)
        path = os.path.join(APP_DIR, "camera-switch.log")
        if os.path.exists(path) and os.path.getsize(path) > 200000:
            os.replace(path, path + ".old")
        with open(path, "a") as f:
            f.write("%s %s\n" % (time.strftime("%H:%M:%S"), text))
    except OSError:
        pass


def save_info(text):
    """0.4.0-68: the Camera info text also as a file (camera-info.txt in the app folder)."""
    try:
        os.makedirs(APP_DIR, exist_ok=True)
        with open(os.path.join(APP_DIR, "camera-info.txt"), "w") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S") + "\n" + text + "\n")
    except OSError:
        pass


def want(on):
    """Ask the helper to switch the lenses on or off. Returns True when it is already so (nothing
    to wait for), False when the helper has work to do (it restarts the camera service: the app
    must let go of the camera and wait until state()[0] matches)."""
    wanted = "on" if on else "off"
    if config_now() == wanted:
        return True
    os.makedirs(APP_DIR, exist_ok=True)
    with open(WANT_FILE, "w") as f:      # the root helper's path unit wakes on this write
        f.write("%s %d\n" % (wanted, int(time.time())))
    return False
