---
paths:
  - "**/*.py"
  - "**/*.pyi"
---

# Code Style

- Keep comments minimal.
- Prefer one-line comments when a comment is needed.
- Comments should explain intent, constraints, or why something is done, not restate obvious code behavior.
- Do not leave task history, bug-fix history, or ticket narration in code comments unless the code depends on that context.
- Prefer self-explanatory names over explanatory comments.
- Follow the existing naming convention of the surrounding code before introducing a new pattern.
- Do not rename existing symbols purely for style unless the task requires it.
- Avoid overly short names unless they are already standard in the local context.
- Prefer small, focused functions over large multi-purpose ones.
- Avoid hidden side effects in utility functions.
