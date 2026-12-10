"""S3 imports between modules, S4 dependency order, S7 core stays free of feature code."""

import ast
from pathlib import Path

from core.order import OrderError, build_order
from standards.layout_rule import declarations, interface_names
from standards.repo import (
    ROOT_FILES,
    dotted,
    dynamic_loading,
    imported_from,
    parse,
    python_files,
    resolved_imports,
    segments_match,
)
from standards.violation import Violation

FORBIDDEN = {"module": ("standards", "tools", "tests"), "app": ("standards", "tools", "tests"), "tools": ("tests",)}
# A module is handed its database connection; it may name these types but never open or widen a connection.
# Connection and Cursor are left out: in Python they can be called to open a connection.
SQLITE_TYPES = {"Row", "Error", "IntegrityError", "DatabaseError", "OperationalError"}
MODULE_ALLOWED_FROM = {"sqlite3": SQLITE_TYPES, "core.db": {"transaction", "Database"}}
MODULE_FORBIDDEN = ("core.access", "core.registry", "core.order", "tools", "_sqlite3", "gc", "inspect", "ctypes")
ATTRIBUTE_CALLS = {"getattr", "setattr", "delattr", "vars", "hasattr"}
# sqlite3 connection methods that would switch off, get round or copy the database's own limits.
WIDENING_METHODS = {
    "set_authorizer",
    "backup",
    "iterdump",
    "serialize",
    "deserialize",
    "enable_load_extension",
    "load_extension",
    "executescript",
    "setlimit",
}


def _modules_import_problem(name: str, own: str | None, deps: tuple[str, ...], exports: dict) -> str | None:
    """Return why importing a name from modules/ is not allowed here, or None."""
    parts = name.split(".")
    if len(parts) == 1:
        return "imports the modules package itself"
    if parts[1] == own:
        return None
    if parts[1] not in deps:
        return f"imports {name} from {parts[1]}, which it does not declare in DEPENDS_ON"
    if len(parts) < 3 or parts[2] != "interface":
        return f"imports {name}, which is private to {parts[1]} (only {parts[1]}.interface is public)"
    if len(parts) >= 4 and parts[3] not in exports.get(parts[1], []):
        return f"uses {parts[3]} from {parts[1]}.interface, which is not in its __all__"
    return None


def _module_only_problem(name: str) -> str | None:
    """Return why a feature module may not import this, or None."""
    for forbidden in MODULE_FORBIDDEN:
        if segments_match(name, forbidden):
            return f"imports {name}; modules are handed their connection and use only interfaces"
    for package, allowed in MODULE_ALLOWED_FROM.items():
        if segments_match(name, package) and name != package and name.split(".")[-1] not in allowed:
            return f"imports {name}; from {package} a module may use only {', '.join(sorted(allowed))}"
    return None


def _database_reach(root: Path, path: Path) -> list[str]:
    """Return ways a module file could open or widen a database connection itself."""
    tree = parse(path)
    problems = []
    sqlite_names = {
        (a.asname or a.name)
        for n in ast.walk(tree)
        if isinstance(n, ast.Import)
        for a in n.names
        if a.name == "sqlite3"
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.Import) and any(segments_match(a.name, "core") for a in node.names):
            problems.append("imports core as a whole; import only the names it needs, such as transaction")
        elif isinstance(node, ast.Attribute) and node.attr in WIDENING_METHODS:
            problems.append(f"line {node.lineno}: uses {node.attr}, which would widen or copy the database connection")
        elif isinstance(node, ast.Attribute):
            parts = (dotted(node) or "").split(".")
            if parts[0] in sqlite_names and len(parts) == 2 and parts[1] not in SQLITE_TYPES:
                problems.append(f"uses sqlite3.{parts[1]}; a module may name sqlite3 types but never open a database")
    for module, name in imported_from(root, path):
        if module == "core" and name in ("db", "access", "registry", "order"):
            problems.append(f"imports core.{name} as a whole; modules are handed their connection")
    return problems + _private_reach(tree)


def _private_reach(tree: ast.Module) -> list[str]:
    """Return reaches into another object's private parts, which is how a handed connection could be unwrapped."""
    problems = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr.startswith("_") and not node.attr.endswith("__"):
            owner = node.value
            if not (isinstance(owner, ast.Name) and owner.id in ("self", "cls")):
                problems.append(f"line {node.lineno}: reaches into private {node.attr} of another object")
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ATTRIBUTE_CALLS:
            name = node.args[1] if len(node.args) > 1 else None
            plain = isinstance(name, ast.Constant) and isinstance(name.value, str) and not name.value.startswith("_")
            if node.func.id == "vars" or not plain:
                problems.append(f"line {node.lineno}: {node.func.id}() with a name that is not plain text")
    return problems


