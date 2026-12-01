#!/usr/bin/env bash
# VM-DEPLOY-1: load the MZ_APP Data Pump export into this server's Oracle, once, and prove it is the same data.
#
#   deploy/vm/import.sh /srv/mzfoodtraker/backup/mz_app_YYYYMMDD.dmp /srv/mzfoodtraker/backup/integrity-source.json
#
# Refuses when MZ_APP already exists here (it never replaces or empties a database). Data Pump is a logical, platform
# independent format, so the export of the PC loads on any server CPU; data files are never copied.
# The account comes with its grants, quota and password from the export. Afterwards the integrity snapshot of the imported
# schema must equal the source snapshot (rows and column fingerprints of all tables, objects and their status, privileges).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
MZ="$HERE/mz"
DUMP="${1:?dump file}"
SOURCE_SNAPSHOT="${2:?source integrity snapshot (json)}"
BACKUP_DIR="${MZ_BACKUP_DIR:-/srv/mzfoodtraker/backup}"
[ -f "$DUMP" ] && [ -f "$SOURCE_SNAPSHOT" ] || { echo "import: files not found"; exit 2; }
case "$(dirname "$(readlink -f "$DUMP")")" in "$(readlink -f "$BACKUP_DIR")") ;; *) echo "import: put the dump in $BACKUP_DIR"; exit 2;; esac
NAME="$(basename "$DUMP")"

sql() {  # sqlplus as SYSDBA inside the PDB; prints rows only
  "$MZ" exec -T -e ORACLE_PDB_SID=FREEPDB1 oracle sqlplus -s / as sysdba
}

echo "import: waiting for the database"
state=down
for _ in $(seq 1 90); do  # the PDB answers once the first start (database creation, minutes on a small VM) is done
  if [ "$(printf "set heading off feedback off pagesize 0\nselect open_mode from v\$pdbs where name='FREEPDB1';\n" | sql 2>/dev/null | tr -d '[:space:]')" = "READWRITE" ]; then
    state=open; break
  fi
  sleep 10
done
[ "$state" = open ] || { echo "import: the database did not open"; exit 2; }

existing="$(printf "set heading off feedback off pagesize 0\nselect count(*) from dba_users where username='MZ_APP';\n" | sql | tr -d '[:space:]')"
if [ "$existing" != "0" ]; then
  echo "import: refused, MZ_APP already exists in this database (nothing was changed)"
  exit 3
fi

# Data Pump backups replace archived redo here: switch the image's ARCHIVELOG/FORCE LOGGING default off once, so archived
# logs never fill the disk, and remove the ones the image shipped with (a fresh database: nothing of MZ_APP in them).
if [ "$(printf "set heading off feedback off pagesize 0\nselect log_mode from v\$database;\n" | sql | tr -d '[:space:]')" = "ARCHIVELOG" ]; then
  echo "import: switching the database to NOARCHIVELOG (one restart of the instance)"
  printf "shutdown immediate\nstartup mount\nalter database noarchivelog;\nalter database open;\nalter database no force logging;\nalter pluggable database all open;\nalter pluggable database all save state;\n" \
    | "$MZ" exec -T oracle sqlplus -s / as sysdba >/dev/null
  printf "delete noprompt archivelog all;\n" | "$MZ" exec -T oracle rman target / >/dev/null || true
fi
printf "create or replace directory MZ_BACKUP as '/backup';\n" | sql >/dev/null
"$MZ" exec -T -u root oracle chown oracle:oinstall "/backup/$NAME"
"$MZ" exec -T -e ORACLE_PDB_SID=FREEPDB1 oracle bash -c \
  "impdp \\\"/ as sysdba\\\" schemas=MZ_APP directory=MZ_BACKUP dumpfile=$NAME logfile=${NAME%.dmp}.imp.log" \
  | grep -E 'ORA-|error|completed' || true

exec bash "$HERE/verify.sh" "$SOURCE_SNAPSHOT"
