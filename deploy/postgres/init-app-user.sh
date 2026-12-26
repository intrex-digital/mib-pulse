set -euo pipefail

APP_DB_PASSWORD="$(cat /run/secrets/db_app_password)"
export DB_APP_PASSWORD="$APP_DB_PASSWORD"
unset APP_DB_PASSWORD

psql \
  --set=ON_ERROR_STOP=1 \
  --username "$POSTGRES_USER" \
  --dbname "$POSTGRES_DB" \
  --set=app_user="$DB_APP_USER" \
  --set=app_db="$POSTGRES_DB" <<'SQL'
\getenv app_password DB_APP_PASSWORD
CREATE EXTENSION IF NOT EXISTS timescaledb;

SELECT format(
    'CREATE ROLE %I LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD %L',
    :'app_user',
    :'app_password'
) \gexec

SELECT format(
    'GRANT CONNECT ON DATABASE %I TO %I',
    :'app_db',
    :'app_user'
) \gexec

REVOKE CREATE ON SCHEMA public FROM PUBLIC;
SELECT format('GRANT USAGE, CREATE ON SCHEMA public TO %I', :'app_user') \gexec
SQL

unset DB_APP_PASSWORD
