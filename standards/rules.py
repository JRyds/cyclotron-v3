"""Every modular standard as a check that returns its violations. An empty list means the rule holds."""

import ast
import re
from pathlib import Path

from standards.declaration import DeclarationError, ModuleDeclaration, find_modules, read_declaration
from standards.order import OrderError, build_order
from standards.reuse_rule import check_reuse
from standards.violation import Violation

MAX_FILE_LINES = 400
MAX_FUNCTION_LINES = 50
CHECKED_FOLDERS = ("core", "modules", "standards", "tools")
CREATE_TABLE = re.compile(r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(\w+)", re.IGNORECASE)
TABLE_USE = re.compile(r"\b(?:FROM|JOIN|INTO|UPDATE|REFERENCES|TABLE)\s+(\w+)", re.IGNORECASE)


def _declarations(root: Path) -> tuple[list[ModuleDeclaration], list[Violation]]:
    """Read every module declaration, collecting any that are missing or incomplete."""
    found, bad = [], []
    for folder in find_modules(root / "modules"):
        try:
            found.append(read_declaration(folder))
        except DeclarationError as exc:
            bad.append(Violation("S1 declaration", str(exc)))
    return found, bad


def _imports(path: Path) -> set[str]:
    """Return every module name imported by a Python file."""
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.add(node.module)
            names.update(f"{node.module}.{alias.name}" for alias in node.names)
    return names


def check_declarations(root: Path) -> list[Violation]:
    """S1: every module has a complete module.py whose NAME matches its folder."""
    return _declarations(root)[1]


def check_layout(root: Path) -> list[Violation]:
    """S2: every module has an interface.py with __all__, and its own tests."""
    out = []
    for d in _declarations(root)[0]:
        interface = d.folder / "interface.py"
        if not interface.is_file():
            out.append(Violation("S2 layout", f"{d.name}: missing interface.py"))
        elif "__all__" not in interface.read_text(encoding="utf-8"):
            out.append(Violation("S2 layout", f"{d.name}: interface.py must list its public names in __all__"))
        if not list((d.folder / "tests").glob("test_*.py")):
            out.append(Violation("S2 layout", f"{d.name}: no tests in {d.name}/tests/"))
    return out


def check_imports(root: Path) -> list[Violation]:
    """S3: a module imports only core, itself, and the interface of modules it declares."""
    out = []
    for d in _declarations(root)[0]:
        allowed = {f"modules.{dep}.interface" for dep in d.depends_on}
        for path in sorted(d.folder.rglob("*.py")):
            for name in sorted(_imports(path)):
                if name.split(".")[0] in ("standards", "tools"):
                    out.append(Violation("S3 imports", f"{path.relative_to(root)} imports {name}"))
                if not name.startswith("modules.") or name.startswith(f"modules.{d.name}"):
                    continue
                if not any(name == a or name.startswith(a + ".") for a in allowed):
                    out.append(Violation("S3 imports", f"{path.relative_to(root)} imports {name}"))
    return out


def check_order(root: Path) -> list[Violation]:
    """S4: dependencies name real modules and contain no loops."""
    try:
        build_order(_declarations(root)[0])
    except OrderError as exc:
        return [Violation("S4 order", str(exc))]
    return []


def check_tables(root: Path) -> list[Violation]:
    """S5: a module creates exactly the tables it declares and touches no other module's tables."""
    decls = _declarations(root)[0]
    owner: dict[str, str] = {}
    out = []
    for d in decls:
        for table in d.owns_tables:
            if table in owner:
                out.append(Violation("S5 tables", f"{table} claimed by {owner[table]} and {d.name}"))
            owner[table] = d.name
    for d in decls:
        created = {m.lower() for f in d.folder.rglob("*.sql") for m in CREATE_TABLE.findall(f.read_text("utf-8"))}
        for table in sorted(created - {t.lower() for t in d.owns_tables}):
            out.append(Violation("S5 tables", f"{d.name} creates undeclared table {table}"))
        for table in sorted({t.lower() for t in d.owns_tables} - created):
            out.append(Violation("S5 tables", f"{d.name} declares {table} but never creates it"))
        for path in sorted([*d.folder.rglob("*.py"), *d.folder.rglob("*.sql")]):
            for table in TABLE_USE.findall(path.read_text(encoding="utf-8")):
                other = owner.get(table)
                if other and other != d.name:
                    out.append(Violation("S5 tables", f"{path.relative_to(root)} uses {other}'s table {table}"))
    return out


def check_sizes(root: Path) -> list[Violation]:
    """S6: no file over 400 lines and no function over 50 lines."""
    out = []
    for folder in CHECKED_FOLDERS:
        for path in sorted((root / folder).rglob("*.py")) if (root / folder).is_dir() else []:
            text = path.read_text(encoding="utf-8")
            if len(text.splitlines()) > MAX_FILE_LINES:
                out.append(Violation("S6 size", f"{path.relative_to(root)} is over {MAX_FILE_LINES} lines"))
            for node in ast.walk(ast.parse(text)):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    length = (node.end_lineno or node.lineno) - node.lineno + 1
                    if length > MAX_FUNCTION_LINES:
                        rel = path.relative_to(root)
                        out.append(Violation("S6 size", f"{rel}: {node.name} is {length} lines"))
    return out


def check_core(root: Path) -> list[Violation]:
    """S7: core holds no feature code, so it imports no module."""
    out = []
    for path in sorted((root / "core").rglob("*.py")) if (root / "core").is_dir() else []:
        for name in sorted(_imports(path)):
            if name.split(".")[0] in ("modules", "standards", "tools"):
                out.append(Violation("S7 core", f"{path.relative_to(root)} imports {name}"))
    return out


ALL_RULES = (
    check_declarations,
    check_layout,
    check_imports,
    check_order,
    check_tables,
    check_sizes,
    check_core,
    check_reuse,
)


def run_all(root: Path) -> list[Violation]:
    """Run every rule against a repository root and return all violations."""
    return [v for rule in ALL_RULES for v in rule(root)]
