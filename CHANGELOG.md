# Changelog

## Unreleased

- Files that change, shrink or vanish during a scan no longer stop it.
- Forbidden paths, system files that are not UTF-8, narrow terminal encodings, closed pipes, full
  disks and Ctrl+C end with a clear result instead of a traceback.
- A crafted file can no longer use more than a few megabytes of memory.
- Kernel files that block their reader, such as `/proc/kmsg`, are skipped.
- The Action no longer imports Python modules from the project it scans.
- Library names can no longer imitate GitHub Actions log commands or break the job summary.
- Install commands for the current machine leave out `-y`.
- `libjack.so.0` maps to the default `libjack-jackd2-0`. `libjack0` would make apt remove it. The
  same goes for `libappindicator3.so.1`, `libc++.so.1` and `libomp.so.5`.
- Maps no longer name a fixed version of the NVIDIA driver.
- Unattended apt commands include `--no-remove`.
- Packages that Ubuntu no longer publishes are left out of the maps.

## 0.1.0

First release: `scan` and `check` for Debian, Ubuntu, Fedora, Alpine and Arch, and a GitHub Action.
