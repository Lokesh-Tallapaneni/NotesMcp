---
paths:
  - "pyproject.toml"
  - "uv.lock"
  - "src/**"
  - "tests/**"
  - ".github/workflows/**"
  - ".pre-commit-config.yaml"
  - "CHANGELOG.md"
  - "README.md"
---

# Python Packaging & Release Rules

These rules apply when working on anything that affects the published package surface, build,
dependencies, CI, or release process. They complement `code-style.md` and the project CLAUDE.md.

## Single Source Of Truth

- `pyproject.toml` is the only place build, dependency, lint, type, and test config live (PEP 621).
- Build backend: `hatchling`. Do not switch to setuptools without a stated reason.
- Do not duplicate config between `pyproject.toml`, `setup.cfg`, `setup.py`, or tool-specific dotfiles.
- `requires-python` must match the lowest version the code actually supports. Raise it deliberately, not by accident.

## Project Metadata

- `project.name`, `project.version` (or `dynamic = ["version"]`), `project.description`, `project.readme`, `project.license`, `project.authors`, `project.urls`, and `project.classifiers` must all be present and accurate before any release.
- `license` uses an SPDX identifier (`"MIT"`, `"Apache-2.0"`). No free-text licenses.
- `classifiers` includes one `Programming Language :: Python :: 3.X` per supported version, plus `Development Status`, `Operating System`, `Typing :: Typed`.
- `project.urls` includes at minimum `Homepage`, `Source`, `Issues`, `Changelog`.

## Type Distribution

- Ship a `py.typed` marker file at `src/<package_name>/py.typed` (empty file). Without it, downstream type checkers ignore your annotations (PEP 561).
- Include `py.typed` in the wheel: under hatchling this is automatic for files inside the package; verify with `uv build && unzip -l dist/*.whl | grep py.typed`.
- Public stubs (`.pyi`) live next to the module they describe, never in a separate `stubs/` tree.

## Versioning And Changelog

- SemVer: `MAJOR.MINOR.PATCH`. Breaking API change → MAJOR. New feature, backward-compatible → MINOR. Bug fix only → PATCH.
- Single source of version: either static `version = "x.y.z"` in `pyproject.toml`, OR `dynamic = ["version"]` driven from one location (e.g. `src/<pkg>/__init__.py:__version__` via `hatch-vcs`). Never both.
- `CHANGELOG.md` follows Keep-a-Changelog format. Sections: `### Added`, `### Changed`, `### Deprecated`, `### Removed`, `### Fixed`, `### Security`. Unreleased entries go under a `## [Unreleased]` heading and are moved to a dated release section on tag.
- Every behavior-changing PR updates `CHANGELOG.md` in the same diff.

## Public API Surface

- The public API = symbols re-exported from the top-level package `__init__.py`, plus anything documented in README or referenced from `[project.scripts]` / `[project.entry-points]`.
- Every module that exposes a public surface declares `__all__` explicitly. Names not in `__all__` are private; renaming or removing them is not a breaking change.
- Underscore-prefixed names are private. Do not import them from outside the owning subpackage.
- Removing or renaming a public symbol requires: `DeprecationWarning` raised for ≥ 1 minor release, `### Deprecated` entry in changelog, then removal in the next MAJOR.

## Dependencies And Reproducibility

- Declare runtime deps in `[project.dependencies]`. Declare dev/test/docs deps in `[dependency-groups]` (PEP 735) — not in `[project.optional-dependencies]` unless they are genuinely user-facing extras.
- Use `uv` for environment management. Commit `uv.lock`. Run tools via `uv run <cmd>` so they use the locked env, not the user's shell.
- Pin upper bounds only when there is a known incompatibility; otherwise allow caret/range to avoid blocking downstream users.
- Never commit `dist/`, `build/`, `*.egg-info/`, `__pycache__/`, `.venv/`, or any virtualenv. Verify `.gitignore` covers them.
- Never commit `.env`, `~/.pypirc`, or credential files. Add to `.gitignore` explicitly even if a parent gitignore covers them.

## Quality Gates

- Lint: `uv run ruff check` and `uv run ruff format --check`. Both must pass.
- Type check: `uv run mypy --strict src` must pass. Do not blanket-`# type: ignore`; narrow to the specific error code.
- Tests: `uv run pytest`. Add a regression test for every bug fix that fails on the pre-fix commit.
- All four gates run on every PR via CI. A PR that fails any gate does not merge.

## Pre-Commit Hooks

- `.pre-commit-config.yaml` pins `astral-sh/ruff-pre-commit` to a tag and runs both `ruff check --fix` and `ruff format`.
- Include `check-merge-conflict`, `end-of-file-fixer`, `trailing-whitespace`, `check-yaml`, and `check-toml` from `pre-commit/pre-commit-hooks`.
- Hooks pinned to specific revs; bump via Renovate/Dependabot, not silently.

## CI / Release

- Two workflows:
  - **CI** (`.github/workflows/ci.yml`) — runs on `push` and `pull_request`. Matrix across every Python version in `classifiers`. Steps: install uv → `uv sync --all-extras --dev` → lint → typecheck → test.
  - **Release** (`.github/workflows/release.yml`) — runs on tag push (`v*`). Steps: `uv build` → `uv publish` via **Trusted Publishing (OIDC)**, not a PyPI API token.
- No PyPI token in GitHub Secrets. Use Trusted Publishing configured at pypi.org and the `permissions: id-token: write` block in the workflow.
- Publish to TestPyPI first for any non-patch release; verify install before tagging the real release.
- Run `pip-audit` (or `uv pip audit` when available) in CI on the locked env. Fail on any known CVE that has a fix available.

## Logging And Errors At Package Boundary

- Library code uses `logging.getLogger(__name__)`; it does **not** call `logging.basicConfig` or add handlers. The application/entry point configures logging.
- Errors raised across the package boundary are subclasses of the project root exception (e.g. `NotesMCPError`). Do not leak adapter-native exceptions.
- Never log secrets, full tokens, or raw user payloads at INFO+. Redact at the boundary.

## Documentation

- `README.md` is what PyPI renders. Keep the top under 200 lines and lead with: one-line description, install command, minimal usage snippet, link to full docs.
- Every new public function/class gets a one-line docstring at minimum. Longer docstrings only when behavior, invariants, or units are non-obvious.
- Update `README.md` and `CHANGELOG.md` in the same PR as the behavior change. A PR that ships a feature without doc updates is incomplete.
