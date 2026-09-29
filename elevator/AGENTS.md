# General Principles

- Be concise, precise, direct, information-dense, and technical.
- Do not use emojis, em-dashes, fluff, filler, or marketing language.
- Avoid fancy bullet formatting such as bold prefixes. Use simple, plain bullet points.
- Terminology: Use inclusive, modern language at all times.
- Keep this file lean. Only add new guidelines or project instructions with explicit user permission.
- Keep .gitignore minimal. Only add entries when required and do not bloat it.
- Use conventional commits for all git commit messages.

# Codebase Architecture

- Maintain a modular structure with clear separation of concerns.
- Isolate discrete-event simulation engine, dispatch strategy, scenario replay, rule checker, and web interface.
- Write readable, maintainable, and reusable code with clean interfaces.
- Prefer Python standard library for core simulation, replay runner, and checker to ensure friction-free execution.

# Performance and Portability

- Write platform-agnostic code compatible across macOS, Linux, and Windows.
- Keep replay and checker execution fast, lightweight, and deterministic.

# Environment and Dependencies

- Use uv for all environment, package, and script execution workflows.
- Target Python 3.14 by default. Downgrade only when strictly required for package compatibility.
- Do not install packages or system tools without explicit prior user approval.

# Code Quality and Type Safety

- Use ruff for formatting and linting.
- Use ty for type checking.
- Provide explicit static type annotations on all function signatures and module interfaces.

# Simulation Determinism

- Ensure discrete-event simulation runs produce deterministic, reproducible logs across all scenario runs.
