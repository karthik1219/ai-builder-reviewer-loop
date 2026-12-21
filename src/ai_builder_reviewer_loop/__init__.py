"""ai-builder-reviewer-loop: builder-reviewer loop with evidence-based gates.

Public names are loaded lazily (PEP 562) so importing this package has no
side effects and cannot create circular imports with the submodules that
implement the frozen contracts in ``BUILD_PLAN.md``.
"""

from importlib import import_module
from typing import Any

__version__ = "0.1.0"

# Public export name -> submodule that defines it. Keep this limited to the
# frozen contracts; submodule-internal helpers are not re-exported here.
_LAZY_EXPORTS: dict[str, str] = {
    # experts.py
    "Expert": "experts",
    "EXPERTS": "experts",
    "list_experts": "experts",
    "get_expert": "experts",
    "select_experts": "experts",
    # models.py
    "Finding": "models",
    "Evaluation": "models",
    "TaskPacket": "models",
    # prompts.py
    "builder_prompt": "prompts",
    "reviewer_prompt": "prompts",
    # integrity.py
    "detect_test_integrity_issues": "integrity",
    "detect_test_output_issues": "integrity",
    # rubric.py
    "evaluate": "rubric",
}

__all__ = ["__version__", *sorted(_LAZY_EXPORTS)]


def __getattr__(name: str) -> Any:
    """Resolve a public export from its submodule on first access."""
    module_name = _LAZY_EXPORTS.get(name)
    if module_name is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module = import_module(f".{module_name}", __name__)
    value = getattr(module, name)
    # Cache on the package so later lookups skip __getattr__.
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted({*globals(), *__all__})
