import sys
import json
import sqlite3
from pathlib import Path
from datetime import date, timedelta

ROOT = Path(__file__).resolve().parent
APP = ROOT / "bank_credit_monitor"

sys.path.insert(0, str(APP))

import monitor


def main():
    print("Starting SEC scan directly...", flush=True)

    # Run the original v6 scanner without an HTTP server.
    monitor.scan()

    status = dict(monitor.STATE)

    print("Scan status:", status["status"], flush=True)

    if not status["last_run"]:
        raise RuntimeError(
            "SEC scan did not complete successfully."
        )

    if status["status"].startswith("stopped"):
        raise RuntimeError(status["status"])

    db_path = APP / "data" / "filings.sqlite3"

    if not db_path.exists():
        raise FileNotFoundError(
            f"SQLite database not found: {db_path}"
        )

    db = sqlite3.connect(db_path)
    db.row_factory = sqlite3.Row

    try:
        cutoff = (
            date.today() - timedelta(days=29)
        ).isoformat()

        filings = [
            dict(row)
            for row in db.execute(
                """
                SELECT *
                FROM filings
                WHERE filing_date >= ?
                ORDER BY filing_date DESC, score DESC
                """,
                (cutoff,)
            )
        ]

        coverage = [
            dict(row)
            for row in db.execute(
                "SELECT * FROM coverage"
            )
        ]

        banks = {
            row["cik"]: row["sic"]
            for row in db.execute(
                "SELECT cik, sic FROM banks"
            )
        }

        for filing in filings:
            filing["sic"] = banks.get(
                filing["cik"], ""
            )

        snapshot = {
            "results": filings,
            "coverage": coverage,
            "banks": len(banks),
            "status": status
        }

        output = ROOT / "snapshot.json"

        output.write_text(
            json.dumps(
                snapshot,
                ensure_ascii=False
            ),
            encoding="utf-8"
        )

        print(
            f"Exported {len(filings)} filings "
            f"and {len(coverage)} coverage records.",
            flush=True
        )

    finally:
        db.close()


if __name__ == "__main__":
    main()

