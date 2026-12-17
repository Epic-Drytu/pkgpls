"""Run every CI job on this machine, without Docker or GitHub.

The e2e job runs in throwaway copies of the official images, isolated with bubblewrap.

    python tools/local_ci.py                  # everything
    python tools/local_ci.py debian:13 arch   # only the e2e job, on these images
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).parents[1]
CACHE = ROOT / ".local-ci"
REGISTRY = "https://registry-1.docker.io/v2/library"
TOKEN = "https://auth.docker.io/token?service=registry.docker.io&scope=repository:library/{}:pull"
MANIFESTS = ", ".join(
    f"application/vnd.{kind}+json"
    for kind in (
        "oci.image.index.v1",
        "oci.image.manifest.v1",
        "docker.distribution.manifest.list.v2",
        "docker.distribution.manifest.v2",
    )
)
IMAGES = (
    "alpine:3.24", "alpine:3.25", "archlinux:latest", "debian:12", "debian:13",
    "fedora:44", "fedora:45", "ubuntu:22.04", "ubuntu:24.04", "ubuntu:26.04",
)  # fmt: skip
CHECKS = (
    ("ruff", "check", "."),
    ("ruff", "format", "--check", "."),
    ("mypy",),
    ("shellcheck", "tests/e2e/run.sh"),
    ("pytest", "-q", "--cov=sysneeds", "--cov-branch", "--cov-fail-under=95"),
)


def fetch(url: str, token: str = "") -> bytes:
    headers = {"Accept": MANIFESTS}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=120) as response:
        data: bytes = response.read()
    return data


def layers(image: str) -> list[Path]:
    """Download the image once, checking every layer against its digest."""
    name, tag = image.split(":")
    folder = CACHE / f"{name}-{tag}"
    if not folder.exists():
        token = json.loads(fetch(TOKEN.format(name)))["token"]
        manifest = json.loads(fetch(f"{REGISTRY}/{name}/manifests/{tag}", token))
        if "manifests" in manifest:
            digest = next(
                entry["digest"]
                for entry in manifest["manifests"]
                if entry["platform"]["architecture"] == "amd64"
            )
            manifest = json.loads(fetch(f"{REGISTRY}/{name}/manifests/{digest}", token))
        partial = folder.with_suffix(".partial")
        shutil.rmtree(partial, ignore_errors=True)
        partial.mkdir(parents=True)
        for index, layer in enumerate(manifest["layers"]):
            data = fetch(f"{REGISTRY}/{name}/blobs/{layer['digest']}", token)
            if f"sha256:{hashlib.sha256(data).hexdigest()}" != layer["digest"]:
                raise SystemExit(f"{image}: layer {index} does not match its digest")
            (partial / f"{index}.tar").write_bytes(data)
        partial.rename(folder)
    return sorted(folder.iterdir())


def e2e(image: str) -> bool:
    archives = layers(image)
    with tempfile.TemporaryDirectory(dir=CACHE, prefix="root-") as folder:
        root = Path(folder)
        for archive in archives:
            tar = ["tar", "-xf", str(archive), "-C", folder, "--no-same-owner", "--exclude=dev/*"]
            subprocess.run(tar, check=True)
        subprocess.run(["chmod", "-R", "u+rwX", folder], check=True)

        # Only one user exists in the container, so package managers cannot switch to theirs.
        if (root / "etc/apt").is_dir():
            (root / "etc/apt/apt.conf.d/99one-user").write_text('APT::Sandbox::User "root";\n')
        pacman = root / "etc/pacman.conf"
        if pacman.exists():
            text = pacman.read_text().replace("\nDownloadUser", "\n#DownloadUser")
            text = text.replace("\nCheckSpace", "\n#CheckSpace")
            pacman.write_text(text.replace("[options]", "[options]\nDisableSandbox", 1))
        (root / "etc/resolv.conf").unlink(missing_ok=True)
        (root / "etc/resolv.conf").write_text(Path("/etc/resolv.conf").read_text())

        # The project is mounted read-only and nothing else of this machine is visible.
        command = [
            "bwrap", "--bind", folder, "/", "--dev", "/dev", "--proc", "/proc",
            "--tmpfs", "/tmp", "--ro-bind", str(ROOT), "/src",
            "--unshare-all", "--share-net", "--die-with-parent",
            "--uid", "0", "--gid", "0", "--cap-add", "ALL",
            "--clearenv", "--setenv", "HOME", "/root", "--setenv", "LANG", "C.UTF-8",
            "--setenv", "PATH", "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
            "sh", "/src/tests/e2e/run.sh",
        ]  # fmt: skip
        passed = subprocess.run(command, check=False).returncode == 0
        subprocess.run(["chmod", "-R", "u+rwX", folder], check=True)
    return passed


def main() -> int:
    if not shutil.which("bwrap"):
        raise SystemExit("bubblewrap is needed (the bwrap command)")
    CACHE.mkdir(exist_ok=True)
    results = {}
    if not sys.argv[1:]:
        for check in CHECKS:
            results[" ".join(check)] = subprocess.run(check, cwd=ROOT, check=False).returncode == 0
    for image in sys.argv[1:] or IMAGES:
        results[f"e2e {image}"] = e2e(image)
    print()
    for name, passed in results.items():
        print("ok    " if passed else "FAILED", name)
    return 0 if all(results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
