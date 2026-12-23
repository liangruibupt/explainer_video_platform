# Coding principles

<!-- Template from ai-coding-pipeline/templates: the project-neutral part of fps-web-game's
     docs/principles.md. Add the project's own principles (domain model, style, performance
     budgets) below the line. -->

1. **Separate logic from presentation.** Rules and state changes live in plain modules with no UI or rendering dependency, so they can be unit tested directly.
2. **Data-driven.** Tunable numbers and content live in config/data files; adding content should not require changing logic.
3. **Single source of truth.** State lives in one place; the UI and the debug handle read it and keep no copies.
4. **Deterministic and testable.** Randomness goes through an injectable seeded RNG; time-based loops support a fixed step that tests can advance.
5. **Small PRs.** One PR does one thing. Source additions stay at or under the merge limit in `.pipeline/config.json` (tests, evidence, lock files and generated files do not count); over it, the PR needs the product owner's approval.
6. **Tests come with the code.** New logic comes with unit tests; new user-visible behaviour comes with a run check that asserts it.
7. **Fail loudly.** Do not swallow errors; show load and runtime failures to the user and log them.
8. **No unused abstractions.** Do not build plugin systems or generic frameworks ahead of need.
9. **Strict types where the language has them.** No escape hatches without a comment saying why.
10. **Readability first.** Name things after the domain; keep functions short.
11. **Budget for performance.** Measure against a stated budget; avoid per-frame or per-request allocation in hot paths.
12. **No unlicensed assets.** Generate them with code or use CC0 assets, and record the source.

---
<!-- project-specific principles -->
