# v6 + Vercel + manually triggered GitHub Actions

Original v6 files inside `bank_credit_monitor/` are byte-for-byte unchanged.

1. Create a PRIVATE GitHub repository and upload the contents of this ZIP (the folder contents, not the outer folder).
2. If you want to preserve your completed 5,992-company SIC cache, copy `data/filings.sqlite3` from the original v6 into `bank_credit_monitor/data/filings.sqlite3` before the first workflow run and commit it to the PRIVATE repository. SQLite may contain source evidence and coverage information. Never upload it to a public repo without review.
3. In GitHub > Actions > `scan SEC manually` > Run workflow. There is NO schedule. The workflow runs the unchanged v6 HTTP backend, waits for completion, commits `snapshot.json` and the SQLite checkpoint. SEC request pacing stays in v6.
4. In Vercel, import the GitHub repository as a project. Root directory = repository root; framework preset = Other. Deploy. Vercel serves the unchanged HTML UI via a Python read-only adapter, using the committed snapshot.
5. Subsequent manual scans update the snapshot and trigger a Vercel deployment on push.

## Constraints
- Vercel cannot host the long-running v6 Python server or persist its SQLite DB; this adapter serves snapshots. The scan button in the unchanged UI cannot trigger a scan on Vercel. Use GitHub Actions > Run workflow.
- The initial 5,992-company discovery can be lengthy; bring your existing database checkpoint. Github-hosted jobs are time-limited.
- The UI is unchanged but its status wording and scan button were designed for a local live backend. Data is only as fresh as the last manual workflow.
- A GitHub repository holding the SQLite cache and snapshot should be private. Vercel deployments may expose filing summaries publicly unless deployment protection is configured.
- This package has not been deployed to GitHub or Vercel; run the workflow and check its logs.
