# AutoResearchClaw: medical research setup

Read `docs/MEDICAL_SETUP.md` before running anything.

- Set up with `bash scripts/cloud_setup.sh`, then run
  `.venv/bin/python scripts/validate_install.py`. Start no research run unless it
  prints `READY` and the user asked for that run.
- Approval gates belong to the user. Never run `researchclaw approve`, or write
  `hitl/response.json`, unless the user has seen that stage's output and approved
  that stage in this conversation. Never use `--auto-approve` or `--mode`.
- Do not turn off `experiment.forbid_synthetic_data`, or work around it.
- Never commit `research_data/`, `artifacts/` or `config.arc.yaml`.
