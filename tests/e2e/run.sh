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
        apt-get update -qq
        apt-get install -qqy python3-venv >/dev/null
        install="apt-get install -qqy --no-remove --no-install-recommends"
        ;;
    fedora)
        dnf install -qy python3 python3-pip >/dev/null
        install="dnf install -qy"
        ;;
    almalinux | amzn)
        # python3 is older than 3.10 here.
        python=python3.11
        [ "$VERSION_ID" = "${VERSION_ID#10}" ] || python=python3
        dnf install -qy "$python" "$python-pip" >/dev/null
        install="dnf install -qy"
        ;;
    opensuse-leap | opensuse-tumbleweed)
        python=python3.13
        [ "$VERSION_ID" != 15.6 ] || python=python3.11
        zypper -q install -y --no-recommends "$(echo "$python" | tr -d .)" >/dev/null
        install="zypper -q install -y --no-recommends"
        ;;
    alpine)
        apk add -q python3
        install="apk add -q --no-cache"
        ;;
    wolfi)
        python=python3.13
        apk add -q python-3.13 py3.13-pip
        install="apk add -q --no-cache"
        ;;
    arch)
        pacman -Syu --noconfirm python >/dev/null
        install="pacman -S --noconfirm"
        ;;
    void)
        xbps-install -Syu xbps >/dev/null
        xbps-install -Sy python3 >/dev/null
        install="xbps-install -Sy"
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

# The unit tests, against the installed package and this distro's Python.
cp -R "$src/tests" "$src/tools" /tmp/
cd /tmp && /tmp/tool/bin/python -m pytest -q -p no:cacheprovider tests
