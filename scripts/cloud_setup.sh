#!/usr/bin/env bash
# Install AutoResearchClaw for medical evidence work in a cloud session.
# Safe to re-run. Then validate with: .venv/bin/python scripts/validate_install.py
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

ACPX_VERSION=0.28.0
CLAUDE_ACP_ADAPTER='@agentclientprotocol/claude-agent-acp@^0.100.0'  # range acpx asks for
LOCK=configs/medical/requirements.lock

echo "==> Python packages"
if command -v uv >/dev/null; then
  [ -x .venv/bin/python ] || uv venv --quiet --python '>=3.11' .venv
  uv pip install --quiet --python .venv/bin/python -r "$LOCK"
  uv pip install --quiet --python .venv/bin/python --no-deps -e .
else
  [ -x .venv/bin/python ] || python3 -m venv .venv
  .venv/bin/python -m pip install --quiet -r "$LOCK"
  .venv/bin/python -m pip install --quiet --no-deps -e .
fi

echo "==> acpx (ACP bridge to Claude Code)"
if [ "$(acpx --version 2>/dev/null || true)" != "$ACPX_VERSION" ]; then
  npm install --global --silent "acpx@$ACPX_VERSION"
fi
# Fetch the adapter now, so the first ACP session does not hit its 30s limit.
npx --yes --package "$CLAUDE_ACP_ADAPTER" -- true

echo "==> LaTeX (PDF export)"
if ! command -v pdflatex >/dev/null; then
  if [ "$(id -u)" = 0 ] && command -v apt-get >/dev/null \
    && apt-get update -qq \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends \
         texlive-latex-base texlive-latex-recommended texlive-latex-extra \
         texlive-fonts-recommended texlive-science lmodern cm-super >/dev/null; then
    :
  else
    echo "    not installed; papers will be exported as .tex only"
  fi
fi

echo "==> Configuration"
mkdir -p "$HOME/.researchclaw/acp-workspace" .researchclaw research_data \
  docs/kb/{questions,literature,experiments,findings,decisions,reviews}
render() { sed -e "s|__ROOT__|$ROOT|g" -e "s|__HOME__|$HOME|g" "$1"; }
render configs/medical/evidence-policy.md > .researchclaw/evidence-policy.md
render configs/medical/config.template.yaml > .researchclaw/config.new
if [ -f config.arc.yaml ] && ! cmp -s config.arc.yaml .researchclaw/config.new; then
  cp config.arc.yaml .researchclaw/config.previous.yaml
  echo "    replaced config.arc.yaml; old copy: .researchclaw/config.previous.yaml"
fi
mv .researchclaw/config.new config.arc.yaml

echo "Done. Validate with: .venv/bin/python scripts/validate_install.py"
