#!/usr/bin/env python3
"""Preflight for the medical research setup. Starts no research run.

    .venv/bin/python scripts/validate_install.py [--config config.arc.yaml]

Exits 0 only if everything needed for a real run works.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from researchclaw.config import RCConfig
from researchclaw.experiment.factory import create_sandbox
from researchclaw.health import print_doctor_report, run_doctor
from researchclaw.hitl.session import HITLSession
from researchclaw.llm import create_llm_client
from researchclaw.prompts import PromptManager

APPROVAL_STAGES = (4, 5, 6, 8, 9, 10, 12, 14, 15, 17, 20, 22)

# Each source must answer; the other hosts are needed for citation checks (Stage 23).
HOSTS = {
    "OpenAlex": "https://api.openalex.org/works?per-page=1",
    "Semantic Scholar": "https://api.semanticscholar.org/graph/v1/paper/search?query=surgery&limit=1",
    "arXiv": "https://export.arxiv.org/api/query?search_query=all:surgery&max_results=1",
    "Crossref": "https://api.crossref.org/works?rows=1",
    "DataCite": "https://api.datacite.org/heartbeat",
}

REAL_ANALYSIS = """
import numpy as np
from statsmodels.stats.meta_analysis import combine_effects
r = combine_effects(np.array([0.1, 0.3, 0.2]), np.array([0.01, 0.02, 0.015]), method_re="dl")
print(f"primary_effect_estimate: {r.summary_frame().loc['random effect', 'eff']:.6f}")
"""
FAKE_PATIENTS = """
import numpy as np
rng = np.random.default_rng(0)
print(f"primary_effect_estimate: {rng.normal(0.5, 0.1, 200).mean():.6f}")
"""


def check_doctor(config_path: Path, config: RCConfig) -> str:
    report = run_doctor(config_path)
    print_doctor_report(report)
    bad = [c.name for c in report.checks if c.status != "pass"]
    assert not bad, f"doctor: {', '.join(bad)}"
    return f"{len(report.checks)} checks passed"


def check_gates(config_path: Path, config: RCConfig) -> str:
    hitl = config.hitl
    assert hitl and hitl.enabled, "hitl.enabled is not true"
    assert not hitl.timeouts.auto_proceed_on_timeout, "gates auto-approve on timeout"
    assert config.project.mode != "full-auto", "project.mode is full-auto"
    session = HITLSession(config=hitl)
    missing = [
        s for s in APPROVAL_STAGES
        if not (session.should_pause_after(s) and session.get_policy(s).require_approval)
        or session.get_policy(s).auto_proceed_on_timeout
    ]
    assert not missing, f"stages without an approval gate: {missing}"
    return f"approval required after stages {', '.join(map(str, APPROVAL_STAGES))}"


def check_synthetic_data_blocked(config_path: Path, config: RCConfig) -> str:
    assert config.experiment.forbid_synthetic_data is True, "forbid_synthetic_data is off"
    with tempfile.TemporaryDirectory() as tmp:
        sandbox = create_sandbox(config.experiment, Path(tmp))
        real = sandbox.run(REAL_ANALYSIS, timeout_sec=60)
        fake = sandbox.run(FAKE_PATIENTS, timeout_sec=60)
    assert "primary_effect_estimate" in real.metrics, f"real analysis failed: {real.stderr[-300:]}"
    assert fake.returncode != 0 and not fake.metrics, "synthetic data code was allowed to run"
    return f"pooled a real meta-analysis ({real.metrics}); refused generated patients"


def check_prompts(config_path: Path, config: RCConfig) -> str:
    wanted = dict(config.prompts.extra_prompts)
    assert wanted, "no evidence policy configured"
    loaded = PromptManager(extra_prompts=wanted).extra_prompts()
    # A missing policy file would be used as literal text, so check the content.
    bad = [s for s in wanted if "Never create, simulate" not in loaded.get(s, "")]
    assert not bad, f"evidence policy not loaded for: {bad}"
    return f"evidence policy loaded for {len(wanted)} stages"


def check_auth(config_path: Path, config: RCConfig) -> str:
    assert config.llm.provider == "acp", f"llm.provider is {config.llm.provider}"
    assert not os.environ.get("ANTHROPIC_API_KEY"), (
        "ANTHROPIC_API_KEY is set: Claude Code may bill it instead of your plan"
    )
    out = subprocess.run(
        ["claude", "auth", "status"], capture_output=True, text=True, timeout=30
    ).stdout
    status = json.loads(out)
    method = str(status.get("authMethod", ""))
    assert status.get("loggedIn"), "Claude Code is not logged in"
    assert "api_key" not in method.lower().replace(" ", "_"), f"using an API key ({method})"
    return f"Claude Code logged in via {method}, no API key"


def check_acp(config_path: Path, config: RCConfig) -> str:
    Path(config.llm.acp.cwd).mkdir(parents=True, exist_ok=True)
    client = create_llm_client(config)
    try:
        ok, message = client.preflight()
        assert ok, message
        short = client.chat([{"role": "user", "content": "Reply with exactly: ACP_READY"}])
        assert "ACP_READY" in short.content, f"unexpected reply: {short.content[:200]!r}"
        # Above 100 KB the client switches to stdin; late stages send this much.
        filler = "Background sentence to ignore.\n" * 3600
        long = client.chat([{
            "role": "user",
            "content": f"{filler}\nIgnore the text above. Reply with exactly: LONG_READY",
        }])
        assert "LONG_READY" in long.content, f"unexpected long reply: {long.content[:200]!r}"
    finally:
        client.close()
    return "short and 100 KB+ prompts answered"


def _reach(item: tuple[str, str]) -> tuple[str, str]:
    name, url = item
    request = urllib.request.Request(url, headers={"User-Agent": "researchclaw-preflight"})
    try:
        with urllib.request.urlopen(request, timeout=20):
            return name, ""
    except urllib.error.HTTPError as exc:
        # Rate-limited still proves the network path works.
        return name, "" if exc.code == 429 else f"HTTP {exc.code}"
    except Exception as exc:  # noqa: BLE001
        return name, str(getattr(exc, "reason", exc))


def check_literature(config_path: Path, config: RCConfig) -> str:
    with ThreadPoolExecutor() as pool:
        results = dict(pool.map(_reach, HOSTS.items()))
    failed = [f"{name} ({why})" for name, why in results.items() if why]
    assert not failed, "unreachable: " + "; ".join(failed)
    return ", ".join(results) + " reachable"


def check_latex(config_path: Path, config: RCConfig) -> str:
    assert shutil.which("pdflatex"), "pdflatex not installed"
    with tempfile.TemporaryDirectory() as tmp:
        tex = Path(tmp, "t.tex")
        tex.write_text(
            r"\documentclass{article}\usepackage{amsmath,booktabs,graphicx,hyperref,natbib}"
            r"\begin{document}$I^2$ test\end{document}"
        )
        subprocess.run(
            ["pdflatex", "-interaction=nonstopmode", "t.tex"],
            cwd=tmp, capture_output=True, timeout=60,
        )
        assert Path(tmp, "t.pdf").exists(), "test document did not compile"
    return "test document compiled"


CHECKS: list[tuple[str, Callable[[Path, RCConfig], str]]] = [
    ("doctor", check_doctor),
    ("approval gates", check_gates),
    ("synthetic data blocked", check_synthetic_data_blocked),
    ("evidence policy", check_prompts),
    ("Claude login", check_auth),
    ("Claude over ACP", check_acp),
    ("literature sources", check_literature),
    ("LaTeX", check_latex),
]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", type=Path, default=Path("config.arc.yaml"))
    path = parser.parse_args().config
    if not path.exists():
        print(f"{path} not found. Run: bash scripts/cloud_setup.sh")
        return 1
    config = RCConfig.load(path)

    results = []
    for name, check in CHECKS:
        try:
            results.append((True, name, check(path, config)))
        except Exception as exc:  # noqa: BLE001
            results.append((False, name, str(exc) or type(exc).__name__))
    print()
    for ok, name, detail in results:
        print(f"{'PASS' if ok else 'FAIL'}  {name}: {detail}")
    failed = [name for ok, name, _ in results if not ok]
    print("\nREADY" if not failed else f"\nNOT READY: fix {', '.join(failed)} before starting a run")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
