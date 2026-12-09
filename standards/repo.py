"""Shared helpers for the rules: which files exist and what each Python file imports or calls."""

import ast
from pathlib import Path

TOP_LEVEL_FOLDERS = ("core", "modules", "standards", "tools", "tests")
SKIPPED_PARTS = {".git", ".venv", "node_modules", "__pycache__", "data", ".pytest_cache", ".ruff_cache"}
DYNAMIC_ATTRIBUTES = {"import_module", "spec_from_file_location", "module_from_spec"}
DYNAMIC_NAMES = {"__import__", "exec", "eval", "compile", "import_module"}


def python_files(root: Path, folder: str | None = None) -> list[Path]:
    """Return every Python file under the repo, or under one top-level folder, skipping tool caches."""
    base = root / folder if folder else root
    if not base.is_dir():
        return []
    return sorted(p for p in base.rglob("*.py") if not SKIPPED_PARTS & set(p.relative_to(root).parts))


def parse(path: Path) -> ast.Module:
    """Parse a Python file."""
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _package_parts(root: Path, path: Path) -> list[str]:
    """Return the dotted package a file belongs to, as a list of names."""
    return list(path.relative_to(root).parent.parts)


def resolved_imports(root: Path, path: Path) -> set[str]:
    """Return every name a file imports, with relative imports turned into full dotted names."""
    names: set[str] = set()
    for node in ast.walk(parse(path)):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                package = _package_parts(root, path)
                base = package[: len(package) - (node.level - 1)] if node.level > 1 else package
                module = ".".join([*base, node.module] if node.module else base)
            else:
                module = node.module or ""
            names.add(module)
            names.update(f"{module}.{alias.name}" for alias in node.names)
    return names


def dynamic_loading(path: Path) -> list[str]:
    """Return descriptions of runtime imports or code execution found in a file."""
    found = []
    for node in ast.walk(parse(path)):
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id in DYNAMIC_NAMES:
                found.append(f"line {node.lineno}: {func.id}()")
            elif isinstance(func, ast.Attribute) and func.attr in DYNAMIC_ATTRIBUTES:
                found.append(f"line {node.lineno}: {func.attr}()")
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            module = node.names[0].name if isinstance(node, ast.Import) else node.module or ""
            if module.split(".")[0] == "importlib":
                found.append(f"line {node.lineno}: imports importlib")
    return found


def segments_match(name: str, prefix: str) -> bool:
    """Return True if a dotted name is the prefix or sits inside it, compared by whole segments."""
    return name == prefix or name.startswith(prefix + ".")
