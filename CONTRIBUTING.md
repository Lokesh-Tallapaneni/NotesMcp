# Contributing to NotesMCP

Bug reports, fixes, documentation and new sources are welcome.

## Before you start

- **Found a bug or have an idea?** [Open an issue](https://github.com/Lokesh-Tallapaneni/NotesMcp/issues/new/choose). For anything bigger than a small fix, wait for an answer before you write the code, so you don't build something that won't be merged.
- **Found a security problem?** Don't open an issue. Follow [SECURITY.md](SECURITY.md).
- **Never post private data.** Leave keys, passwords, server addresses and your own notes out of issues, logs, screenshots and test data.

## Set up

You need Python 3.11 or newer, [uv](https://docs.astral.sh/uv/) and git. Fork the repository, clone your fork, then run in its folder:

```bash
uv sync --extra dev
uv run playwright install chromium    # for the browser tests
sh .githooks/install.sh               # privacy checks on commit and push
```

The privacy checks stop a commit that carries secrets or personal details. They also expect your commits to use your GitHub noreply address, which is under GitHub › Settings › Emails.

[Develop NotesMCP](documentation/develop/index.md) covers running the app on throwaway data and how the code is laid out.

## Make the change

1. Create a branch from `main`.
2. Read [Architecture](documentation/develop/architecture.md) to see where the change belongs, and follow the nearest existing code. There are guides for [a new source](documentation/develop/adding-a-source.md), [an agent runtime](documentation/develop/adding-a-runtime.md) and [hooks and jobs](documentation/develop/hooks-jobs.md).
3. Add a test. A bug fix needs one that fails without the fix.
4. Update the documentation, and add a line under *Unreleased* in [CHANGELOG.md](CHANGELOG.md) if users will notice the change.
5. Run the checks:

    ```bash
    uv run ruff check . && uv run ruff format --check .
    uv run mypy
    NOTESMCP_SKIP_POSTGRES=1 uv run pytest -n auto
    ```

    [Testing](documentation/develop/testing.md) shows how to run a single test, the Postgres tests and the PowerShell versions.

The Android app has its own rules in [android/CLAUDE.md](android/CLAUDE.md). A change to the API must update the server and the app together.

## Open a pull request

- Keep it to one change, and say what it does and why.
- Add screenshots for a visible change, using made-up data.
- You may use AI tools, but you are responsible for what you submit: read it, understand it and test it.

One person maintains this project in their spare time, so a review can take a while, and not every change will be accepted.

## Be respectful

Discuss the work, not the person. Harassment and insults are not accepted. The maintainer may remove comments or block people who do this, and you can report abuse to GitHub from the menu on any comment.

## Licence

NotesMCP is under the [Apache License 2.0](LICENSE). By contributing, you agree that your contribution is under the same licence and that you have the right to submit it. If you add someone else's code, font or image, say so in the pull request and list it in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
