#!/usr/bin/env bash
set -euo pipefail

if [ -z "$(ls -A /lab 2>/dev/null)" ]; then
  mkdir -p /lab/logs /lab/src /lab/backup /lab/scripts
  printf "hello world\nitem 1\nitem 2\n" > /lab/src/app.txt
  printf "INFO service started\nERROR disk full\nWARN high load\n" > /lab/logs/sys.log
  printf '#!/usr/bin/env bash\necho "lab cron tick: $(date -Iseconds)" >> /lab/logs/cron.log\n' > /lab/scripts/tick.sh
  chmod +x /lab/scripts/tick.sh
fi

exec "$@"
