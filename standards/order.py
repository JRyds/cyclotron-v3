"""Work out the build order from what each module declares it depends on."""

from standards.declaration import ModuleDeclaration


class OrderError(ValueError):
    """Raised when dependencies name unknown modules or form a loop."""


def build_order(declarations: list[ModuleDeclaration]) -> list[str]:
    """Return module names so that every module comes after everything it depends on."""
    by_name = {d.name: d for d in declarations}
    for d in declarations:
        unknown = [dep for dep in d.depends_on if dep not in by_name]
        if unknown:
            raise OrderError(f"{d.name} depends on unknown module(s): {', '.join(unknown)}")
    order: list[str] = []
    state: dict[str, str] = {}

    def visit(name: str, path: list[str]) -> None:
        if state.get(name) == "done":
            return
        if state.get(name) == "visiting":
            raise OrderError("Dependency loop: " + " -> ".join([*path, name]))
        state[name] = "visiting"
        for dep in sorted(by_name[name].depends_on):
            visit(dep, [*path, name])
        state[name] = "done"
        order.append(name)

    for name in sorted(by_name):
        visit(name, [])
    return order
