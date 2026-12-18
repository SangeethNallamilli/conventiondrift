"""Build configuration for the optional native walker, report writer and parser (CON-59).

All three extensions are intentionally optional: if no C compiler is available (or
compilation fails), setuptools logs the failure and builds/installs the
pure-Python package, which runs the fallback walker/report writer and Python
parser in ``conventiondrift.checkers.walk`` and
``conventiondrift.render.jsonreport``. They use CPython's stable ABI
(``Py_LIMITED_API=0x030B0000``) so one abi3 binary per platform works on Python
3.11 and later, including the prebuilt Action native delivery path. The native
parser handles only a certified ASCII subset and falls back to Python otherwise.
"""

from pathlib import Path

from setuptools import Extension, setup

try:
    from setuptools.command.bdist_wheel import bdist_wheel as _bdist_wheel
except ImportError:  # pragma: no cover - the pinned build lock always has bdist_wheel
    _bdist_wheel = None

NATIVE_DEFINE_MACROS = [("Py_LIMITED_API", "0x030B0000")]

if _bdist_wheel is not None:

    class bdist_wheel(_bdist_wheel):
        """Tag an abi3 wheel only when at least one optional native extension built."""

        def get_tag(self):  # type: ignore[no-untyped-def]
            package_dir = Path(self.bdist_dir) / "conventiondrift"
            has_native = package_dir.is_dir() and any(
                path.name.startswith(("_native_walk.", "_native_report.", "_native_parse."))
                and path.suffix in {".so", ".pyd"}
                for path in package_dir.iterdir()
            )
            if not has_native:
                self.root_is_pure = True
                self.py_limited_api = False
            return super().get_tag()

    _cmdclass = {"bdist_wheel": bdist_wheel}
else:  # pragma: no cover
    _cmdclass = {}

setup(
    ext_modules=[
        Extension(
            "conventiondrift._native_walk",
            sources=["src/conventiondrift/_native_walk.c"],
            define_macros=NATIVE_DEFINE_MACROS,
            py_limited_api=True,
            optional=True,
        ),
        Extension(
            "conventiondrift._native_report",
            sources=["src/conventiondrift/_native_report.c"],
            define_macros=NATIVE_DEFINE_MACROS,
            py_limited_api=True,
            optional=True,
        ),
        Extension(
            "conventiondrift._native_parse",
            sources=["src/conventiondrift/_native_parse.c"],
            define_macros=NATIVE_DEFINE_MACROS,
            py_limited_api=True,
            optional=True,
        ),
    ],
    options={"bdist_wheel": {"py_limited_api": "cp311"}},
    cmdclass=_cmdclass,
)
