"""S1 declarations, S2 module layout and interface, S9 repo layout."""

import ast
from pathlib import Path

from core.registry import DeclarationError, ModuleDeclaration, find_modules, read_declaration
from standards.repo import ROOT_FILES, TOP_LEVEL_FOLDERS, imported_from, parse, skipped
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
    """Return the names listed in an interface's __all__, or None if __all__ is not one plain list of names."""
    found = []
    for node in parse(interface).body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "__all__" for t in node.targets):
            try:
                found.append(ast.literal_eval(node.value))
            except ValueError:
                return None
    if len(found) != 1 or not isinstance(found[0], (list, tuple)) or not all(isinstance(v, str) for v in found[0]):
        return None
    return list(found[0])


def _targets(target: ast.expr) -> set[str]:
    """Return the names an assignment target binds, including tuple unpacking."""
    if isinstance(target, ast.Name):
        return {target.id}
    if isinstance(target, (ast.Tuple, ast.List)):
        return set().union(*(_targets(e) for e in target.elts))
    return set()


def _bound_names(tree: ast.Module) -> set[str]:
    """Return every name defined or imported at the top level of a file."""
    bound: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.TypeAlias):
            bound |= _targets(node.name)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            bound.add(node.name)
        elif isinstance(node, ast.Assign):
            bound |= set().union(*(_targets(t) for t in node.targets))
        elif isinstance(node, ast.AnnAssign):
            bound |= _targets(node.target)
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
        return ["interface.py must set __all__ once, to a plain list of names"]
    bound = _bound_names(parse(interface))
    problems = [f"__all__ lists {n!r}, which is private or undefined" for n in names if n[0] == "_" or n not in bound]
    own_files = {p.stem for p in d.folder.iterdir()}
    for module, name in imported_from(root, interface):
        if module == f"modules.{d.name}" and name in own_files:
            problems.append(f"interface.py exposes the whole file {name} instead of named functions")
    return problems


def _is_skipped(func: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """Return True if a test is marked to be skipped."""
    return any(ast.unparse(d).split("(")[0].endswith("mark.skip") for d in func.decorator_list)


def _has_test_function(tests_dir: Path) -> bool:
    """Return True if the module's tests hold at least one test that actually runs."""
    for path in sorted(tests_dir.rglob("test_*.py")) if tests_dir.is_dir() else []:
        tree = parse(path)
        if any(isinstance(n, ast.Assign) and "__test__" in ast.unparse(n) for n in tree.body):
            continue
        for node in ast.walk(tree):
            is_test = isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_")
            if is_test and not _is_skipped(node):
                return True
    return False


def check_layout(root: Path) -> list[Violation]:
    """S2: every module has a valid interface.py with __all__ and at least one running test of its own."""
    out = []
    for d in declarations(root)[0]:
        out.extend(Violation("S2 layout", f"{d.name}: {p}") for p in _interface_problems(root, d))
        if not _has_test_function(d.folder / "tests"):
            out.append(Violation("S2 layout", f"{d.name}: no running test functions in {d.name}/tests/"))
    return out


def _misplaced(root: Path, path: Path) -> str | None:
    """Return why a Python file is in the wrong place, or None."""
    parts = path.relative_to(root).parts
    if len(parts) == 1:
        return None if parts[0] in ROOT_FILES else "is outside the agreed folders"
    if parts[0] not in TOP_LEVEL_FOLDERS:
        return "is outside the agreed folders"
    if parts[0] == "modules" and len(parts) == 2:
        bare_init = parts[1] == "__init__.py" and len(parse(path).body) <= 1
        return None if bare_init else "sits loose in modules/, which may hold only module folders"
    return None


def check_repo_layout(root: Path) -> list[Violation]:
    """S9: code lives only in the agreed folders, modules/ holds only modules, and nothing is a symlink."""
    out = []
    for path in sorted(root.rglob("*")):
        if skipped(root, path):
            continue
        rel = path.relative_to(root)
        if path.is_symlink():
            out.append(Violation("S9 repo layout", f"{rel} is a symlink"))
        elif path.suffix == ".py" and path.is_file():
            problem = _misplaced(root, path)
            if problem:
                out.append(Violation("S9 repo layout", f"{rel} {problem}"))
    return out
