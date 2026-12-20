#!/bin/sh
# npm packages with native code that need system libraries, built from source as an agent with
# pkgpls would: npm install, let pkgpls read the failure, install what it names, try again.
# Run as root in a throwaway Debian with this repository at /src:
#   docker run --rm -v "$PWD:/src:ro" debian:13 sh /src/tests/e2e/npm-source.sh
# Prints one line per package: OK and the rounds it took, or where it stopped.
set -u
logs=${LOGS:-/tmp} # where the log of every failed round is kept
packages=${PACKAGES:-"canvas libpq node-libcurl usb kerberos odbc keytar sharp node-rdkafka
libxmljs2 gl robotjs"}
apt-get update -q >/dev/null
apt-get install -qy --no-install-recommends nodejs npm libnode-dev python3 g++ make \
    ca-certificates >/dev/null
# Node's own headers from the distro, so node-gyp builds against them instead of downloading
export npm_config_nodedir=/usr
dpkg-query -W -f '${Package}\n' | sort >/tmp/baseline
pkgpls() { PYTHONPATH=/src/src python3 -m pkgpls "$@"; }
for p in $packages; do
    got="" status=""
    for round in 1 2 3 4 5; do
        rm -rf /tmp/app && mkdir /tmp/app
        # Native code built here, not a prebuilt binary downloaded by an install script
        (cd /tmp/app && npm install --no-audit --no-fund --build-from-source "$p") \
            >/tmp/log 2>&1 && status="OK rounds=$round" && break
        cp /tmp/log "$logs/$p.$round.log"
        new=""
        for name in $(pkgpls find - --format packages </tmp/log 2>/dev/null); do
            case " $got " in *" $name "*) ;; *) new="$new $name" ;; esac
        done
        [ -z "$new" ] && status="no answer, round $round" && break
        got="$got$new"
        # shellcheck disable=SC2086
        apt-get install -qy --no-install-recommends $new >/dev/null 2>&1 ||
            { status="apt refused:$new" && break; }
    done
    echo "$p ${status:-gave up} |$got"
    # Back to the same system for the next package: remove every development package added
    added=$(dpkg-query -W -f '${Package}\n' | sort | comm -13 /tmp/baseline - | grep -- '-dev$')
    # shellcheck disable=SC2086
    [ -n "$added" ] && apt-get purge -qy $added >/dev/null 2>&1
done
