import pytest

from sysneeds.opened import names_opened


@pytest.mark.parametrize(
    ("code", "names"),
    [
        ('ffi.dlopen("libcairo.so.2")', {"libcairo.so.2"}),
        ("CDLL(ctypes.util.find_library('magic'))", {"magic"}),
        ("find_library( 'usb-1.0' )", {"usb-1.0"}),
        ('cdll.LoadLibrary("libfoo.so")', {"foo"}),
        (
            'names = ("libpango-1.0.so.0",\n "libpango.dylib")\n_dlopen(ffi, *names)',
            {"libpango-1.0.so.0"},
        ),
        ("find_library('objc')", set()),
        ('print("libcairo.so.2")', set()),  # nothing here loads a library
        ("dlopen(name)", set()),
        ("", set()),
    ],
)
def test_names_in_python_code(tmp_path, code, names):
    path = tmp_path / "a.py"
    path.write_text(code)
    assert names_opened(path) == names


def test_code_in_any_encoding_is_read(tmp_path):
    path = tmp_path / "a.py"
    path.write_bytes(b"# \xff\xfe\nCDLL('libm2.so.1')")
    assert names_opened(path) == {"libm2.so.1"}
