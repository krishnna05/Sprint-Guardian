#!/usr/bin/env bash
set -euo pipefail

# Exercise the real parser without invoking a model or connecting to Jira.
runner=automation/sprint-guardian-run.sh
stub=$(mktemp -d)
trap 'rm -f "$stub/codex"; rmdir "$stub"' EXIT
cat > "$stub/codex" <<'STUB'
#!/usr/bin/env bash
set -eu
  [[ "$*" == *"--sandbox read-only"* ]] || exit 1
  prompt=$(cat)
  [[ "$prompt" == *"Never write to Jira"* && "$prompt" != *"legacy-authority"* ]]
STUB
chmod +x "$stub/codex"
export PATH="$stub:$PATH"
[[ "$(command -v codex)" == "$stub/codex" ]]
export SPRINT_ASSIGNER_APPROVED_BY=legacy-authority
for flag in --apply --approved-by --approval-note; do
  status=0
  bash "$runner" --mode suggest-owner "$flag" example 2>/dev/null || status=$?
  [[ "$status" == 2 ]]
done
for template in automation/prompts/*.md; do
  bash "$runner" --mode "$(basename "$template" .md)" --output-file /dev/null >/dev/null
done
