#!/usr/bin/env bash
# Wait for the latest execution of every migration job; fail if any failed.  wait_jobs.sh <rg>
set -euo pipefail
RG=$1
for job in $(az containerapp job list -g "$RG" --query "[?starts_with(name,'migrate-')].name" -o tsv); do
  for _ in $(seq 60); do
    st=$(az containerapp job execution list -g "$RG" -n "$job" --query "sort_by([], &properties.startTime)[-1].properties.status" -o tsv)
    [[ "$st" == Succeeded ]] && { echo "  $job ok"; break; }
    [[ "$st" == Failed ]] && { echo "  $job FAILED"; exit 1; }
    sleep 10
  done
done
