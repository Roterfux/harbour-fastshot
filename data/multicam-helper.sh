#!/bin/sh
# FastShot root helper (0.4.0-65): switches the Xperia 10 III's ultra-wide and tele lenses on or
# off for the app. Sony turned them off (multiCameraEnable=FALSE in the camera config) because the
# front camera does not work while they are on, so FastShot only has them on while it uses them.
#
#   multicam-helper.sh        read the app's wish (first word of its want file: on / off)
#   multicam-helper.sh off    switch off whatever the wish (at boot and when the app is removed)
#
# Only the one line is changed; the original file is kept once as .fastshot-bak. The state file
# tells the app what is set now. Runs from harbour-fastshot-multicam.service (root).
F=/vendor/etc/camera/camxoverridesettings.txt
APPDIR=/home/defaultuser/.local/share/harbour/fastshot
WANT=$APPDIR/multicam-want
STATE=$APPDIR/multicam-state
PROVIDER=/vendor/bin/hw/android.hardware.camera.provider@2.4-service_64

now() { grep -q '^multiCameraEnable=TRUE' "$F" && echo on || echo off; }
provider_pid() { pgrep -f "^$PROVIDER" | head -n 1; }

tell() {
    # The state for the app, in a folder the user owns: created exclusively (no following a
    # planted link), handed to the user without following links, then renamed into place
    [ -d "$APPDIR" ] && [ ! -L "$APPDIR" ] || return 0
    rm -f "$STATE.part"
    ( set -C; printf '%s %s %s\n' "$1" "$(date +%s)" "$2" > "$STATE.part" ) 2>/dev/null || return 0
    chown -h "$(stat -c %u:%g "$APPDIR")" "$STATE.part" 2>/dev/null
    mv -f "$STATE.part" "$STATE"
}

[ -f "$F" ] || { tell none "no camera config here"; exit 0; }
grep -q '^multiCameraEnable=' "$F" || { tell none "no multiCameraEnable line"; exit 0; }

if [ "$1" = off ]; then
    want=off
else
    want=$(head -c 16 "$WANT" 2>/dev/null | head -n 1 | cut -d' ' -f1)
    [ "$want" = on ] || want=off
fi

if [ "$(now)" = "$want" ]; then
    tell "$want" "already"
    exit 0
fi
[ -f "$F.fastshot-bak" ] || cp -p "$F" "$F.fastshot-bak"
if [ "$want" = on ]; then
    sed -i 's/^multiCameraEnable=FALSE/multiCameraEnable=TRUE/' "$F"
else
    sed -i 's/^multiCameraEnable=TRUE/multiCameraEnable=FALSE/' "$F"
fi
old=$(provider_pid)
[ -n "$old" ] && kill "$old"              # Android's init starts it again with the new setting
n=0
new=""
while [ $n -lt 20 ]; do                   # up to 10 s for the camera service to be back
    sleep 0.5
    new=$(provider_pid)
    [ -n "$new" ] && [ "$new" != "$old" ] && break
    n=$((n + 1))
done
sleep 1                                   # let it register its cameras
if [ -n "$new" ] && [ "$new" != "$old" ]; then
    tell "$(now)" "switched"
else
    tell "$(now)" "camera service not back"
fi
