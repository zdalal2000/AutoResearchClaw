"""experiment.forbid_synthetic_data, and gates that must not open by accident."""

from __future__ import annotations

import json
import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from researchclaw.adapters import AdapterBundle
from researchclaw.config import RCConfig, validate_config
from researchclaw.experiment.factory import create_sandbox
from researchclaw.experiment.synthetic_guard import find_synthetic_data_calls
from researchclaw.hitl.adapters.cli_adapter import CLIAdapter
from researchclaw.hitl.config import HITLConfig
from researchclaw.hitl.intervention import HumanAction, PauseReason, WaitingState
from researchclaw.hitl.session import HITLSession
from researchclaw.pipeline.stage_impls import _code_generation, _literature
from researchclaw.pipeline.stages import StageStatus

ROOT = Path(__file__).resolve().parent.parent


def _data(**experiment: object) -> dict:
    return {
        "project": {"name": "t", "mode": "semi-auto"},
        "research": {"topic": "hernia mesh", "domains": ["surgery"]},
        "runtime": {"timezone": "UTC"},
        "notifications": {"channel": "console"},
        "knowledge_base": {"root": "kb"},
        "llm": {"provider": "acp"},
        "web_search": {"enabled": False},
        "experiment": {
            "mode": "sandbox",
            "forbid_synthetic_data": True,
            "sandbox": {"python_path": sys.executable},
            **experiment,
        },
    }


@pytest.fixture
def config() -> RCConfig:
    return RCConfig.from_dict(_data(), check_paths=False)


class _LLM:
    def __init__(self, content: str) -> None:
        self.content = content

    def chat(self, *args: object, **kwargs: object) -> SimpleNamespace:
        return SimpleNamespace(
            content=self.content, finish_reason="stop", total_tokens=1, model="t"
        )


@pytest.mark.parametrize("mode", ["simulated", "agentic", None])
def test_config_rejects_modes_the_guard_cannot_cover(mode: str | None) -> None:
    data = _data(mode=mode)
    if mode is None:
        del data["experiment"]["mode"]
    assert not validate_config(data, check_paths=False).ok


def test_config_rejects_non_boolean_flag() -> None:
    data = _data(forbid_synthetic_data="yes please")
    assert not validate_config(data, check_paths=False).ok


@pytest.mark.parametrize("code", [
    "import numpy as np\nx = np.random.randn(100)",
    "import numpy as np\nrng = np.random.default_rng(0)\nx = rng.normal(0, 1, 9)",
    "import numpy as np\ngen = np.random.default_rng(0)\nx = gen.binomial(1, .5)",
    "import numpy as np\nx = np.random.default_rng(0).uniform()",
    "import numpy.random as nr\nx = nr.poisson(3)",
    "from numpy.random import normal as n\nx = n()",
    "import random\nx = random.gauss(0, 1)",
    "from scipy import stats\nx = stats.norm.rvs(size=10)",
    "from sklearn.datasets import make_classification\nX = make_classification()",
    "class A:\n  def __init__(s):\n    s.r = np.random.RandomState(0)\n    s.x = s.r.normal()",
])
def test_generators_are_found(code: str) -> None:
    assert find_synthetic_data_calls(code)


@pytest.mark.parametrize("code", [
    "import pandas as pd\ndf = pd.read_csv('studies.csv')",
    "import numpy as np\nrng = np.random.default_rng(0)\nb = rng.choice(x, len(x))",
    "import numpy as np\nrng = np.random.default_rng(0)\ni = rng.integers(0, 9, 9)",
    "from scipy.stats import norm\np = norm.sf(1.96)",
    "import math\ng = math.gamma(3)",
    "from scipy import special\nb = special.beta(1, 2)",
])
def test_analysis_and_resampling_are_allowed(code: str) -> None:
    assert not find_synthetic_data_calls(code)


def test_sandbox_refuses_only_generated_data(config: RCConfig, tmp_path: Path) -> None:
    sandbox = create_sandbox(config.experiment, tmp_path / "w")
    bad = "import random\nprint('primary_metric:', random.gauss(0, 1))"
    result = sandbox.run(bad)
    assert result.returncode != 0 and not result.metrics
    assert "forbid_synthetic_data" in result.stderr

    project = tmp_path / "p"
    project.mkdir()
    (project / "main.py").write_text("print('primary_metric: 1.5')")
    assert sandbox.run_project(project).metrics == {"primary_metric": 1.5}
    (project / "data.py").write_text(bad)
    assert sandbox.run_project(project).returncode != 0


