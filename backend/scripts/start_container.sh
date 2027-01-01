#!/bin/sh
set -eu

if [ -n "${POSTGRES_HOST:-}" ]; then
    DATABASE_URL=$(python - <<'PY'
from os import environ

from sqlalchemy.engine import URL

url = URL.create(
    "postgresql+asyncpg",
    username=environ["POSTGRES_USER"],
    password=environ["POSTGRES_PASSWORD"],
    host=environ["POSTGRES_HOST"],
    database=environ["POSTGRES_DB"],
)
print(url.render_as_string(hide_password=False))
PY
    )
    export DATABASE_URL
    unset POSTGRES_PASSWORD
fi

python -c 'from src.core.config import get_settings; get_settings().validate_deployment()'
chmod 0700 data
alembic upgrade head
python -m scripts.seed_admin
exec uvicorn src.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips='*'
