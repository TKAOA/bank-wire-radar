bank wire radar v4 · windows + chrome

setup
1. install Python 3.10+ (add Python to PATH).
2. double-click START_MONITOR.bat, then click scan sec in Chrome.
3. use 'coverage audit' to inspect included/excluded SICs and errors; 'export briefs' for the rolling feed.

configuration
- SEC contact: ak.basil@yahoo.com, already configured in config.json.
- SEC pacing: minimum 1.0 second between requests (including retries), with a shared rate limiter.
- news window: 30 rolling calendar days including today, crossing year boundaries.
- the app scans only filings in that window and removes older filings from the local database on the next scan. The feed itself always filters to 30 days, even without a new scan.
- scan sec is manual; the app does not run unattended scheduled scans. A full first universe scan can take hours at one request per second.

SICs included by default
6021 national commercial banks
6022 state commercial banks
6035 savings institutions, federally chartered
6036 savings institutions, not federally chartered
6099 functions related to depository banking, nec
6712 offices of bank holding companies

SEC current exchange ticker directory (Nasdaq, NYSE, NYSE American) is screened against these SICs. Configured seed CIKs are included regardless of SIC. 6712 is broad and needs manual review. Historical delisted banks are not captured; this is not a certified full bank-parent universe. Coverage audit CSV includes SIC, inclusion/exclusion decision and errors.

The brief engine selects substantive filing/exhibit sentences and flags credit, earnings, M&A, capital, regulatory/legal, leadership and dividends. It is not generative Reuters copy; verify source links. Credit flags can reflect routine earnings and do not establish preannouncements. Full exhibit coverage and earnings-date comparisons remain incomplete.

Run regression tests with: python -m unittest test_engine.py

v5 changes
- Local port changed from 8765 to 8766 in both server and Windows BAT launcher.
- Added SEC SICs 6141, 6153, 6159, 6162, 6163 as a separate nonbank-lender cohort. These are NOT automatically treated as deposit-taking banks.
- Feed has banks and nonbank lenders tabs. All filings and credit alerts can span both groups. The coverage audit records 'bank', 'nonbank lender', or 'excluded'.
- SEC pacing remains 1 request per second and the news window remains 30 rolling calendar days.

v6 cached universe / resume
- Every SIC lookup is saved immediately to data/filings.sqlite3, including exclusions and errors.
- Later scans reuse valid SIC checks for seven days. Unchecked or failed companies are retried.
- On each scan, only selected bank/lender companies are queried for 8-Ks. Previously saved accession numbers are skipped.
- The 5,992-company SEC ticker list is still loaded to detect new listings, but cached non-bank companies no longer cause individual SEC submissions requests.

IMPORTANT IF YOU HAVE A V5 SCAN RUNNING:
1. Let the current scan finish if convenient.
2. Close the old Python server window before replacing files.
3. Extract v6 into a NEW folder. Copy the entire OLD data folder into the new bank_credit_monitor folder. This preserves filings.sqlite3 and SIC checkpoints. Do not overwrite the old data folder with an empty one.
4. Double-click the new START_MONITOR.bat. No need to restart the full SIC verification during the seven-day cache period.
