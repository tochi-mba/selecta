"""How tangled each Python function is, counted the same way by tools/smell_scan.py and
tests/test_complexity_ceiling.py.

A function's own complexity is McCabe's count over its own code: one, plus one for each branch,
loop, except, conditional expression, assert, comprehension and match case, plus one for each
extra operand of `and` / `or`. Functions nested inside it count on their own, not towards it.
Standard library only, so both callers load it without the app's packages.
"""

from __future__ import annotations

import ast

BRANCHES = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.IfExp, ast.Assert,
            ast.comprehension, ast.match_case)
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
# Complexity a function may have before any of it counts against its file's ceiling.
EASY = 10


def own_nodes(fn):
    """The nodes of a function that are not inside a function nested in it."""
    stack = list(ast.iter_child_nodes(fn))
    while stack:
        node = stack.pop()
        yield node
        if not isinstance(node, FUNCTIONS):
            stack.extend(ast.iter_child_nodes(node))


def own_complexity(fn):
    """McCabe complexity of the function's own code, and its own lines (nested functions excluded),
    and how many functions are nested in it."""
    score, lines, nested = 1, (fn.end_lineno or fn.lineno) - fn.lineno + 1, 0
    for node in own_nodes(fn):
        if isinstance(node, BRANCHES):
            score += 1
        elif isinstance(node, ast.BoolOp):
            score += len(node.values) - 1
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            nested += 1
            lines -= (node.end_lineno or node.lineno) - node.lineno + 1
    return score, max(lines, 1), nested


def excess(text: str) -> int:
    """The file's complexity above EASY, summed over every function in it (0 if it won't parse)."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return 0
    return sum(
        max(0, own_complexity(node)[0] - EASY)
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    )
