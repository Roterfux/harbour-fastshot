#!/bin/sh
# Build the aarch64 RPM with plain rpmbuild (no Sailfish SDK needed).
# Usage: tools/build-rpm.sh   -> RPMS/aarch64/harbour-fastshot-*.rpm
set -e
cd "$(dirname "$0")/.."
SRC=$(pwd)
NAME=harbour-fastshot
VERSION=$(sed -n 's/^Version:[[:space:]]*//p' rpm/$NAME.spec)
TOP=$(mktemp -d)
trap 'rm -rf "$TOP"' EXIT

if [ ! -f lib/libfsh264.so ]; then     # the own H.264 encoder for stream video (0.4.0-57)
    echo "lib/libfsh264.so missing: run  wsl -u root -- sh tools/build-h264.sh  first"
    exit 1
fi
mkdir -p "$TOP/SOURCES" "$TOP/stage/$NAME-$VERSION"
tar -C "$SRC" --exclude=__pycache__ --exclude=RPMS --exclude=.git --exclude=tests \
    --exclude=third_party --exclude=build -cf - . | tar -C "$TOP/stage/$NAME-$VERSION" -xf -
tar -C "$TOP/stage" -cjf "$TOP/SOURCES/$NAME-$VERSION.tar.bz2" "$NAME-$VERSION"

rpmbuild --define "_topdir $TOP" --define "_rpmdir $SRC/RPMS" --target aarch64 -bb rpm/$NAME.spec
ls -l "$SRC"/RPMS/aarch64/
