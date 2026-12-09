"""Read each module's declaration file (module.py) without running it."""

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
    """Raised when a module's declaration file is missing or incomplete."""


def read_declaration(folder: Path) -> ModuleDeclaration:
    """Parse modules/<name>/module.py and return its declaration."""
    path = folder / "module.py"
    if not path.is_file():
        raise DeclarationError(f"{folder.name}: missing module.py")
    values: dict[str, object] = {}
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            try:
                values[node.targets[0].id] = ast.literal_eval(node.value)
            except ValueError as exc:
                raise DeclarationError(f"{folder.name}: {node.targets[0].id} must be a plain value") from exc
    missing = [field for field in REQUIRED_FIELDS if field not in values]
    if missing:
        raise DeclarationError(f"{folder.name}: module.py is missing {', '.join(missing)}")
    if values["NAME"] != folder.name:
        raise DeclarationError(f"{folder.name}: NAME is {values['NAME']!r}, must match its folder")
    return ModuleDeclaration(
        folder=folder,
        name=str(values["NAME"]),
        purpose=str(values["PURPOSE"]),
        depends_on=tuple(values["DEPENDS_ON"]),  # type: ignore[arg-type]
        owns_tables=tuple(values["OWNS_TABLES"]),  # type: ignore[arg-type]
    )


def find_modules(modules_dir: Path) -> list[Path]:
    """Return every module folder under modules/, sorted by name."""
    if not modules_dir.is_dir():
        return []
    return sorted(p for p in modules_dir.iterdir() if p.is_dir() and not p.name.startswith(("_", ".")))
