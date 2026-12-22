#!/bin/sh
# Ruby gems with native extensions that need system libraries, built as an agent with
# pkgpls would: gem install, let pkgpls read the failure, install what it names, try again.
# Run as root in a throwaway Debian, Fedora or Alpine with this repository at /src:
#   docker run --rm -v "$PWD:/src:ro" debian:13 sh /src/tests/e2e/gem-source.sh
#   docker run --rm -v "$PWD:/src:ro" fedora:45 sh /src/tests/e2e/gem-source.sh
#   docker run --rm -v "$PWD:/src:ro" alpine:3.25 sh /src/tests/e2e/gem-source.sh
# Prints one line per package: OK and the rounds it took, or where it stopped.
set -u
logs=${LOGS:-/tmp} # where the log of every failed round is kept
packages=${PACKAGES:-"pg mysql2 rmagick curb charlock_holmes ruby-filemagic ffi idn-ruby rugged
puma eventmachine"}
if command -v apt-get >/dev/null; then
    apt-get update -q >/dev/null
    install() { apt-get install -qy --no-install-recommends "$@" >/dev/null 2>&1; }
    installed() { dpkg-query -W -f '${Package}\n' | sort; }
    purge() { apt-get purge -qy "$@" >/dev/null 2>&1; }
    install ruby ruby-dev python3 g++ make ca-certificates
elif command -v dnf >/dev/null; then
    install() { dnf install -qy --setopt=install_weak_deps=False "$@" >/dev/null 2>&1; }
    installed() { rpm -qa --qf '%{NAME}\n' | sort -u; }
    purge() { dnf remove -qy "$@" >/dev/null 2>&1; }
    install ruby ruby-devel python3 gcc-c++ make
else
    install() { apk add -q "$@" >/dev/null 2>&1; }
    installed() { apk info -q | sort; }
    purge() { apk del -q "$@" >/dev/null 2>&1; }
    install ruby ruby-dev python3 build-base
fi
installed >/tmp/baseline
pkgpls() { PYTHONPATH=/src/src python3 -m pkgpls "$@"; }
for p in $packages; do
    got="" status=""
    for round in 1 2 3 4 5; do
        gem uninstall -aIx "$p" >/dev/null 2>&1
        # The source gem, not a precompiled one for this platform
        gem install --no-document --platform ruby "$p" \
            >/tmp/log 2>&1 && status="OK rounds=$round" && break
        cp /tmp/log "$logs/$p.$round.log"
        new=""
        for name in $(pkgpls find - --format packages </tmp/log 2>/dev/null); do
            case " $got " in *" $name "*) ;; *) new="$new $name" ;; esac
        done
        [ -z "$new" ] && status="no answer, round $round" && break
        got="$got$new"
        # shellcheck disable=SC2086
        install $new || { status="install refused:$new" && break; }
    done
    echo "$p ${status:-gave up} |$got"
    # Back to the same system for the next package: remove every package added
    added=$(installed | comm -13 /tmp/baseline -)
    # shellcheck disable=SC2086
    [ -n "$added" ] && purge $added
done
