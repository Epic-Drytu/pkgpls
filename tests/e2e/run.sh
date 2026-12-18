#!/bin/sh
# Prove the whole promise in a clean container: the import fails, sysneeds names the
# package, and the same import works after installing exactly that.
# Run it only in a throwaway container, because it installs packages.
set -eu
src=${1:-/src}

# shellcheck disable=SC1091 # exists in every container
. /etc/os-release
python=python3
case $ID in
    debian | ubuntu)
        export DEBIAN_FRONTEND=noninteractive
        # Older fontconfig gives this to group staff, which the local CI sandbox does not have.
        mkdir -p /usr/local/share/fonts
        apt-get update -qq
        apt-get install -qqy python3-venv >/dev/null
        install="apt-get install -qqy --no-remove --no-install-recommends"
        compiler="gcc pkg-config"
        ;;
    fedora)
        dnf install -qy python3 python3-pip >/dev/null
        install="dnf install -qy"
        compiler="gcc pkgconf-pkg-config"
        ;;
    almalinux | amzn)
        # python3 is older than 3.10 here.
        python=python3.11
        [ "$VERSION_ID" = "${VERSION_ID#10}" ] || python=python3
        dnf install -qy "$python" "$python-pip" >/dev/null
        install="dnf install -qy"
        compiler="gcc pkgconf-pkg-config"
        ;;
    opensuse-leap | opensuse-tumbleweed)
        python=python3.13
        [ "$VERSION_ID" != 15.6 ] || python=python3.11
        # Codec and non-free repositories are not needed, and their mirrors time out. On Leap
        # 15.6 the image's libraries come from repo-sle-update, so it stays.
        zypper -q mr -d repo-openh264 repo-non-oss repo-update-non-oss >/dev/null 2>&1 || true
        for _ in 1 2 3; do zypper -q --gpg-auto-import-keys ref >/dev/null && break; sleep 20; done
        zypper -q install -y --no-recommends "$(echo "$python" | tr -d .)" >/dev/null
        install="zypper -q install -y --no-recommends"
        compiler="gcc pkg-config"
        ;;
    alpine)
        apk add -q python3
        install="apk add -q --no-cache"
        compiler="gcc musl-dev pkgconf"
        ;;
    wolfi)
        python=python3.13
        apk add -q python-3.13 py3.13-pip
        install="apk add -q --no-cache"
        compiler="gcc glibc-dev pkgconf"
        ;;
    arch)
        pacman -Syu --noconfirm python >/dev/null
        install="pacman -S --noconfirm"
        compiler="gcc pkgconf"
        ;;
    void)
        xbps-install -Syu xbps >/dev/null
        xbps-install -Sy python3 >/dev/null
        install="xbps-install -Sy"
        compiler="gcc pkg-config"
        ;;
    *)
        echo "no recipe for $ID" >&2
        exit 2
        ;;
esac
echo "== $PRETTY_NAME, $($python --version)"

$python -m venv /tmp/app
/tmp/app/bin/pip install -q --disable-pip-version-check pyodbc
$python -m venv /tmp/tool
/tmp/tool/bin/pip install -q --disable-pip-version-check "$src" pytest hypothesis

if /tmp/app/bin/python -c 'import pyodbc'; then
    echo "the image already has unixODBC, this test proves nothing" >&2
    exit 1
fi
if /tmp/tool/bin/sysneeds check /tmp/app; then
    echo "check should have failed" >&2
    exit 1
fi
packages=$(/tmp/tool/bin/sysneeds scan /tmp/app --format packages)
echo "installing: $packages"
# shellcheck disable=SC2086 # one argument per word
$install $packages >/dev/null
/tmp/tool/bin/sysneeds check /tmp/app
/tmp/app/bin/python -c 'import pyodbc; print("import works, pyodbc", pyodbc.version)'

# Building from source: the -dev packages behind the headers a compiler asks for, installed
# with the command that sysneeds prints, which also enables repositories such as CRB.
target=$(/tmp/tool/bin/python -c 'from sysneeds.distro import host_distro_id; print(host_distro_id())')
headers="zlib.h openssl/ssl.h ffi.h sqlite3.h curl/curl.h libxml/parser.h Python.h sql.h"
# shellcheck disable=SC2086 # one argument per word
$install $compiler >/dev/null
command=$(/tmp/tool/bin/sysneeds find "$headers" --distro "$target" | tail -n 1)
echo "running: $command"
# Mirrors sometimes time out: a retry is about the network, not about the answer.
for _ in 1 2 3; do sh -c "$command" >/dev/null && break; sleep 30; done
# Python.h is wherever the named package put it: not every distro calls the module python3.
cflags="$(pkg-config --cflags zlib openssl libffi sqlite3 libcurl libxml-2.0 odbc)"
for python_h in /usr/include/python3*/Python.h; do cflags="$cflags -I${python_h%/*}"; done
for header in $headers; do
    printf '#include <%s>\n' "$header" >/tmp/header.c
    # shellcheck disable=SC2086 # one flag per word
    cc -fsyntax-only $cflags /tmp/header.c
done
echo "headers compile"

# Libraries that Python code opens by name, which no native file declares.
/tmp/app/bin/pip install -q --disable-pip-version-check weasyprint
opened=$(/tmp/tool/bin/sysneeds scan /tmp/app --distro "$target" --format json |
    /tmp/tool/bin/python -c 'import json, sys
print(" ".join(sorted({entry["package"] for entry in json.load(sys.stdin)["opened_by_name"]})))')
echo "opened by name: $opened"
# shellcheck disable=SC2086 # one argument per word
$install $opened >/dev/null
/tmp/app/bin/python -c 'import weasyprint; print("import works, weasyprint", weasyprint.__version__)'

# The unit tests, against the installed package and this distro's Python.
cp -R "$src/tests" "$src/tools" /tmp/
cd /tmp && /tmp/tool/bin/python -m pytest -q -p no:cacheprovider tests
