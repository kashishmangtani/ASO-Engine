#!/bin/bash
# The always-on scheduler service (docker-compose.yml): no cron entry on the server is needed.
# Times are UTC (02:30 UTC is 08:00 in India).
#   every hour at :30  backup.sh hourly   (02:30 runs the daily backup instead)
#   1st of the month   drill.sh at 04:00  (restores the newest backup into a throwaway database)
# A failed job is logged (and pings its heartbeat's /fail); the loop carries on.
set -u
echo "scheduler: started; hourly backups at :30, daily at 02:30 UTC, restore drill on the 1st at 04:00 UTC"
last=""
while true; do
  now=$(date -u +%Y%m%d%H%M)
  if [ "$now" != "$last" ]; then
    last="$now"
    day=$(date -u +%d); hour=$(date -u +%H); minute=$(date -u +%M)
    if [ "$minute" = 30 ]; then
      if [ "$hour" = 02 ]; then backup.sh daily || echo "scheduler: daily backup failed" >&2
      else backup.sh hourly || echo "scheduler: hourly backup failed" >&2; fi
    fi
    if [ "$day" = 01 ] && [ "$hour" = 04 ] && [ "$minute" = 00 ]; then
      drill.sh || echo "scheduler: restore drill failed" >&2
    fi
  fi
  sleep 20
done
