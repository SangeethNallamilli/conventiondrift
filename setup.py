"""Build configuration for the optional native walker and report writer (CON-59).

Both extensions are intentionally optional: if no C compiler is available (or
compilation fails), setuptools logs the failure and builds/installs the
pure-Python package, which runs the fallback walker/report writer in
``conventiondrift.checkers.walk`` and ``conventiondrift.render.jsonreport``.
Parsing always stays in Python.
"""

from setuptools import Extension, setup

setup(
    ext_modules=[
        Extension(
            "conventiondrift._native_walk",
            sources=["src/conventiondrift/_native_walk.c"],
            optional=True,
        ),
        Extension(
            "conventiondrift._native_report",
            sources=["src/conventiondrift/_native_report.c"],
            optional=True,
        ),
    ]
)
