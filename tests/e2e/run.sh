#!/bin/sh
# Prove the whole promise in a clean container: the import fails, sysneeds names the
# package, and the same import works after installing exactly that.
set -eu
python3 -m venv /tmp/app
/tmp/app/bin/pip install -q pyodbc
python3 -m venv /tmp/tool
/tmp/tool/bin/pip install -q /src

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
# shellcheck disable=SC2086 # one argument per package
$INSTALL $packages
/tmp/tool/bin/sysneeds check /tmp/app
/tmp/app/bin/python -c 'import pyodbc; print("import works, pyodbc", pyodbc.version)'
