from __future__ import annotations

import ast
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2] / "agentaegis"

FORBIDDEN_LAYER_IMPORTS: dict[str, tuple[str, ...]] = {
    "domain": (
        "application",
        "ports",
        "adapters",
        "plugins",
        "interfaces",
        "bootstrap",
    ),
    "ports": ("application", "adapters", "plugins", "interfaces", "bootstrap"),
    "application": ("adapters", "plugins", "interfaces", "bootstrap"),
    "adapters": ("application", "interfaces", "bootstrap"),
    "plugins": ("application", "adapters", "interfaces", "bootstrap"),
}


def _imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module)
        elif isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
    return modules


def test_layers_only_depend_inward() -> None:
    violations: list[str] = []
    for layer, forbidden_layers in FORBIDDEN_LAYER_IMPORTS.items():
        for path in (PACKAGE_ROOT / layer).rglob("*.py"):
            for module in _imported_modules(path):
                if any(
                    module == f"agentaegis.{forbidden}"
                    or module.startswith(f"agentaegis.{forbidden}.")
                    for forbidden in forbidden_layers
                ):
                    violations.append(
                        f"{path.relative_to(PACKAGE_ROOT)} imports {module}"
                    )
    assert violations == []
