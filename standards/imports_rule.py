"""S3 module imports, S4 dependency order, S7 core stays free of feature code."""

from pathlib import Path

from standards.layout_rule import declarations, interface_names
from standards.order import OrderError, build_order
from standards.repo import dynamic_loading, python_files, resolved_imports, segments_match
from standards.violation import Violation

FORBIDDEN_FOR_APP = ("standards", "tools", "tests")


def _check_module_import(name: str, own: str, deps: tuple[str, ...], exports: dict[str, list[str]]) -> str | None:
    """Return why one import inside a module is not allowed, or None if it is fine."""
    first = name.split(".")[0]
    if first in FORBIDDEN_FOR_APP:
        return f"imports {name}"
    if first != "modules":
        return None
    parts = name.split(".")
    if len(parts) == 1 or parts[1] == own:
        return None if len(parts) > 1 else "imports the modules package itself"
    other = parts[1]
    if other not in deps:
        return f"imports {name} from {other}, which it does not declare in DEPENDS_ON"
    if len(parts) < 3 or parts[2] != "interface":
        return f"imports {name}, which is private to {other} (only {other}.interface is public)"
    if len(parts) == 4 and parts[3] not in exports.get(other, []):
        return f"imports {parts[3]} from {other}.interface, which is not in its __all__"
    return None


def check_imports(root: Path) -> list[Violation]:
    """S3: a module imports only core, itself, and listed names from the interface of modules it declares."""
    decls = declarations(root)[0]
    exports = {}
    for d in decls:
        names = interface_names(d.folder / "interface.py") if (d.folder / "interface.py").is_file() else None
        exports[d.name] = names or []
    out = []
    for d in decls:
        for path in python_files(root, f"modules/{d.name}"):
            rel = path.relative_to(root)
            for problem in dynamic_loading(path):
                out.append(Violation("S3 imports", f"{rel} {problem}: runtime loading is not allowed"))
            for name in sorted(resolved_imports(root, path)):
                problem = _check_module_import(name, d.name, d.depends_on, exports)
                if problem:
                    out.append(Violation("S3 imports", f"{rel} {problem}"))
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
        rel = path.relative_to(root)
        for problem in dynamic_loading(path):
            out.append(Violation("S7 core", f"{rel} {problem}"))
        for name in sorted(resolved_imports(root, path)):
            if any(segments_match(name, f) for f in ("modules", *FORBIDDEN_FOR_APP)):
                out.append(Violation("S7 core", f"{rel} imports {name}"))
    return out
