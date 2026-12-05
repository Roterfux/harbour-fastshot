#!/bin/sh
# Build lib/libfsh264.so (openh264 encoder + third_party/fsh264 wrapper).
#   sh tools/build-h264.sh          aarch64, with the Sailfish Platform SDK chroot (run as root)
#   sh tools/build-h264.sh host     for the PC, for tests -> build/host/libfsh264.so
set -e
SRC=$(cd "$(dirname "$0")/.." && pwd)
MODE=${1:-aarch64}
O=third_party/openh264
INC="-I$O/codec/api/wels -I$O/codec/common/inc -I$O/codec/encoder/core/inc -I$O/codec/encoder/plus/inc"
INC="$INC -I$O/codec/processing/interface -I$O/codec/processing/src/common"
INC="$INC -I$O/codec/processing/src/adaptivequantization -I$O/codec/processing/src/downsample"
INC="$INC -I$O/codec/processing/src/scrolldetection -I$O/codec/processing/src/vaacalc"
CPP=$(grep -o '\$\$PWD/[^ ]*\.cpp' "$SRC/$O/openh264.pri" | sed "s|\\\$\\\$PWD|$O|")
ASM=$(sed -n '/arm64)|contains/,/^} else/p' "$SRC/$O/openh264.pri" | grep -o '\$\$PWD/[^ ]*\.S' | sed "s|\\\$\\\$PWD|$O|")

if [ "$MODE" = host ]; then
    WORK=$(mktemp -d)
    tar -C "$SRC" -cf - third_party | tar -C "$WORK" -xf -
    cd "$WORK"
    FLAGS="-O2 -fPIC -fvisibility=hidden $INC"
    echo "$CPP third_party/fsh264/fsh264.cpp" | tr ' ' '\n' | grep . |
        xargs -P 8 -I{} sh -c 'g++ -c '"$FLAGS"' -fvisibility=default {} -o $(echo {} | tr / _).o'
    mkdir -p "$SRC/build/host"
    g++ -shared -o "$SRC/build/host/libfsh264.so" *.o -lpthread
    rm -rf "$WORK"
    ls -l "$SRC/build/host/libfsh264.so"
    exit 0
fi

SDK_ROOT=${SDK_ROOT:-/srv/sailfishos}
TARGET=${TARGET:-SailfishOS-latest-aarch64}
BUILD_USER=${BUILD_USER:-sfdev}
WORK=/home/$BUILD_USER/fsh264
rm -rf "$WORK"
mkdir -p "$WORK"
tar -C "$SRC" -cf - third_party | tar -C "$WORK" -xf -
echo "$CPP third_party/fsh264/fsh264.cpp" | tr ' ' '\n' | grep . > "$WORK/cpp.list"
echo "$ASM" | tr ' ' '\n' | grep . > "$WORK/asm.list"
cat > "$WORK/build.sh" <<EOF
set -e
cd $WORK
FLAGS="-O2 -fPIC -DHAVE_NEON_AARCH64 -I$O/codec/common/arm64 $(echo $INC)"
xargs -P 8 -I{} sh -c 'sb2 -t $TARGET g++ -c '"\$FLAGS"' {} -o \$(echo {} | tr / _).o' < cpp.list
xargs -P 8 -I{} sh -c 'sb2 -t $TARGET gcc -c '"\$FLAGS"' {} -o \$(echo {} | tr / _)_asm.o' < asm.list
sb2 -t $TARGET g++ -shared -o libfsh264.so *.o -lpthread -static-libstdc++ -static-libgcc
sb2 -t $TARGET strip libfsh264.so
EOF
chown -R "$BUILD_USER:$BUILD_USER" "$WORK"
cd "$SDK_ROOT"
./sdks/sfossdk/sdk-chroot -u "$BUILD_USER" sh "$WORK/build.sh" > "$WORK.log" 2>&1 || { tail -30 "$WORK.log"; echo "BUILD FAILED ($WORK.log)"; exit 1; }
mkdir -p "$SRC/lib"
cp "$WORK/libfsh264.so" "$SRC/lib/libfsh264.so"
cp "$SRC/$O/LICENSE" "$SRC/lib/LICENSE.openh264"
file "$SRC/lib/libfsh264.so" 2>/dev/null || true
ls -l "$SRC/lib/libfsh264.so"