def test_guard_is_off_by_default(tmp_path: Path) -> None:
    config = RCConfig.from_dict(_data(forbid_synthetic_data=False), check_paths=False)
    result = create_sandbox(config.experiment, tmp_path).run(
        "import random\nrandom.gauss(0, 1)\nprint('primary_metric: 1.0')"
    )
    assert result.returncode == 0


def _dirs(tmp_path: Path, number: int) -> tuple[Path, Path]:
    stage = tmp_path / f"stage-{number:02d}"
    stage.mkdir()
    return stage, tmp_path


def test_stage4_does_not_invent_papers(
    config: RCConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "researchclaw.literature.search.search_papers_multi_query", lambda *a, **k: []
    )
    invented = _LLM(json.dumps({"candidates": [{"title": "Invented hernia trial"}]}))
    stage, run = _dirs(tmp_path, 4)
    result = _literature._execute_literature_collect(
        stage, run, config, AdapterBundle(), llm=invented
    )
    assert result.status == StageStatus.FAILED
    assert not (stage / "candidates.jsonl").exists()


def test_stage5_does_not_readd_excluded_papers(config: RCConfig, tmp_path: Path) -> None:
    source, _ = _dirs(tmp_path, 4)
    rows = [{"title": f"Hernia mesh trial {i}", "abstract": "hernia"} for i in range(20)]
    (source / "candidates.jsonl").write_text("\n".join(map(json.dumps, rows)))
    stage, run = _dirs(tmp_path, 5)
    result = _literature._execute_literature_screen(
        stage, run, config, AdapterBundle(), llm=_LLM(json.dumps({"shortlist": rows[:2]}))
    )
    assert result.status == StageStatus.DONE
    assert len((stage / "shortlist.jsonl").read_text().splitlines()) == 2

    result = _literature._execute_literature_screen(
        stage, run, config, AdapterBundle(), llm=_LLM("not json")
    )
    assert result.status == StageStatus.FAILED


def test_stage6_does_not_write_template_findings(config: RCConfig, tmp_path: Path) -> None:
    source, _ = _dirs(tmp_path, 5)
    (source / "shortlist.jsonl").write_text(json.dumps({"title": "Real paper"}))
    stage, run = _dirs(tmp_path, 6)
    result = _literature._execute_knowledge_extract(
        stage, run, config, AdapterBundle(), llm=_LLM("not json")
    )
    assert result.status == StageStatus.FAILED
    assert not list(stage.rglob("*.md"))


def test_stage10_does_not_use_random_fallback(config: RCConfig, tmp_path: Path) -> None:
    experiment = replace(
        config.experiment,
        code_agent=replace(config.experiment.code_agent, enabled=False),
        opencode=replace(config.experiment.opencode, enabled=False),
        benchmark_agent=replace(config.experiment.benchmark_agent, enabled=False),
    )
    stage, run = _dirs(tmp_path, 10)
    result = _code_generation._execute_code_generation(
        stage, run, replace(config, experiment=experiment), AdapterBundle(), llm=_LLM("")
    )
    assert result.status == StageStatus.FAILED
    assert not list(stage.rglob("main.py"))


def test_cancelled_abort_is_not_an_approval(monkeypatch: pytest.MonkeyPatch) -> None:
    answers = iter(["q", "n", "a"])  # abort, "Abort? N", then approve
    monkeypatch.setattr("builtins.input", lambda *_: next(answers))
    waiting = WaitingState(stage=5, stage_name="X", reason=PauseReason.GATE_APPROVAL)
    assert CLIAdapter().collect_input(waiting).action == HumanAction.APPROVE
    assert next(answers, None) is None


def test_early_approval_does_not_open_a_later_gate(tmp_path: Path) -> None:
    hitl = HITLConfig.from_dict(
        {"enabled": True, "mode": "gate-only", "timeouts": {"default_human_timeout_sec": 0}}
    )
    session = HITLSession(config=hitl, run_dir=tmp_path)
    (tmp_path / "hitl").mkdir()
    (tmp_path / "hitl" / "response.json").write_text('{"action": "approve"}')
    session.pause(5, "LITERATURE_SCREEN", PauseReason.GATE_APPROVAL)
    assert not (tmp_path / "hitl" / "response.json").exists()
    assert session.wait_for_human().action == HumanAction.ABORT  # timeout, not approval


def test_medical_template_is_valid() -> None:
    text = (ROOT / "configs/medical/config.template.yaml").read_text()
    import yaml

    data = yaml.safe_load(text)
    assert validate_config(data, check_paths=False).ok
    config = RCConfig.from_dict(data, check_paths=False)
    assert config.experiment.forbid_synthetic_data is True
    assert config.hitl.enabled and not config.hitl.timeouts.auto_proceed_on_timeout
