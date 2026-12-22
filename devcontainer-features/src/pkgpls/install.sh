#!/bin/sh
# Dev Container Feature installer for pkgpls.
# Spec: https://containers.dev/implementors/features/
set -eu

VERSION="${VERSION:-latest}"
INSTALLCLAUDEPLUGIN="${INSTALLCLAUDEPLUGIN:-true}"
REMOTE_USER="${_REMOTE_USER:-root}"
REMOTE_HOME="${_REMOTE_USER_HOME:-${HOME:-/root}}"
PREFIX="/opt/pkgpls"

apt_updated=0

install_os_packages() {
    if command -v apt-get >/dev/null 2>&1; then
        if [ "$apt_updated" -eq 0 ]; then
            apt-get update -q >/dev/null
            apt_updated=1
        fi
        DEBIAN_FRONTEND=noninteractive apt-get install -qy --no-install-recommends "$@" >/dev/null
    elif command -v dnf >/dev/null 2>&1; then
        dnf install -qy --setopt=install_weak_deps=False "$@" >/dev/null
    elif command -v apk >/dev/null 2>&1; then
        apk add -q --no-cache "$@" >/dev/null
    elif command -v zypper >/dev/null 2>&1; then
        zypper --non-interactive install --no-recommends "$@" >/dev/null
    elif command -v pacman >/dev/null 2>&1; then
        pacman -Sy --noconfirm --needed "$@" >/dev/null
    else
        echo "error: no supported package manager found to install: $*" >&2
        exit 1
    fi
}

install_pip_package() {
    if command -v apt-get >/dev/null 2>&1; then
        install_os_packages python3-venv
    elif command -v apk >/dev/null 2>&1; then
        install_os_packages py3-pip
    elif command -v dnf >/dev/null 2>&1 || command -v zypper >/dev/null 2>&1; then
        install_os_packages python3-pip
    elif command -v pacman >/dev/null 2>&1; then
        install_os_packages python-pip
    else
        echo "error: cannot install python venv/pip without a supported package manager" >&2
        exit 1
    fi
}

if [ "$VERSION" = "latest" ] || [ -z "$VERSION" ]; then
    pkg="pkgpls"
else
    pkg="pkgpls==$VERSION"
fi

if ! command -v python3 >/dev/null 2>&1; then
    install_os_packages python3
fi

# Install into an isolated venv to respect PEP 668 without --break-system-packages,
# and symlink the entrypoints into /usr/local/bin for all users.
rm -rf "$PREFIX"
if ! python3 -m venv "$PREFIX" >/dev/null 2>&1; then
    rm -rf "$PREFIX"
    install_pip_package
    python3 -m venv "$PREFIX"
fi

if ! "$PREFIX/bin/python3" -m pip --version >/dev/null 2>&1; then
    if ! "$PREFIX/bin/python3" -m ensurepip --upgrade >/dev/null 2>&1; then
        install_pip_package
        rm -rf "$PREFIX"
        python3 -m venv --system-site-packages "$PREFIX"
    fi
fi

if ! "$PREFIX/bin/python3" -m pip --version >/dev/null 2>&1; then
    echo "error: pip is not available in $PREFIX" >&2
    exit 1
fi

"$PREFIX/bin/python3" -m pip install --no-cache-dir --quiet "$pkg"
ln -sf "$PREFIX/bin/pkgpls" /usr/local/bin/pkgpls
ln -sf "$PREFIX/bin/pkgpls-hook" /usr/local/bin/pkgpls-hook

if [ "$apt_updated" -eq 1 ]; then
    rm -rf /var/lib/apt/lists/*
fi

# Install the Claude Code plugin when Claude Code is present.
if [ "$INSTALLCLAUDEPLUGIN" = "true" ]; then
    claude_bin=""
    if command -v claude >/dev/null 2>&1; then
        claude_bin="$(command -v claude)"
    elif [ -x "$REMOTE_HOME/.local/bin/claude" ]; then
        claude_bin="$REMOTE_HOME/.local/bin/claude"
    fi

    if [ -n "$claude_bin" ]; then
        if [ "$(id -u)" -eq 0 ] && [ "$REMOTE_USER" != "root" ] && id "$REMOTE_USER" >/dev/null 2>&1; then
            # shellcheck disable=SC2016
            CLAUDE_BIN="$claude_bin" HOME="$REMOTE_HOME" su -s /bin/sh "$REMOTE_USER" -c \
                '("$CLAUDE_BIN" plugin marketplace add lucas-gonzales-dev/pkgpls >/dev/null 2>&1 || true) && "$CLAUDE_BIN" plugin install pkgpls@pkgpls' \
                || echo "warning: could not install Claude Code plugin for $REMOTE_USER" >&2
        else
            ("$claude_bin" plugin marketplace add lucas-gonzales-dev/pkgpls >/dev/null 2>&1 || true) \
                && "$claude_bin" plugin install pkgpls@pkgpls \
                || echo "warning: could not install Claude Code plugin" >&2
        fi
    fi
fi
