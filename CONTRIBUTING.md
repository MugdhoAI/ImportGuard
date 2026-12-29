# Contributing to ImportGuard

ImportGuard is a review-first CSV mapping and validation workspace (Python 3.11+ / FastAPI, with a frontend in `frontend/`). Contributions of all sizes are welcome, including Winter of Code (WoCS) contributions.

## WoCS workflow

1. Pick an open issue labelled `wocs`. Difficulty is shown by `level 1`, `level 2`, or `level 3` (`level 3` is the most involved).
2. Comment on the issue asking to be assigned, and wait for a maintainer to assign it before starting work. One assignee per issue.
3. Fork the repository and create a branch from `main`, e.g. `feat/short-description` or `fix/short-description`.
4. Keep the pull request scoped to the assigned issue. Link it with `Closes #<issue-number>` in the PR description.
5. Do not remove or change the `wocs` / level labels; maintainers apply them.

## Local setup

```bash
git clone https://github.com/MugdhoAI/ImportGuard.git
cd ImportGuard
python -m venv .venv
pip install -r requirements.txt
```

Then run the app as described in `README.md` and open http://127.0.0.1:8000. Node.js 18+ is only needed to rebuild the landing page in `frontend/`.

## Before opening a pull request

Run the checks that apply to your change and paste the results in the PR:

```bash
python -m pytest -q
python -m ruff check .
npm --prefix frontend test
npm --prefix frontend run build
```

- Add or update tests for behaviour changes.
- Never commit secrets, `.env` files, uploaded CSVs, or personal data. Uploads are processed in memory; keep it that way.
- No arbitrary code execution: only the approved transforms (`identity`, `trim`, `collapse_whitespace`, `lowercase`, `uppercase`) may run on user data unless a maintainer approves a new one in the issue.
- Respect the documented limits (5 MB, 5,000 rows, 100 columns) unless the issue says otherwise.
- Update `README.md` / `docs/` when behaviour or setup changes.

## Pull requests

- Use a clear title and explain what changed, why, and how you verified it.
- Include screenshots for UI changes.
- Be ready to address review comments; PRs with no activity after a maintainer follow-up may be closed so the issue can be reassigned.

## Reporting problems

Open an issue with steps to reproduce, expected vs. actual behaviour, and a minimal sample CSV with no personal data.

By contributing, you agree that your contributions are licensed under the MIT License in `LICENSE`.

## AI assistance policy

AI tools may help you explore the codebase, understand an issue, draft code or documentation, and prepare tests. You remain responsible for the contribution: review every line, verify factual claims against primary sources, run the relevant checks, and be able to explain the change in review. Disclose AI assistance in your pull request. Do not submit bulk generated, copied, or unreviewed content, and do not use AI to inflate scope or labels. Pull requests that the author cannot explain or verify may be closed.
