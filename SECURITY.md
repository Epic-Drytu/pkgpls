# Security

pkgpls parses files that may be hostile, and prints package names people paste into root shells.
Please report problems privately through "Report a vulnerability" in the Security tab.

In scope: code execution, hangs or memory exhaustion caused by a crafted file, an error message or
an MCP request; terminal or CI log injection through names in a file; and any way to get a wrong
or a malicious package name into the shipped maps or the printed commands.

## What pkgpls does and does not do

- It never installs, downloads or runs anything. It prints commands; you or your agent run them.
- It reads files only to look at their ELF headers, and Python files only for library names.
- The MCP server reads requests on stdin and answers on stdout. It opens no network port.

## Threats and what stops them

| Threat | Defence |
|---|---|
| An agent invents a package name that an attacker has registered ("slopsquatting") | Every name pkgpls prints comes from an official distro index or from NVIDIA's wheels on PyPI. It prints nothing it has not found there. |
| A tampered map, on a mirror or in an installed copy, carries `foo; curl … \| sh` | Names are checked against `[A-Za-z0-9][A-Za-z0-9+._-]*` when the maps are built and again each time one is read. Anything else counts as not found. |
| A crafted ELF file or log hangs or crashes pkgpls | Bounded reads, a cap on tags and strings, regular expressions tested for linear time on hostile input, and fuzzing with Hypothesis. |
| Escape sequences or CI commands in file names rewrite the terminal or the log | Control characters in names are replaced before printing, and so are GitHub Actions commands. JSON output escapes them. |
| A runaway agent floods the MCP server | Requests are capped at 4 MiB of text and 256 paths. A malformed or deeply nested message gets an error, and the session goes on. |
| A dependency of pkgpls is compromised | pkgpls has none at run time. The build backend is pinned. |
| The package on PyPI differs from this repository | Builds are reproducible: `python -m build` gives the same wheel, byte for byte. Releases from GitHub Actions use trusted publishing, so no PyPI token is stored, and PyPI keeps attestations of where each file was built. |
| A workflow leaks or misuses its token | Actions are pinned by commit, permissions are read-only by default, checkouts do not keep credentials, and the workflows pass [zizmor](https://docs.zizmor.sh). |
| The weekly map refresh brings in poisoned data | It only opens a pull request, which a maintainer reviews. Maps are built over HTTPS from the distros' own servers, and a map with too few libraries is refused. |

## Checking a release

Each GitHub release names the commit its PyPI files were built from. Build that commit and compare:

```bash
pip download pkgpls==0.4.0 --no-deps -d from-pypi
git clone https://github.com/lucas-gonzales-dev/pkgpls && cd pkgpls
git checkout 8c161fc  # the commit named in the release notes
python -m build && sha256sum dist/*.whl ../from-pypi/*.whl
```

The two hashes must match.
