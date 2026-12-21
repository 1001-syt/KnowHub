#!/bin/bash
set -eu
pids=()
stop() {
  kill -TERM "${pids[@]}" 2>/dev/null || true
  wait
}
trap stop EXIT
trap 'exit 0' TERM INT
for q in answers documents; do
  python -m celery -A app.jobs.worker:app worker -Q "$q" -n "$q@%h" --concurrency=1 --without-gossip --without-mingle &
  pids+=($!)
done
python -m app.jobs.outbox &
pids+=($!)
wait -n
exit 1
