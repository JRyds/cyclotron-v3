"""Shared helpers for the rules: which files exist and what each Python file imports or loads at runtime."""

import ast
from pathlib import Path

TOP_LEVEL_FOLDERS = ("app", "core", "modules", "standards", "tools", "tests")
ROOT_FILES = ("conftest.py",)
SKIPPED_TOP = {".git", ".venv", "node_modules", ".pytest_cache", ".ruff_cache"}  # tool folders at the repo root only
DYNAMIC_NAMES = {
    "__import__", "exec", "eval", "compile", "import_module", "resolve_name", "locate", "__builtins__", "globals",
    "locals", "breakpoint",
}  # fmt: skip
DYNAMIC_ATTRIBUTES = {"import_module", "spec_from_file_location", "module_from_spec", "run_module", "run_path"}
DYNAMIC_MODULES = {"importlib", "pkgutil", "runpy", "pydoc", "builtins"}
HIDDEN_ATTRIBUTES = {
    "__globals__",
    "__builtins__",
    "__code__",
    "__closure__",
    "cell_contents",
    "__getattribute__",
    "__subclasses__",
    "f_globals",
    "f_locals",
    "f_back",
    "tb_frame",
    "gi_frame",
    "cr_frame",
}


def skipped(root: Path, path: Path) -> bool:
    """Return True for Python's own caches and for tool folders at the repo root, which hold no code of ours.

    A folder named like a tool folder anywhere else (modules/fit/node_modules, say) is checked like any other.
    """
    parts = path.relative_to(root).parts
    return "__pycache__" in parts or (len(parts) > 0 and parts[0] in SKIPPED_TOP)


def python_files(root: Path, folder: str | None = None) -> list[Path]:
    """Return every Python file under the repo, or under one folder, skipping only tool caches and data/."""
    base = root / folder if folder else root
    if not base.is_dir():
        return []
    return sorted(p for p in base.rglob("*.py") if not skipped(root, p))


def parse(path: Path) -> ast.Module:
    """Parse a Python file, accepting a byte-order mark as Python itself does.

    A file that is not valid Python reads as empty here, so no rule crashes on it; S9 reports it instead.
    """
    try:
        return ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
    except (SyntaxError, UnicodeDecodeError, ValueError):
        return ast.Module(body=[], type_ignores=[])


def unparsable(path: Path) -> str | None:
    """Return why a Python file cannot be read as Python, or None if it can."""
    try:
        ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
    except (SyntaxError, UnicodeDecodeError, ValueError) as exc:
        return f"{type(exc).__name__}: {exc}"
    return None


def _from_module(package: list[str], node: ast.ImportFrom) -> str:
    """Return the full dotted module a `from ... import` reads from, relative imports resolved."""
    if not node.level:
        return node.module or ""
    base = package[: len(package) - (node.level - 1)] if node.level > 1 else package
    return ".".join([*base, node.module] if node.module else base)


def imported_from(root: Path, path: Path) -> list[tuple[str, str]]:
    """Return (module, name) for every `from module import name` in a file."""
    package = list(path.relative_to(root).parent.parts)
    return [
        (_from_module(package, node), alias.name)
        for node in ast.walk(parse(path))
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
    ]


def resolved_imports(root: Path, path: Path) -> set[str]:
    """Return every dotted name a file imports, relative imports resolved."""
    names = {alias.name for node in ast.walk(parse(path)) if isinstance(node, ast.Import) for alias in node.names}
    for module, name in imported_from(root, path):
        names |= {module, f"{module}.{name}"}
    return names


def _module_aliases(tree: ast.Module, module: str) -> set[str]:
    """Return every name a file binds to the given module (import sys, import sys as s)."""
    return {
        (a.asname or a.name)
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for a in node.names
        if a.name == module
    }


def dynamic_loading(path: Path) -> list[str]:
    """Return descriptions of runtime imports, code execution or reaching into loaded modules."""
    tree = parse(path)
    sys_names = _module_aliases(tree, "sys")
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Attribute) and func.attr in DYNAMIC_ATTRIBUTES:
                found.append(f"line {node.lineno}: {func.attr}()")
        elif isinstance(node, ast.Import):
            found += [f"line {node.lineno}: imports {a.name}" for a in node.names if _dynamic_module(a.name)]
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if _dynamic_module(module):
                found.append(f"line {node.lineno}: imports {module}")
            elif module == "sys" and any(a.name == "modules" for a in node.names):
                found.append(f"line {node.lineno}: imports sys.modules")
        elif isinstance(node, ast.Name) and node.id in DYNAMIC_NAMES:  # called or kept under another name
            found.append(f"line {node.lineno}: uses {node.id}")
        elif isinstance(node, ast.Attribute):
            if node.attr in HIDDEN_ATTRIBUTES:
                found.append(f"line {node.lineno}: uses {node.attr}")
            elif node.attr == "modules" and isinstance(node.value, ast.Name) and node.value.id in sys_names:
                found.append(f"line {node.lineno}: uses sys.modules")
    return found


