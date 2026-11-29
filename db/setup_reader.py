"""Provision the PostgreSQL reader after loading the demo database."""

import os
import re
import secrets

from seed_demo import DEMO_DATABASE, PROJECT_ROOT, run_psql


READER_ROLE = "ecommerce_reader"
READER_ENV = PROJECT_ROOT / ".env.reader"


def load_or_create_password():
    try:
        fd = os.open(READER_ENV, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        settings = dict(line.split("=", 1) for line in READER_ENV.read_text(encoding="ascii").splitlines())
        password = settings.get("ANALYTICS_DB_PASSWORD", "")
        if (
            settings.get("ANALYTICS_DB_NAME") != DEMO_DATABASE
            or settings.get("ANALYTICS_DB_USER") != READER_ROLE
            or not re.fullmatch(r"[A-Za-z0-9_-]{43}", password)
        ):
            raise SystemExit("The reader settings in .env.reader are incomplete or invalid.")
        return password

    with os.fdopen(fd, "w", encoding="ascii") as file:
        password = secrets.token_urlsafe(32)
        file.write(
            f"ANALYTICS_DB_NAME={DEMO_DATABASE}\n"
            f"ANALYTICS_DB_USER={READER_ROLE}\n"
            f"ANALYTICS_DB_PASSWORD={password}\n"
        )
    return password


if __name__ == "__main__":
    permissions_sql = PROJECT_ROOT / "db" / "003_analytics_reader.sql"
    run_psql(DEMO_DATABASE, permissions_sql.read_text(encoding="utf-8"))
    password = load_or_create_password()
    # psql hashes the password locally before sending ALTER ROLE to PostgreSQL.
    run_psql(DEMO_DATABASE, f"\\password {READER_ROLE}\n{password}\n{password}\n")
    print(f"Provisioned {READER_ROLE} on {DEMO_DATABASE}. Credentials are in .env.reader.")
