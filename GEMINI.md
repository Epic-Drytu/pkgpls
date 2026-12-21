# pkgpls

When a command fails because a shared library, a C header, a pkg-config module, a program or a
GLIBC version is missing, do not guess the package name and do not ask the user to paste the
error. Call the `find_package` tool of the pkgpls MCP server with the command's output, then
`verify_packages` with the packages it names. Install only the packages it calls official, run
the command again, and ask the user before installing any other.

Before writing the system packages of a Dockerfile, call `scan_files` on the virtualenv, the
binary or the directory, with the base image as the distro.

The tools and their arguments, so there is no need to read their schemas first:

- `find_package` `{"text": "<the whole output or log>", "distro": "ubuntu:24.04"}`: one call
  for every missing name in the text. Without `distro` it answers for this machine's release;
  `"all"` answers for all 22.
- `verify_packages` `{"packages": ["libfoo1", "libbar-dev"]}`: one call for all of them. It says
  which are official and which are installed already.
- `scan_files` `{"paths": ["<file or directory>"], "distro": "debian:13"}`: one release.
- `where_runs` `{"paths": ["<file or directory>"]}`: every release at once, so call it once
  instead of `scan_files` for each release.
