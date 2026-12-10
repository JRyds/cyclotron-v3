"""Build small example repos so each standard can be shown passing and failing."""

from pathlib import Path

from standards.rules import run_all

ROOT = Path(__file__).resolve().parents[1]


def make_module(root: Path, name: str, depends_on=(), tables=(), files=None, exports=("ping",)) -> Path:
    """Write a valid example module; a test then breaks one thing about it."""
    folder = root / "modules" / name
    (folder / "migrations").mkdir(parents=True)
    (folder / "tests").mkdir()
    (folder / "module.py").write_text(
        f'"""Example."""\n\nNAME = "{name}"\nPURPOSE = "example"\n'
        f"DEPENDS_ON = {tuple(depends_on)!r}\nOWNS_TABLES = {tuple(tables)!r}\n",
        encoding="utf-8",
    )
    defs = "".join(f"\n\ndef {e}():\n    return 1\n" for e in exports)
    (folder / "interface.py").write_text(f"__all__ = {list(exports)!r}\n{defs}", encoding="utf-8")
    (folder / "tests" / f"test_{name}_example.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    if tables:
        sql = "\n".join(f"CREATE TABLE {t} (id INTEGER PRIMARY KEY) STRICT;" for t in tables)
        (folder / "migrations" / "0001_initial.sql").write_text(sql, encoding="utf-8")
    for rel, text in (files or {}).items():
        (folder / rel).parent.mkdir(parents=True, exist_ok=True)
        (folder / rel).write_text(text, encoding="utf-8")
    return folder


def write(root: Path, rel: str, text: str) -> None:
    """Write a file into an example repo."""
    (root / rel).parent.mkdir(parents=True, exist_ok=True)
    (root / rel).write_text(text, encoding="utf-8")


def rules_broken(root: Path) -> set[str]:
    """Return the names of the rules that fail for an example repo."""
    return {v.rule for v in run_all(root)}
