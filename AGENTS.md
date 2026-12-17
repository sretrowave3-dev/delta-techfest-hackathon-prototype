# Repository Git Push & Branch Workflow

This project uses a three-branch collaboration workflow before merging into `main`:

- **This laptop's branch:** `parivx`
- **Teammate branch 2:** `strykeViv`
- **Teammate branch 3:** TBD (to be named later)
- **Integration branch:** `main`

## Push Convention (This Laptop)

- Always commit and push work from this laptop to the `parivx` branch (never push directly to `main` unless explicitly asked during final integration).
- Use this commit message format:
  `parivx integrated ai for '<feature summary>' at '<HH:mm-dd-MM-yyyy>'`
  (Use the current local system time/date.)
- Before committing, verify `git status` and ensure no `.env` files, API keys, or secrets are staged.

## Final Integration Plan

- Once all three teammate branches (`parivx`, `strykeViv`, and the 3rd branch) are ready, inspect diffs across all three against `main`, resolve overlaps cleanly so every teammate's features are preserved with no conflicts, run `pytest`, and integrate into `main`.
