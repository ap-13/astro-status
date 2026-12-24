#!/bin/sh
# One run on the laptop: get the latest results and switches, check what is due, save.
#   taiwan/run.sh          show what is due, and send nothing
#   taiwan/run.sh --live   send it
set -eu
cd "$(dirname "$0")/.."
git pull -q --ff-only
if [ "${1:-}" = --live ]; then
  if [ "$(date +%Y%m%d)" -lt 20270105 ]; then
    echo 'Not before 5 January 2027. Nothing was sent.'
    exit 0
  fi
  python3 check.py --location taiwan --live
  ./save.sh taiwan
else
  python3 check.py --location taiwan
fi
