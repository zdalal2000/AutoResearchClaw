"""Refuse to run experiment code that generates its own data.

Active only when ``experiment.forbid_synthetic_data`` is true. Every
execution path (validation, run, refinement, repair) obtains its sandbox from
``create_sandbox()``, so wrapping there covers code rewritten after Stage 10.

This is a static check. It catches calls to random *samplers* and synthetic
dataset builders; it cannot catch numbers typed in as literals. That is what
the human approval gates are for. Resampling of existing data (``choice``,
``permutation``, ``shuffle``, ``integers``) stays allowed so that bootstrap and
permutation tests work.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

from researchclaw.experiment.sandbox import SandboxProtocol, SandboxResult

# Unambiguous wherever they appear.
_ALWAYS = frozenset({
    "randn", "standard_normal", "standard_t", "multivariate_normal",
    "normalvariate", "lognormvariate", "expovariate", "gammavariate",
    "betavariate", "weibullvariate", "paretovariate", "vonmisesvariate",
    "make_classification", "make_regression", "make_blobs", "make_moons",
    "make_circles", "make_survival_data", "random_sample",
    "rvs",
})
# Only a sampler when called on a random module or generator.
_ON_RNG = frozenset({
    "normal", "uniform", "random", "rand", "binomial", "poisson", "gauss",
    "lognormal", "exponential", "gamma", "beta", "weibull", "multinomial",
    "negative_binomial", "geometric", "triangular", "chisquare", "dirichlet",
    "laplace", "logistic", "pareto", "hypergeometric", "randint",
})
_RNG_FACTORIES = frozenset({"default_rng", "RandomState", "Random", "Generator"})
_RNG_MODULES = frozenset({"random", "numpy.random"})


def _dotted(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _dotted(node.value)
        return f"{base}.{node.attr}" if base else node.attr
    return ""


def _is_rng_factory(node: ast.AST | None) -> bool:
    return (
        isinstance(node, ast.Call)
        and _dotted(node.func).rsplit(".", 1)[-1] in _RNG_FACTORIES
    )


def find_synthetic_data_calls(code: str, filename: str = "<code>") -> list[str]:
    """Return ``file:line: call`` for each data-generating call in *code*."""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return []  # The sandbox reports syntax errors itself.

    rng_names = {"random", "rng"}
    imported: dict[str, str] = {}  # local name -> sampler imported from an RNG module
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in _RNG_MODULES and alias.asname:
                    rng_names.add(alias.asname)
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if node.module in _RNG_MODULES:
                    imported[alias.asname or alias.name] = alias.name
                elif alias.name == "random":  # from numpy import random as r
                    rng_names.add(alias.asname or alias.name)
                elif alias.name in _ALWAYS:
                    imported[alias.asname or alias.name] = alias.name
        elif isinstance(node, (ast.Assign, ast.AnnAssign)) and _is_rng_factory(node.value):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                name = _dotted(target).rsplit(".", 1)[-1]
                if name:
                    rng_names.add(name)

    hits: set[tuple[int, str]] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Name):
            original = imported.get(func.id, "")
            if original in _ALWAYS or original in _ON_RNG:
                hits.add((node.lineno, func.id))
        elif isinstance(func, ast.Attribute):
            owner = _dotted(func.value).rsplit(".", 1)[-1]
            on_rng = owner in rng_names or _is_rng_factory(func.value)
            if func.attr in _ALWAYS or (func.attr in _ON_RNG and on_rng):
                hits.add((node.lineno, _dotted(func)))
    return [f"{filename}:{line}: {call}()" for line, call in sorted(hits)]


def scan_project(project_dir: Path) -> list[str]:
    hits: list[str] = []
    for path in sorted(project_dir.rglob("*.py")):
        hits += find_synthetic_data_calls(
            path.read_text(encoding="utf-8", errors="replace"),
            str(path.relative_to(project_dir)),
        )
    return hits


class SyntheticDataGuardSandbox:
    """Delegates to a real sandbox after checking the code."""

    def __init__(self, inner: SandboxProtocol) -> None:
        self._inner = inner

    def __getattr__(self, name: str) -> Any:
        if name == "_inner":  # not yet set, e.g. while unpickling
            raise AttributeError(name)
        return getattr(self._inner, name)

    @staticmethod
    def _refuse(hits: list[str]) -> SandboxResult:
        return SandboxResult(
            returncode=1,
            stdout="",
            stderr=(
                "BLOCKED: experiment.forbid_synthetic_data is on and this code "
                "generates its own data:\n  " + "\n  ".join(hits) + "\n"
                "Load real, human-supplied data from a file instead. If none is "
                "available, exit with an error; do not hard-code invented values."
            ),
            elapsed_sec=0.0,
            metrics={},
        )

    def run(self, code: str, *, timeout_sec: int = 300) -> SandboxResult:
        hits = find_synthetic_data_calls(code)
        return self._refuse(hits) if hits else self._inner.run(code, timeout_sec=timeout_sec)

    def run_project(self, project_dir: Path, **kwargs: Any) -> SandboxResult:
        hits = scan_project(Path(project_dir))
        return self._refuse(hits) if hits else self._inner.run_project(project_dir, **kwargs)
