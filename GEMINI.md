# pkgpls

When a command fails because a shared library, a C header, a pkg-config module, a program or a
GLIBC version is missing, do not guess the package name and do not ask the user to paste the
error. Call the `find_package` tool of the pkgpls MCP server with the command's output, then
`verify_packages` with the packages it names. Install only the packages it calls official, run
the command again, and ask the user before installing any other.

Before writing the system packages of a Dockerfile, call `scan_files` on the virtualenv, the
binary or the directory, with the base image as the distro.
