"""What tests/e2e/r-packages.sh found on Fedora 45, run by Epic-Drytu in #23."""

from __future__ import annotations

import pytest

from pkgpls.distro import find_distro
from pkgpls.survey import names_in, provider

UNITS = """\
checking for udunits2.h... no
checking for udunits2/udunits2.h... no
checking for ut_read_xml in -ludunits2... no
configure: error: in '/tmp/RtmpPqrzMP/R.INSTALL18a61e7366bc/units':
  Configuration failed because libudunits2.so was not found. Try installing:
"""


@pytest.mark.parametrize(
    ("release", "package"),
    [
        ("debian:13", "libudunits2-dev"),
        ("fedora:45", "udunits2-devel"),
        ("alpine:3.25", "udunits-dev"),
        ("opensuse:16.0", "udunits2-devel"),
    ],
)
def test_units_needs_udunits2(release: str, package: str) -> None:
    distro = find_distro(release)
    assert {provider(name, distro) for name in names_in(UNITS)} == {package}
