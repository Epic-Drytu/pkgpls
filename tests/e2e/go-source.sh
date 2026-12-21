#!/bin/sh
# Go packages that call C through cgo, built as an agent with pkgpls would: go build, let
# pkgpls read the failure, install what it names, try again.
# Run as root in a throwaway Debian, Fedora or Alpine with this repository at /src:
#   docker run --rm -v "$PWD:/src:ro" debian:13 sh /src/tests/e2e/go-source.sh
#   docker run --rm -v "$PWD:/src:ro" fedora:45 sh /src/tests/e2e/go-source.sh
#   docker run --rm -v "$PWD:/src:ro" alpine:3.25 sh /src/tests/e2e/go-source.sh
# Prints one line per package: OK and the rounds it took, or where it stopped.
# A package is "import/path" or "import/path:build,tags".
set -u
logs=${LOGS:-/tmp} # where the log of every failed round is kept
rounds=${ROUNDS:-8} # a C build stops at the first missing header, so one per round
packages=${PACKAGES:-"github.com/google/gopacket/pcap
github.com/mattn/go-sqlite3:libsqlite3
github.com/go-gl/glfw/v3.3/glfw
github.com/veandco/go-sdl2/sdl
github.com/gordonklaus/portaudio
github.com/pebbe/zmq4
github.com/seccomp/libseccomp-golang
github.com/msteinert/pam/v2
github.com/proglottis/gpgme
github.com/linxGnu/grocksdb
github.com/davidbyttow/govips/v2/vips
gopkg.in/gographics/imagick.v3/imagick
github.com/confluentinc/confluent-kafka-go/v2/kafka:dynamic
github.com/go-gst/go-gst/pkg/gst
github.com/gotk3/gotk3/gtk"}
if command -v apt-get >/dev/null; then
    apt-get update -q >/dev/null
    install() { apt-get install -qy --no-install-recommends "$@" >/dev/null 2>&1; }
    installed() { dpkg-query -W -f '${Package}\n' | sort; }
    purge() { apt-get purge -qy "$@" >/dev/null 2>&1; }
    install golang-go gcc libc6-dev git python3 ca-certificates
elif command -v dnf >/dev/null; then
    install() { dnf install -qy --setopt=install_weak_deps=False "$@" >/dev/null 2>&1; }
    installed() { rpm -qa --qf '%{NAME}\n' | sort -u; }
    purge() { dnf remove -qy "$@" >/dev/null 2>&1; }
    install golang gcc glibc-devel git python3
else
    install() { apk add -q "$@" >/dev/null 2>&1; }
    installed() { apk info -q | sort; }
    purge() { apk del -q "$@" >/dev/null 2>&1; }
    install go build-base git python3
fi
installed >/tmp/baseline
pkgpls() { PYTHONPATH=/src/src python3 -m pkgpls "$@"; }
export GOPATH=/tmp/go GOCACHE=/tmp/gocache GOFLAGS=-p=1 GOTOOLCHAIN=auto CGO_ENABLED=1
for spec in $packages; do
    path=${spec%%:*} tags="" got="" status=""
    case $spec in *:*) tags=${spec#*:} ;; esac
    name=$(echo "$path" | tr / _)
    rm -rf /tmp/p && mkdir /tmp/p
    printf 'package main\n\nimport _ "%s"\n\nfunc main() {}\n' "$path" >/tmp/p/main.go
    (cd /tmp/p && go mod init p >/dev/null 2>&1 && go get "$path" >/tmp/get.log 2>&1) ||
        { echo "$path go get failed: $(tail -1 /tmp/get.log)" && continue; }
    for round in $(seq "$rounds"); do
        (cd /tmp/p && go build -tags "$tags" -o /dev/null .) >/tmp/log 2>&1 &&
            status="OK rounds=$round" && break
        cp /tmp/log "$logs/$name.$round.log"
        new=""
        for found in $(pkgpls find - --format packages </tmp/log 2>/dev/null); do
            case " $got " in *" $found "*) ;; *) new="$new $found" ;; esac
        done
        [ -z "$new" ] && status="no answer, round $round" && break
        got="$got$new"
        # shellcheck disable=SC2086
        install $new || { status="install refused:$new" && break; }
    done
    echo "$path ${status:-gave up} |$got"
    # Back to the same system for the next package: remove every package added
    added=$(installed | comm -13 /tmp/baseline -)
    # shellcheck disable=SC2086
    [ -n "$added" ] && purge $added
done
