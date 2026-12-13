"""python -m sortdesk_sim --days 28 --dsn postgresql://postgres:postgres@localhost:5432/sortdesk"""

import argparse
import os
import time
from pathlib import Path

from .engine import simulate
from .scenario import Scenario, default_incidents
from .writer import write

ROOT = Path(__file__).resolve().parents[2]


def main() -> None:
    ap = argparse.ArgumentParser(description="Simulate the sort center and load it into PostgreSQL.")
    ap.add_argument("--days", type=int, default=28, help="28 = full period; 7 = quick run for CI")
    ap.add_argument("--base-daily", type=int, default=100_000)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--dsn", default=os.environ.get("SORTDESK_DSN", "postgresql://postgres:postgres@localhost:5432/sortdesk"))
    args = ap.parse_args()

    t = time.time()
    res = simulate(Scenario(days=args.days, base_daily=args.base_daily, seed=args.seed, incidents=default_incidents()))
    print(f"simulated {len(res.tables['parcels']['trip']):,} parcels in {time.time() - t:.0f}s")
    sql = [p.read_text() for p in sorted((ROOT / "db" / "init").glob("*.sql"))]
    write(res, args.dsn, sql, log=lambda m: print(f"  writing {m}"))
    print(f"done in {time.time() - t:.0f}s")


if __name__ == "__main__":
    main()
