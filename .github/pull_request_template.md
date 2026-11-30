## Read this first

This repo does not take pull requests (see [CONTRIBUTING.md](../CONTRIBUTING.md)). A PR is closed
without review. Fork it instead; the license is MIT.

## Checklist (maintainer only)

- [ ] `cd python && uv run ruff check . && uv run ruff format --check . && uv run basedpyright && uv run pytest -q` is clean
- [ ] `python/CHANGELOG.md` has an entry for a user-visible change
- [ ] No private repo names, home-directory paths, or secrets in the diff or this description