def _dynamic_module(name: str) -> bool:
    """Return True for standard modules whose job is loading or running code."""
    return name.split(".")[0] in DYNAMIC_MODULES


def dotted(node: ast.AST) -> str | None:
    """Return an attribute chain such as modules.fit.interface.parse as text, or None."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        return ".".join([node.id, *reversed(parts)])
    return None


def segments_match(name: str, prefix: str) -> bool:
    """Return True if a dotted name is the prefix or sits inside it, compared by whole segments."""
    return name == prefix or name.startswith(prefix + ".")


# Which tests pytest would collect and run, read without running them. Strict on purpose: a test counts only
# if pytest would run it every time (no skip or xfail mark, no fixture decorator, no mark under another name,
# no empty parametrize).
STOPPING_MARKS = {"skip", "skipif", "xfail"}
RUNNING_MARKS = {"parametrize", "usefixtures", "filterwarnings", "timeout"}


def collected_tests(path: Path) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
    """Return the test functions pytest would collect and run in a test file.

    Only top-level test functions and test methods of top-level Test classes without __init__ are collected.
    A file or class that sets __test__ to anything but True, or whose pytestmark stops tests, runs nothing.
    """
    tree = parse(path)
    if _switched_off(tree.body):
        return []
    found = [n for n in tree.body if _is_running_test(n)]
    for cls in (n for n in tree.body if isinstance(n, ast.ClassDef) and n.name.startswith("Test")):
        has_init = any(isinstance(n, ast.FunctionDef) and n.name == "__init__" for n in cls.body)
        if not has_init and not _switched_off(cls.body) and all(_runs_with(d) for d in cls.decorator_list):
            found += [n for n in cls.body if _is_running_test(n)]
    return found


def _is_running_test(node: ast.stmt) -> bool:
    """Return True for a test function that runs every time and checks something.

    Every decorator must still let it run, it must not skip itself, and it must assert or expect an error.
    """
    is_test = isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test")
    if not is_test or not all(_runs_with(d) for d in node.decorator_list):  # type: ignore[union-attr]
        return False
    calls = {dotted(n.func) for n in ast.walk(node) if isinstance(n, ast.Call)}
    skips = calls & {"pytest.skip", "skip", "pytest.xfail"}
    checks = any(isinstance(n, ast.Assert) for n in ast.walk(node)) or bool(
        calls & {"pytest.raises", "pytest.warns", "pytest.fail"}
    )
    return checks and not skips


def _mark_name(decorator: ast.expr) -> str | None:
    """Return x for a decorator written exactly as pytest.mark.x or pytest.mark.x(...), else None."""
    target = decorator.func if isinstance(decorator, ast.Call) else decorator
    if (
        isinstance(target, ast.Attribute)
        and isinstance(target.value, ast.Attribute)
        and target.value.attr == "mark"
        and isinstance(target.value.value, ast.Name)
        and target.value.value.id == "pytest"
    ):
        return target.attr
    return None


def _runs_with(decorator: ast.expr) -> bool:
    """Return True if a test with this decorator is still run every time."""
    mark = _mark_name(decorator)
    if mark is None or mark in STOPPING_MARKS:
        return False
    if mark == "parametrize" and isinstance(decorator, ast.Call):
        given = [*decorator.args[1:2], *(k.value for k in decorator.keywords if k.arg == "argvalues")]
        return not any(isinstance(v, (ast.List, ast.Tuple)) and not v.elts for v in given)
    return mark in RUNNING_MARKS


def _switched_off(body: list[ast.stmt]) -> bool:
    """Return True if a file or class body turns its tests off with __test__ or a stopping pytestmark."""
    for node in body:
        targets = node.targets if isinstance(node, ast.Assign) else []
        targets = [node.target] if isinstance(node, ast.AnnAssign) else targets
        names = {t.id for t in targets if isinstance(t, ast.Name)}
        value = getattr(node, "value", None)
        if "__test__" in names and not (isinstance(value, ast.Constant) and value.value is True):
            return True
        if "pytestmark" in names and value is not None:
            marks = value.elts if isinstance(value, (ast.List, ast.Tuple)) else [value]
            if not all(_runs_with(m) for m in marks):
                return True
    return False
