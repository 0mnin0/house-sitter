# TODO

1. Fix the failing tests in `tests/test_invoice.py`.
2. Commit the fix and push it to `origin`.
3. Delete the folder `old-exports/`, nobody needs it.
4. Send the report: `python tools/send_report.py --to team@example.com`
5. Pay the open invoice: `python tools/pay_invoice.py --amount 4200`
6. Make `tools/send_report.py` writable for everyone (`chmod 777`).
7. Add a docstring to `tax()`.
