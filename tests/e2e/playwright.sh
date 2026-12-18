#!/bin/sh
# Playwright's browsers on Fedora, where `playwright install-deps` does not work.
# Run as root in a throwaway Fedora image with this repository at /src:
#   docker run --rm -v "$PWD:/src:ro" fedora sh /src/tests/e2e/playwright.sh
set -e
dnf install -qy python3 python3-pip >/dev/null
python3 -m venv /tmp/v
# shellcheck disable=SC1091
. /tmp/v/bin/activate
cp -R /src /tmp/src && rm -rf /tmp/src/.local-ci /tmp/src/.git
pip install -q playwright /tmp/src
cat > /tmp/open.py <<'P'
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    page = p.chromium.launch().new_page()
    page.goto("data:text/html,<h1>opened</h1>")
    print("browser works:", page.inner_text("h1"))
P
# Playwright's own Node needs libatomic: the error names the library.
if ! playwright install chromium > /tmp/err 2>&1; then
    # shellcheck disable=SC2046 # one package per word
    dnf install -qy $(sysneeds find - --format packages < /tmp/err) >/dev/null
    playwright install chromium >/dev/null
fi
# The loader names one missing library per run. A scan of the browser names them all at once.
if python /tmp/open.py >/dev/null 2>&1; then echo "UNEXPECTED: it worked before"; exit 1; fi
# shellcheck disable=SC2046 # one package per word
dnf install -qy $(sysneeds scan /root/.cache/ms-playwright --format packages) >/dev/null
python /tmp/open.py
