#!/usr/bin/env bash
set -euo pipefail

REPO=${REPO:-obadasemary/dock-brawl}
BRANCH=${BRANCH:-bot/roster-update}
ROOT=${ROOT:-$(git -C "$(dirname "$0")" rev-parse --show-toplevel)}

pr=$(gh pr list --repo "$REPO" --state open --label needs-enrichment --head "$BRANCH" --json number -q '.[0].number')
if [ -z "$pr" ]; then
  echo "No open PR labelled needs-enrichment; nothing to do."
  exit 0
fi

T=$(mktemp -d)
WT="$T/wt"
cleanup() { git -C "$ROOT" worktree remove --force "$WT" 2>/dev/null || true; rm -rf "$T"; }
trap cleanup EXIT

git -C "$ROOT" fetch -q origin main "$BRANCH"
git -C "$ROOT" worktree add -q --detach "$WT" "origin/$BRANCH"
cd "$WT"
git show origin/main:public/roster.json > "$T/base.json"

if [ -n "${AA_HTML:-}" ]; then
  src=(--aa-html "$AA_HTML")
else
  src=(--fetch)
fi
python3 scripts/roster_enrich.py enrich --roster public/roster.json --base "$T/base.json" "${src[@]}" --write --section "$T/section.md"
node tests/validate-roster.mjs

if ! git diff --quiet -- public/roster.json; then
  git add public/roster.json
  git commit -q -F - <<'EOF'
Add AA leaderboard scores to the new roster entries

Fills aaHle, gpqa and the card rank for the entries this pull
request adds and for entries whose index the API changed, read from
the public Artificial Analysis leaderboard page by
scripts/roster_enrich_pr.sh. Scores marked manual or verified and
scores sourced from vendor pages are left alone.

Roster-Stage: enrich
EOF
else
  git commit -q --allow-empty -F - <<'EOF'
Record that the AA leaderboard had no new scores

scripts/roster_enrich_pr.sh found nothing to add for the entries in
this pull request. The commit marks stage 2 as done and starts the
pull request checks and the Claude review.

Roster-Stage: enrich
EOF
fi
git push -q origin "HEAD:refs/heads/$BRANCH"

gh pr view "$pr" --repo "$REPO" --json body -q .body > "$T/body.md"
python3 scripts/roster_enrich.py splice --body "$T/body.md" --section "$T/section.md" > "$T/new-body.md"
gh label create enriched --repo "$REPO" --color 0E8A16 --description "Page scores added by the Mac routine" --force
gh pr edit "$pr" --repo "$REPO" --body-file "$T/new-body.md" --add-label enriched --remove-label needs-enrichment
echo "Enriched PR #$pr"
