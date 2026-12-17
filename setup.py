"""Build configuration for the optional native AST walker (CON-59 / T-034).

The extension is intentionally optional: if no C compiler is available (or
compilation fails), setuptools logs the failure and builds/installs the
pure-Python package, which runs the fallback walker in
``conventiondrift.checkers.walk``. Parsing always stays in Python.
"""

from setuptools import Extension, setup

setup(
    ext_modules=[
        Extension(
            "conventiondrift._native_walk",
            sources=["src/conventiondrift/_native_walk.c"],
            optional=True,
        )
    ]
)
