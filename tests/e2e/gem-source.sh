#!/bin/sh
# Ruby gems with native extensions that need system libraries, built as an agent with
# pkgpls would: gem install, let pkgpls read the failure, install what it names, try again.
# Run as root in a throwaway Debian with this repository at /src:
#   docker run --rm -v "$PWD:/src:ro" debian:13 sh /src/tests/e2e/gem-source.sh
# Prints one line per package: OK and the rounds it took, or where it stopped.
set -u
logs=${LOGS:-/tmp} # where the log of every failed round is kept
packages=${PACKAGES:-"pg mysql2 rmagick curb charlock_holmes ruby-filemagic ffi idn-ruby rugged
puma eventmachine"}
apt-get update -q >/dev/null
apt-get install -qy --no-install-recommends ruby ruby-dev python3 g++ make ca-certificates \
    >/dev/null
dpkg-query -W -f '${Package}\n' | sort >/tmp/baseline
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
        apt-get install -qy --no-install-recommends $new >/dev/null 2>&1 ||
            { status="apt refused:$new" && break; }
    done
    echo "$p ${status:-gave up} |$got"
    # Back to the same system for the next package: remove every development package added
    added=$(dpkg-query -W -f '${Package}\n' | sort | comm -13 /tmp/baseline - | grep -- '-dev$')
    # shellcheck disable=SC2086
    [ -n "$added" ] && apt-get purge -qy $added >/dev/null 2>&1
done
