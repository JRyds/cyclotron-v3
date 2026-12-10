"""Shared helpers for the rules: which files exist and what each Python file imports or loads at runtime."""

import ast
import re
from pathlib import Path

TOP_LEVEL_FOLDERS = ("app", "core", "modules", "standards", "tools", "tests")
ROOT_FILES = ("conftest.py",)
SKIPPED_TOP = {".git", ".venv", "node_modules", ".pytest_cache", ".ruff_cache"}  # tool folders at the repo root only
DYNAMIC_NAMES = {"__import__", "exec", "eval", "compile", "import_module", "resolve_name", "locate"}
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
            if isinstance(func, ast.Name) and func.id in DYNAMIC_NAMES:
                found.append(f"line {node.lineno}: {func.id}()")
            elif isinstance(func, ast.Attribute) and func.attr in DYNAMIC_ATTRIBUTES:
                found.append(f"line {node.lineno}: {func.attr}()")
        elif isinstance(node, ast.Import):
            found += [f"line {node.lineno}: imports {a.name}" for a in node.names if _dynamic_module(a.name)]
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if _dynamic_module(module):
                found.append(f"line {node.lineno}: imports {module}")
            elif module == "sys" and any(a.name == "modules" for a in node.names):
                found.append(f"line {node.lineno}: imports sys.modules")
        elif isinstance(node, ast.Attribute):
            if node.attr in HIDDEN_ATTRIBUTES:
                found.append(f"line {node.lineno}: uses {node.attr}")
            elif node.attr == "modules" and isinstance(node.value, ast.Name) and node.value.id in sys_names:
                found.append(f"line {node.lineno}: uses sys.modules")
    return found


def _dynamic_module(name: str) -> bool:
    """Return True for standard modules whose job is loading or running code."""
    return name.split(".")[0] in DYNAMIC_MODULES


def collected_tests(path: Path) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
    """Return the test functions pytest would collect and run in a test file, leaving out skipped ones.

    Only top-level test_ functions and test_ methods of top-level Test classes without __init__ are collected.
    A file or class marked __test__ = False or carrying a skip mark runs nothing.
    """
    tree = parse(path)
    if _switched_off(tree.body):
        return []
    found = [n for n in tree.body if _is_test_function(n)]
    for cls in (n for n in tree.body if isinstance(n, ast.ClassDef) and n.name.startswith("Test")):
        has_init = any(isinstance(n, ast.FunctionDef) and n.name == "__init__" for n in cls.body)
        if not has_init and not _switched_off(cls.body) and not _skip_marked(cls.decorator_list):
            found += [n for n in cls.body if _is_test_function(n)]
    return found


def _is_test_function(node: ast.stmt) -> bool:
    """Return True for a test_ function that is not marked to be skipped."""
    is_function = isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test")
    return is_function and not _skip_marked(node.decorator_list)  # type: ignore[union-attr]


def _skip_marked(decorators: list[ast.expr]) -> bool:
    """Return True if any decorator is a skip mark, or a skipif mark whose condition is always true."""
    for d in decorators:
        text = ast.unparse(d)
        if re.search(r"\bmark\.skip\b", text):
            return True
        if re.search(r"\bmark\.skipif\b", text):
            condition = d.args[0] if isinstance(d, ast.Call) and d.args else None
            if condition is None or _always_true(condition):
                return True
    return False


def _always_true(condition: ast.expr) -> bool:
    """Return True if a skipif condition is fixed and true; one that depends on the machine can run somewhere."""
    if any(isinstance(n, (ast.Name, ast.Attribute, ast.Call)) for n in ast.walk(condition)):
        return False
    try:
        return bool(eval(compile(ast.Expression(condition), "<skipif>", "eval"), {"__builtins__": {}}))  # noqa: S307
    except Exception:  # noqa: BLE001
        return True


def _switched_off(body: list[ast.stmt]) -> bool:
    """Return True if a file or class body sets __test__ or a pytestmark holding a skip."""
    for node in body:
        targets = (
            node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
        )
        names = {t.id for t in targets if isinstance(t, ast.Name)}
        if "__test__" in names or ("pytestmark" in names and re.search(r"\bskip(if)?\b", ast.unparse(node))):
            return True
    return False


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
