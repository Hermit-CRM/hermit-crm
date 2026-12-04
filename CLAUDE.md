# Hermit CRM: rules for AI sessions working on this repo (the code, not a data folder)

**Installing rather than changing it?** If the person you are talking to
unpacked this folder to *use* Hermit CRM, none of the rules below apply. Read
`INSTALL.md` and follow that instead.

Layout: the package is `src/hermitcrm/` (`cli.py` entry point, `store.py` file
store, `models.py`, `web.py` + `templates/` + `static/`, `migrations.py`,
`secrets.py`, `updates.py`, `datafolder.py` for `init`). Tests are in `tests/`.
The spec is `docs/ARCHITECTURE.md`.

- Set up with `python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'`.
- `.venv/bin/pytest` must pass before any commit.
- Commit messages for AI-made changes start with "ai:".
- No new runtime dependencies without discussion.
- Never put real people, companies or email addresses in code, tests or docs;
  use fictional names and example.com / example.org.
- The one address that is real on purpose: `feedback@hermitcrm.io`, the project's
  own contact address, is the default `feedback_email`. It lives once in code
  (`DEFAULT_ADDRESS` in `src/hermitcrm/feedback.py`) and in the feedback help and
  changelog; tests import the constant. Do not "fix" it to example.org.
- The one exception: the `after` credits in `src/hermitcrm/default_frameworks.toml`
  (and the outreach frameworks spec, plans and help page) name the authors of
  published sales methods, as credit. Prospects, customers and every test fixture
  stay fictional; do not "fix" the credits away.
- Changing front-matter keys or values means a new numbered migration in
  `migrations.py` (idempotent, front matter only) plus tests.
- Keep writes deterministic and interaction bodies byte for byte.
- Try changes against a demo folder: `.venv/bin/hermitcrm init /tmp/x --demo`.
