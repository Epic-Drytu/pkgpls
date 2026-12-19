#!/bin/sh
# PyPI packages built from source that need system libraries, installed as an agent with pkgpls
# would: pip install, let pkgpls read the failure, install what it names, try again (5 rounds).
# Run as root in a throwaway Debian with this repository at /src:
#   docker run --rm -v "$PWD:/src:ro" debian:13 sh /src/tests/e2e/pip-source.sh
# Prints one line per package: OK and the rounds it took, or where it stopped.
set -u
logs=${LOGS:-/tmp} # where the log of a package with no answer is kept
packages=${PACKAGES:-"psycopg2 mysqlclient pycairo PyGObject python-ldap pyaudio gssapi lxml
pillow pyodbc dbus-python pygraphviz pycurl M2Crypto xmlsec"}
apt-get update -q >/dev/null
apt-get install -qy --no-install-recommends python3 python3-venv python3-dev gcc g++ make \
    ca-certificates >/dev/null
dpkg-query -W -f '${Package}\n' | sort >/tmp/baseline
pkgpls() { PYTHONPATH=/src/src python3 -m pkgpls "$@"; }
for p in $packages; do
    got="" status=""
    rm -rf /tmp/venv && python3 -m venv /tmp/venv
    for round in 1 2 3 4 5; do
        # Only this package from source; its build tools come as wheels, as pip does by default
        /tmp/venv/bin/pip install -q --no-cache-dir --no-binary "$p" "$p" >/tmp/log 2>&1 &&
            status="OK rounds=$round" && break
        new=""
        for name in $(pkgpls find - --format packages </tmp/log 2>/dev/null); do
            case " $got " in *" $name "*) ;; *) new="$new $name" ;; esac
        done
        [ -z "$new" ] && status="no answer, round $round" && cp /tmp/log "$logs/$p.log" && break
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
