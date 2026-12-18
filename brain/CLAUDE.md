# CLAUDE.md

Read this first, every session, before any work. It tells you how to work here and how to use the other files.

## Where things live

- [brain/intent.md](intent.md): what we are building and why. Goals, constraints, rights rules, risks.
- [brain/spec.md](spec.md): how it works. All feature rules and design decisions live here.

Read both before you change anything. If a rule is about a specific feature, it belongs in `brain/spec.md`, not here. Don't copy content between files. Link to it instead.

## Rules

1. **Never delete anything in this folder.** That covers files, and text inside files. To change or retire something, mark it as superseded and keep the old text. Don't overwrite it.
2. **Add new facts with today's date.** Write the date as `YYYY-MM-DD` next to each new fact or decision. Check the real date. Don't guess it.
3. **If two files disagree, tell me and ask which one is right.** Don't pick one yourself, and don't edit either file until I answer.
4. **If you're unsure whether something is true, ask me instead of guessing.** This includes blank sections in the docs. Don't fill in a decision I haven't made.

## Working conventions

- Docs hold facts and decisions only. Never add notes about what you did or changed (for example "reorganized into sections", "wording unchanged", "edited on..."). That belongs in your reply to me or in the commit message, not in the files. (2026-12-14)
- Put each fact in the one file where it belongs: the what and why in `brain/intent.md`, the how in `brain/spec.md`.
- Shared interfaces and base modules (for example `templates/base.py`) hold only what every implementation shares. Names, classes and fields specific to one implementation (for example `BallState`, `arena_angle`) live in that implementation's own module, not in the shared one. (2026-12-18)
  > **Superseded 2026-12-18 (in part):** the shared template module is `templates/template_interface.py`, not `templates/base.py`. The rule itself is unchanged.
- Never commit secrets (API keys, OAuth tokens, email credentials).
- Commit only when I ask.
