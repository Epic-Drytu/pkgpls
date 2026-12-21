#!/bin/sh
# CPython built from source, as pyenv and asdf build it, on a release without development files.
# Run as root in a throwaway Debian, Ubuntu, Fedora or Alpine image with this repository at /src:
#   docker run --rm -v "$PWD:/src:ro" debian:13 sh /src/tests/e2e/python-source.sh
set -e
version=3.14.11
# shellcheck disable=SC1091
. /etc/os-release
case "$ID" in
debian | ubuntu)
    apt-get update -q >/dev/null
    install="apt-get install -qy --no-install-recommends"
    tools="gcc libc6-dev make curl ca-certificates xz-utils python3 python3-venv"
    ;;
fedora)
    install="dnf install -qy"
    tools="gcc make curl xz tar python3"
    ;;
alpine)
    install="apk add -q"
    tools="gcc make musl-dev linux-headers curl xz python3"
    ;;
*) echo "no recipe for $ID" && exit 2 ;;
esac
# shellcheck disable=SC2086 # one package per word
$install $tools >/dev/null
python3 -m venv /tmp/v
# shellcheck disable=SC1091
. /tmp/v/bin/activate
cp -R /src /tmp/src && rm -rf /tmp/src/.local-ci /tmp/src/.git
pip install -q /tmp/src

missing() {
    sed -En 's/^checking for stdlib extension module (.*)\.\.\. (missing|disabled)$/\1 (\2)/p' /tmp/configure.log | tr '\n' ' '
}

curl -sfL "https://www.python.org/ftp/python/$version/Python-$version.tar.xz" | tar -xJ -C /tmp
cd "/tmp/Python-$version"
./configure >/tmp/configure.log
echo "missing before: $(missing)"
packages=$(pkgpls find - --format packages </tmp/configure.log || true)
echo "pkgpls: $packages"
# shellcheck disable=SC2086 # one package per word
$install $packages >/dev/null
./configure >/tmp/configure.log
echo "missing after: $(missing)"
make -sj"$(nproc)" >/tmp/make.log 2>&1
./python -c '
import bz2, ctypes, curses, curses.panel, dbm.gnu, dbm.ndbm, hashlib, lzma, readline, sqlite3, ssl, tkinter, uuid, zlib
from compression import zstd
print("all modules import")'
