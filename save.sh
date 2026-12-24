#!/bin/sh
# Commit this place's results and push them. Used on GitHub and on the laptop.
#   ./save.sh github
# Run it only in a copy of the repository kept for the checker: if another place pushed
# first, it drops local changes, except this place's own results, and starts from theirs.
set -eu
place=$1
cd "$(dirname "$0")"

commit() {
  git add data
  git diff --cached --quiet && { echo 'Nothing new to save.'; exit 0; }
  git commit -q -m "Results from $place, $(date -u '+%Y-%m-%d %H:%M') UTC"
}

commit
for try in 1 2 3; do
  git push -q && exit 0
  keep=$(mktemp -d)
  mkdir -p "$keep/locations" "$keep/history"
  cp "data/locations/$place.json" "$keep/locations/"
  cp "data/history/$place.json" "$keep/history/" 2>/dev/null || true
  git fetch -q
  git reset -q --hard '@{upstream}'
  mkdir -p data
  cp -r "$keep/." data/
  rm -r "$keep"
  python3 check.py --location "$place" --rebuild
  commit
done
echo 'Could not push the results.' >&2
exit 1
