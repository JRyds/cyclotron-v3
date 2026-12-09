"""Shared helpers for the rules: which files exist and what each Python file imports or loads at runtime."""

import ast
from pathlib import Path

TOP_LEVEL_FOLDERS = ("app", "core", "modules", "standards", "tools", "tests")
ROOT_FILES = ("conftest.py",)
SKIPPED_PARTS = {".git", ".venv", "node_modules", "__pycache__", ".pytest_cache", ".ruff_cache"}
SKIPPED_TOP = {"data"}  # the app's own data folder at the repo root, never code
DYNAMIC_NAMES = {"__import__", "exec", "eval", "compile", "import_module", "resolve_name", "locate"}
DYNAMIC_ATTRIBUTES = {"import_module", "spec_from_file_location", "module_from_spec", "run_module", "run_path"}
DYNAMIC_MODULES = {"importlib", "pkgutil", "runpy", "pydoc", "builtins"}
HIDDEN_ATTRIBUTES = {"__globals__", "__builtins__", "__code__"}


def skipped(root: Path, path: Path) -> bool:
    """Return True for tool caches and the root data folder, which hold no code to check."""
    parts = path.relative_to(root).parts
    return bool(SKIPPED_PARTS & set(parts)) or (len(parts) > 1 and parts[0] in SKIPPED_TOP)


def python_files(root: Path, folder: str | None = None) -> list[Path]:
    """Return every Python file under the repo, or under one folder, skipping only tool caches and data/."""
    base = root / folder if folder else root
    if not base.is_dir():
        return []
    return sorted(p for p in base.rglob("*.py") if not skipped(root, p))


def parse(path: Path) -> ast.Module:
    """Parse a Python file, accepting a byte-order mark as Python itself does."""
    return ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))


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


def dynamic_loading(path: Path) -> list[str]:
    """Return descriptions of runtime imports, code execution or reaching into loaded modules."""
    found = []
    for node in ast.walk(parse(path)):
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id in DYNAMIC_NAMES:
                found.append(f"line {node.lineno}: {func.id}()")
            elif isinstance(func, ast.Attribute) and func.attr in DYNAMIC_ATTRIBUTES:
                found.append(f"line {node.lineno}: {func.attr}()")
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            module = node.names[0].name if isinstance(node, ast.Import) else node.module or ""
            if module.split(".")[0] in DYNAMIC_MODULES:
                found.append(f"line {node.lineno}: imports {module}")
        elif isinstance(node, ast.Attribute):
            if node.attr in HIDDEN_ATTRIBUTES:
                found.append(f"line {node.lineno}: uses {node.attr}")
            elif node.attr == "modules" and isinstance(node.value, ast.Name) and node.value.id == "sys":
                found.append(f"line {node.lineno}: uses sys.modules")
    return found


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