def _module_values(tree: ast.Module) -> set[str]:
    """Return the names a file binds to whole modules (import x, import x as y, from modules.a import interface)."""
    names = {(a.asname or a.name.split(".")[0]) for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("modules."):
            names |= {a.asname or a.name for a in node.names if a.name == "interface"}
    return names


def _modules_passed_around(tree: ast.Module) -> list[str]:
    """Return places where an imported module is used as a value (x = iface), which would hide what is used."""
    modules = _module_values(tree)
    attribute_bases = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    return [
        f"line {n.lineno}: uses the module {n.id} as a value; use its names directly"
        for n in ast.walk(tree)
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id in modules and id(n) not in attribute_bases
    ]


def _interface_attribute_uses(path: Path) -> list[str]:
    """Return dotted uses like fit.hidden where fit is an imported module interface."""
    tree = parse(path)
    aliases = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name.startswith("modules.") and a.name.endswith(".interface") and a.asname:
                    aliases[a.asname] = a.name
        elif isinstance(node, ast.ImportFrom) and (node.module or "").startswith("modules."):
            aliases |= {a.asname or a.name: f"{node.module}.{a.name}" for a in node.names if a.name == "interface"}
    uses = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            chain = dotted(node)
            head = chain.split(".")[0] if chain else ""
            if head in aliases:
                uses.append(aliases[head] + "." + chain.split(".", 1)[1])
            elif chain and chain.startswith("modules.") and ".interface." in chain:
                uses.append(chain)
    return uses


def _file_problems(root: Path, path: Path, scope: tuple[str, str | None, tuple[str, ...]], exports: dict) -> list[str]:
    """Return every import problem in one file of a module, of app/ or of tools/."""
    kind, own, deps = scope
    problems = [f"{p}: runtime loading is not allowed" for p in dynamic_loading(path)]
    problems += _modules_passed_around(parse(path))
    if own is not None:
        problems += _database_reach(root, path)
    for name in sorted(resolved_imports(root, path) | set(_interface_attribute_uses(path))):
        if name.split(".")[0] in FORBIDDEN[kind]:
            problems.append(f"imports {name}")
        elif name.split(".")[0] == "modules":
            problem = _modules_import_problem(name, own, deps, exports)
            problems += [problem] if problem else []
        elif own is not None:
            problem = _module_only_problem(name)
            problems += [problem] if problem else []
    return problems


def check_imports(root: Path) -> list[Violation]:
    """S3: modules, app/ and tools/ reach other modules only through names listed in their interface."""
    decls = declarations(root)[0]
    exports = {
        d.name: interface_names(d.folder / "interface.py") or [] for d in decls if (d.folder / "interface.py").is_file()
    }
    everyone = tuple(d.name for d in decls)
    scopes = [(f"modules/{d.name}", ("module", d.name, d.depends_on)) for d in decls]
    scopes += [("app", ("app", None, everyone)), ("tools", ("tools", None, everyone))]
    out = []
    for folder, scope in scopes:
        for path in python_files(root, folder):
            rel = path.relative_to(root).as_posix()
            out.extend(Violation("S3 imports", f"{rel} {p}") for p in _file_problems(root, path, scope, exports))
    for path in sorted(p for p in root.glob("*.py") if p.name in ROOT_FILES):
        scope = ("tools", None, everyone)  # root conftest.py: shared test setup, held to the same rules as tools/
        rel = path.relative_to(root).as_posix()
        out.extend(Violation("S3 imports", f"{rel} {p}") for p in _file_problems(root, path, scope, exports))
    return out


def check_order(root: Path) -> list[Violation]:
    """S4: dependencies name real modules and contain no loops."""
    try:
        build_order(declarations(root)[0])
    except OrderError as exc:
        return [Violation("S4 order", str(exc))]
    return []


def check_core(root: Path) -> list[Violation]:
    """S7: core holds no feature code: it imports no module, standards, tools or tests, and loads nothing at runtime."""
    out = []
    for path in python_files(root, "core"):
        rel = path.relative_to(root).as_posix()
        out.extend(Violation("S7 core", f"{rel} {p}") for p in dynamic_loading(path))
        for name in sorted(resolved_imports(root, path)):
            if any(segments_match(name, f) for f in ("modules", "standards", "tools", "tests", "app")):
                out.append(Violation("S7 core", f"{rel} imports {name}"))
    return out
