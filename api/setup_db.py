"""Create the tables if they are missing: python -m api.setup_db"""
from pathlib import Path

from api.db import query


def main():
    # the lock lets two copies start at the same moment
    query("SELECT pg_advisory_xact_lock(1);" + Path(__file__).with_name("schema.sql").read_text())


if __name__ == "__main__":
    main()
