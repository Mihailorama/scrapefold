# Project agent rules

## Durable lessons and owner corrections

- Before finishing substantial work, check whether a recurring mistake, a verified workaround, or an owner correction yields a reusable rule.
- Check existing instructions and skills first. Update the matching rule in place, reconcile contradictions, and avoid duplicate or single-session skills.
- Keep project-specific guidance in this repository; put a reusable workflow in the existing relevant skill. Keep shared policies in AGENTS.md and make them available to Claude Code through CLAUDE.md.
- Turn a fixed behavioral bug into the smallest meaningful regression check, reusing the existing tests or evals. Instruction-only edits need a diff and consistency review, not an artificial test suite.
- Record verified guidance and when it applies. Keep secrets and private client material out of shared instructions and global skills; preserve existing access, approval, and data-storage boundaries.

## CLI contract for agent skills (2026-12-13)

Since 0.12.0 the `enrichfold` CLI is the search layer for every agent on devserver and the Mac; skills (keenable-search, factcheck) call it instead of search MCPs. The command names (`search`, `ask`, `doctor`, `mcp`), their flags and the `--json` shapes (`search`: `{query, results: [{engine, engines, title, url, snippet, score}]}`, `ask`: `{engine, model, answer, citations: [{url, title, snippet}]}`, errors: `{error}` with exit code 1) are a contract. Before changing any of them, tell the `devserver-harness-config-claude` session and agree on the migration. Adding optional fields is fine.
