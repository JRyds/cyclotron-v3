"""Find modules and read their declaration files (module.py) as data, without running them."""

import ast
from dataclasses import dataclass
from pathlib import Path

REQUIRED_FIELDS = ("NAME", "PURPOSE", "DEPENDS_ON", "OWNS_TABLES")


@dataclass(frozen=True)
class ModuleDeclaration:
    """What a module says about itself: its name, purpose, dependencies and tables."""

    folder: Path
    name: str
    purpose: str
    depends_on: tuple[str, ...]
    owns_tables: tuple[str, ...]


class DeclarationError(ValueError):
    """Raised when a module's declaration file is missing, incomplete or holds anything else."""


def _field_values(folder: Path, tree: ast.Module) -> dict[str, object]:
    """Return the four fields, refusing any other statement, repeated field or non-literal value."""
    body = tree.body
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
        body = body[1:]
    values: dict[str, object] = {}
    for node in body:
        is_field = isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
        if not is_field or node.targets[0].id not in REQUIRED_FIELDS:  # type: ignore[union-attr]
            raise DeclarationError(f"{folder.name}: module.py may hold only {', '.join(REQUIRED_FIELDS)}")
        name = node.targets[0].id  # type: ignore[union-attr]
        if name in values:
            raise DeclarationError(f"{folder.name}: {name} is set more than once")
        try:
            values[name] = ast.literal_eval(node.value)  # type: ignore[union-attr]
        except ValueError as exc:
            raise DeclarationError(f"{folder.name}: {name} must be a plain value") from exc
    return values


def _validate(folder: Path, values: dict[str, object]) -> None:
    """Check every field is present and of the right type."""
    missing = [field for field in REQUIRED_FIELDS if field not in values]
    if missing:
        raise DeclarationError(f"{folder.name}: module.py is missing {', '.join(missing)}")
    for field in ("NAME", "PURPOSE"):
        if not isinstance(values[field], str) or not values[field].strip():  # type: ignore[union-attr]
            raise DeclarationError(f"{folder.name}: {field} must be non-empty text")
    for field in ("DEPENDS_ON", "OWNS_TABLES"):
        value = values[field]
        if not isinstance(value, tuple) or not all(isinstance(v, str) and v for v in value):
            raise DeclarationError(f"{folder.name}: {field} must be a tuple of names")
    if values["NAME"] != folder.name:
        raise DeclarationError(f"{folder.name}: NAME is {values['NAME']!r}, must match its folder")


def read_declaration(folder: Path) -> ModuleDeclaration:
    """Parse modules/<name>/module.py and return its declaration."""
    path = folder / "module.py"
    if not path.is_file():
        raise DeclarationError(f"{folder.name}: missing module.py")
    try:
        tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
    except (SyntaxError, UnicodeDecodeError, ValueError) as exc:
        raise DeclarationError(f"{folder.name}: module.py is not valid Python ({exc})") from exc
    values = _field_values(folder, tree)
    _validate(folder, values)
    return ModuleDeclaration(
        folder=folder,
        name=str(values["NAME"]),
        purpose=str(values["PURPOSE"]),
        depends_on=tuple(values["DEPENDS_ON"]),  # type: ignore[arg-type]
        owns_tables=tuple(t.lower() for t in values["OWNS_TABLES"]),  # type: ignore[union-attr]
    )


def find_modules(modules_dir: Path) -> list[Path]:
    """Return every folder under modules/, sorted by name. Every folder there must be a module."""
    if not modules_dir.is_dir():
        return []
    return sorted(p for p in modules_dir.iterdir() if p.is_dir() and p.name != "__pycache__")
