"""S1 declarations, S2 module layout and interface, S9 repo layout."""

import ast
from pathlib import Path

from standards.declaration import DeclarationError, ModuleDeclaration, find_modules, read_declaration
from standards.repo import SKIPPED_PARTS, TOP_LEVEL_FOLDERS, parse, resolved_imports
from standards.violation import Violation


def declarations(root: Path) -> tuple[list[ModuleDeclaration], list[Violation]]:
    """Read every module declaration, collecting any that are missing, incomplete or hold anything else."""
    found, bad = [], []
    for folder in find_modules(root / "modules"):
        try:
            found.append(read_declaration(folder))
        except DeclarationError as exc:
            bad.append(Violation("S1 declaration", str(exc)))
    return found, bad


def check_declarations(root: Path) -> list[Violation]:
    """S1: every module has a module.py with exactly NAME, PURPOSE, DEPENDS_ON and OWNS_TABLES, correctly typed."""
    return declarations(root)[1]


def interface_names(interface: Path) -> list[str] | None:
    """Return the names listed in an interface's __all__, or None if __all__ is not a plain list of names."""
    for node in parse(interface).body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "__all__" for t in node.targets):
            try:
                value = ast.literal_eval(node.value)
            except ValueError:
                return None
            if isinstance(value, (list, tuple)) and all(isinstance(v, str) for v in value):
                return list(value)
            return None
    return None


def _bound_names(tree: ast.Module) -> set[str]:
    """Return every name defined or imported at the top level of a file."""
    bound: set[str] = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            bound.add(node.name)
        elif isinstance(node, ast.Assign):
            bound.update(t.id for t in node.targets if isinstance(t, ast.Name))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            bound.add(node.target.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            bound.update((a.asname or a.name).split(".")[0] for a in node.names)
    return bound


def _interface_problems(root: Path, d: ModuleDeclaration) -> list[str]:
    """Return what is wrong with a module's interface.py."""
    interface = d.folder / "interface.py"
    if not interface.is_file():
        return ["missing interface.py"]
    names = interface_names(interface)
    if names is None:
        return ["interface.py must set __all__ to a plain list of names"]
    problems = []
    bound = _bound_names(parse(interface))
    for name in names:
        if name.startswith("_") or name not in bound:
            problems.append(f"__all__ lists {name!r}, which is private or not defined in interface.py")
    own_files = {p.stem for p in d.folder.iterdir()}
    for imported in resolved_imports(root, interface):
        parts = imported.split(".")
        if parts[:2] == ["modules", d.name] and len(parts) == 3 and parts[2] in own_files:
            problems.append(f"interface.py exposes the whole file {parts[2]} instead of named functions")
    return problems


def _has_test_function(tests_dir: Path) -> bool:
    """Return True if the module's tests folder holds at least one real test function."""
    for path in sorted(tests_dir.glob("test_*.py")):
        if any(isinstance(n, ast.FunctionDef) and n.name.startswith("test_") for n in parse(path).body):
            return True
    return False


def check_layout(root: Path) -> list[Violation]:
    """S2: every module has a valid interface.py with __all__ and at least one test of its own."""
    out = []
    for d in declarations(root)[0]:
        out.extend(Violation("S2 layout", f"{d.name}: {p}") for p in _interface_problems(root, d))
        if not _has_test_function(d.folder / "tests"):
            out.append(Violation("S2 layout", f"{d.name}: no test functions in {d.name}/tests/"))
    return out


def check_repo_layout(root: Path) -> list[Violation]:
    """S9: Python code lives only in the agreed top-level folders, and modules/ holds only module folders."""
    out = []
    for path in sorted(root.rglob("*.py")):
        parts = path.relative_to(root).parts
        if SKIPPED_PARTS & set(parts):
            continue
        if len(parts) == 1 or parts[0] not in TOP_LEVEL_FOLDERS:
            out.append(Violation("S9 repo layout", f"{path.relative_to(root)} is outside the agreed folders"))
        elif parts[0] == "modules" and len(parts) == 2 and parts[1] != "__init__.py":
            out.append(Violation("S9 repo layout", f"{path.relative_to(root)} is loose in modules/"))
    return out
