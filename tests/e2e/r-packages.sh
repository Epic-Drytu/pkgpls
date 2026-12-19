#!/bin/sh
# CRAN packages that need system libraries, installed as an agent with pkgpls would: install,
# let pkgpls read the failure, install what it names, try again (up to 5 rounds).
# Run as root in a throwaway Debian with this repository at /src:
#   docker run --rm -v "$PWD:/src:ro" debian:13 sh /src/tests/e2e/r-packages.sh
# Prints one line per package: OK and the rounds it took, or where it stopped.
set -u
packages=${PACKAGES:-"xml2 curl openssl systemfonts textshaping ragg units gert magick RPostgres
odbc XML png jpeg tiff gmp Rmpfr gsl sodium ssh fftw Cairo pdftools protolite hdf5r"}
apt-get update -q >/dev/null
apt-get install -qy --no-install-recommends r-base-core r-base-dev ca-certificates python3 >/dev/null
dpkg-query -W -f '${Package}\n' | sort >/tmp/baseline
pkgpls() { PYTHONPATH=/src/src python3 -m pkgpls "$@"; }
for p in $packages; do
    got="" status=""
    for round in 1 2 3 4 5; do
        Rscript -e "install.packages('$p', repos='https://cloud.r-project.org')" >/tmp/log 2>&1
        if Rscript -e "library($p)" >/dev/null 2>&1; then status="OK rounds=$round" && break; fi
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
