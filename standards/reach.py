"""S3 helpers: ways code could reach past what it was handed, read from the code without running it.

These are the routes a handed database connection could be unwrapped by (private attributes, Python's own
attributes, getattr and friends under any name) and the ways a module object could be passed around under another
name so its private parts are used unseen. Python cannot be sealed from inside, so these rules forbid the tools of
reaching, not each use of them.
"""

import ast
from pathlib import Path

from standards.repo import dotted

ALLOWED_DUNDERS = {"__name__", "__init__", "__version__"}  # harmless facts about a class or package
ATTRIBUTE_TOOLS = {"getattr", "setattr", "delattr", "hasattr", "vars", "attrgetter", "methodcaller"}


def _class_attributes(cls: ast.ClassDef) -> set[str]:
    """Return the attributes a class defines itself: methods, class-level names, __slots__ and self.x it assigns."""
    names: set[str] = set()
    for node in ast.walk(cls):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            names.add(node.name)
        elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store):
            names.add(node.attr)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            names.add(node.value)  # names in __slots__
    return names


def _own_private_uses(tree: ast.Module) -> set[int]:
    """Return the attribute nodes that are a class reading its own private attribute through self or cls."""
    allowed: set[int] = set()
    for cls in (n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)):
        own = _class_attributes(cls)
        for method in (n for n in cls.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))):
            first = method.args.posonlyargs + method.args.args
            if not first:
                continue
            for node in ast.walk(method):
                if (
                    isinstance(node, ast.Attribute)
                    and isinstance(node.value, ast.Name)
                    and node.value.id == first[0].arg
                    and node.attr in own
                ):
                    allowed.add(id(node))
    return allowed


def reach_problems(tree: ast.Module) -> list[str]:
    """Return every use of private or Python-internal attributes, and of getattr-like tools under any name."""
    own = _own_private_uses(tree)
    problems = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr.startswith("__"):
            if node.attr not in ALLOWED_DUNDERS:
                problems.append(f"line {node.lineno}: uses Python's internal {node.attr}")
        elif isinstance(node, ast.Attribute) and node.attr.startswith("_") and id(node) not in own:
            problems.append(f"line {node.lineno}: reaches into private {node.attr} of another object")
        elif isinstance(node, ast.Name) and node.id in ATTRIBUTE_TOOLS:
            problems.append(f"line {node.lineno}: uses {node.id}, which reaches attributes by name")
        elif isinstance(node, ast.Attribute) and node.attr in ATTRIBUTE_TOOLS:
            problems.append(f"line {node.lineno}: uses {node.attr}, which reaches attributes by name")
        elif isinstance(node, ast.alias) and node.name.split(".")[-1] in ATTRIBUTE_TOOLS:
            problems.append(f"imports {node.name}, which reaches attributes by name")
    return problems


def _is_repo_module(root: Path, dotted_name: str) -> bool:
    """Return True if a dotted name is a Python file or package folder in the repo."""
    path = root.joinpath(*dotted_name.split("."))
    return path.with_suffix(".py").is_file() or path.is_dir()


def _module_chains(root: Path, path: Path, tree: ast.Module) -> set[str]:
    """Return every name or dotted chain in a file that stands for a whole module (import x.y, from . import z)."""
    package = list(path.relative_to(root).parent.parts)
    chains: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                parts = a.name.split(".")
                chains |= {a.asname} if a.asname else {".".join(parts[: i + 1]) for i in range(len(parts))}
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                parent = package[: len(package) - (node.level - 1)]
                base = ".".join([*parent, *([node.module] if node.module else [])])
            chains |= {a.asname or a.name for a in node.names if _is_repo_module(root, f"{base}.{a.name}")}
    return chains


def _locals(function: ast.AST) -> set[str]:
    """Return the names a function binds for itself: its parameters and what it assigns."""
    args = function.args  # type: ignore[attr-defined]
    names = {a.arg for a in [*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg] if a}
    return names | {n.id for n in ast.walk(function) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}


def modules_passed_around(root: Path, path: Path, tree: ast.Module) -> list[str]:
    """Return places where an imported module is used as a value (x = iface), which would hide what is used."""
    chains = _module_chains(root, path, tree)
    bases = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    problems: list[str] = []

    def visit(node: ast.AST, shadowed: set[str]) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            shadowed = shadowed | _locals(node)
        if isinstance(node, (ast.Name, ast.Attribute)) and id(node) not in bases:
            chain = dotted(node)
            loading = isinstance(getattr(node, "ctx", None), ast.Load)
            if loading and chain in chains and chain.split(".")[0] not in shadowed:
                problems.append(f"line {node.lineno}: uses the module {chain} as a value; use its names directly")
                return
        for child in ast.iter_child_nodes(node):
            visit(child, shadowed)

    visit(tree, set())
    return problems
