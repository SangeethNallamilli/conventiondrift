"""Site finding for the type-hints checker (INTERFACES I-10; AC-F3.8, D-PM-05 #9).

Every ``def`` and ``async def`` is one site, at its ``def`` line: ``annotated`` when it has at
least one parameter or return annotation, else ``unannotated``. A first positional parameter
named ``self`` or ``cls`` is ignored, so its annotation alone doesn't make a function annotated.
Lambdas can't be annotated and are not sites. Test and script files count like any other.
"""

import ast
from typing import Final

from conventiondrift.model import FileContext, Site

__all__ = ["IGNORED_FIRST", "is_annotated", "type_hint_sites"]

IGNORED_FIRST: Final = frozenset({"self", "cls"})
"""Names of a first positional parameter whose annotation doesn't count."""


def is_annotated(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """Whether the function has a return annotation or an annotation on a counted parameter."""
    if node.returns is not None:
        return True
    args = node.args
    posonly = args.posonlyargs
    pos = args.args
    if posonly:
        start = 1 if posonly[0].arg in IGNORED_FIRST else 0
        for index in range(start, len(posonly)):
            if posonly[index].annotation is not None:
                return True
        start = 0
    else:
        start = 1 if pos and pos[0].arg in IGNORED_FIRST else 0
    for index in range(start, len(pos)):
        if pos[index].annotation is not None:
            return True
    for param in args.kwonlyargs:
        if param.annotation is not None:
            return True
    if args.vararg is not None and args.vararg.annotation is not None:
        return True
    return args.kwarg is not None and args.kwarg.annotation is not None


def type_hint_sites(node: ast.AST, ctx: FileContext) -> tuple[Site, ...]:
    """Handler for ``def`` and ``async def``; any other node gives no site."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        option = "annotated" if is_annotated(node) else "unannotated"
        return (Site(ctx.path, node.lineno, node.col_offset, option),)
    return ()
