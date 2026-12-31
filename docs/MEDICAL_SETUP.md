# Medical research setup (Claude login, no API key)

For systematic reviews, meta-analyses and surgical papers in a Claude Code cloud
session.

## Install and validate

```bash
bash scripts/cloud_setup.sh
```

```bash
.venv/bin/python scripts/validate_install.py
```

Do not start a run until the second command prints `READY`. It starts no research
run, but it does send a few short prompts to Claude.

The setup script renders `configs/medical/config.template.yaml` to `config.arc.yaml`
(gitignored). Edit the template, not the rendered file, or the next setup replaces
your change.

### Cloud environment

The cloud environment must allow these hosts, or literature search fails:
`api.openalex.org`, `api.semanticscholar.org`, `export.arxiv.org`,
`api.crossref.org`, `api.datacite.org`.

Setup script for the environment:

```bash
if [ -f AutoResearchClaw/scripts/cloud_setup.sh ]; then bash AutoResearchClaw/scripts/cloud_setup.sh; fi
```

## How it uses Claude

`llm.provider: acp` drives the Claude Code CLI through `acpx`, with the login the
session already has. Usage counts against that account's Claude plan. Leave
`ANTHROPIC_API_KEY` unset; Claude Code may bill it instead, and validation fails
if it is set. OpenCode, Gemini images and MetaClaw need other accounts and are off.

## Running a study

```bash
.venv/bin/researchclaw run --topic "Your PICO question"
```

For a cohort or registry study add `--profile medical_observational`. Put extracted
or de-identified data in `research_data/` (gitignored, so it is lost with the
container: keep your own copy). Prompts and any file contents the pipeline includes
in them are sent to Claude, so do not use identifiable patient data.

### Approval gates

The run waits for you after stages 4, 5, 6, 8, 9, 10, 12, 14, 15, 17, 20 and 22, and
also pauses after 1, 2, 3, 13, 16, 18 and 23. No answer within 24 hours aborts it.
Without a terminal, answer from another shell:

```bash
.venv/bin/researchclaw status artifacts/<run>
```

```bash
.venv/bin/researchclaw approve artifacts/<run>
```

```bash
.venv/bin/researchclaw reject artifacts/<run> --reason "..."
```

Do not pass `--mode`: it replaces this gate list with a preset. The web server
(`researchclaw serve`) auto-approves by default and does not use these gates.

### No synthetic data

`experiment.forbid_synthetic_data: true` makes the pipeline stop where it would
otherwise invent something:

| Stage | Default behaviour | With the setting |
|---|---|---|
| 4 Literature | LLM-written, then placeholder, papers | fails |
| 5 Screening | re-adds excluded papers to reach 15; template scores | keeps exclusions; fails |
| 6 Extraction | "Template key finding" cards | fails |
| 10 Code | random-number fallback experiment | fails |
| 10, 12, 13 Execution | runs any code | refuses code that draws random observations |
| 17 Draft | medical topics may proceed with no metrics | blocked, except reviews |

The code check is static. It does not catch invented numbers typed in as literals,
so check every value in the generated code at the stage 10 gate.

## Limits for publishable reviews

- No PubMed, Embase or Cochrane search. Run and document those yourself.
- Screening uses titles and abstracts, by one model. PRISMA expects full-text review
  and normally two independent reviewers.
- For topics containing "review" or "meta-analysis", stage 17 can draft without
  analysis results. Check that every pooled number traces to your data.
- Paper prompts come from the machine-learning bank, so expect ML-style structure
  to correct. Export uses the generic template, not a journal's.
