## What

<!-- one or two sentences; link the issue if any -->

## Why

<!-- the problem, not the diff -->

## Checklist

- [ ] Tests added/updated (`tests/unit` for pure logic, `tests/integration` for anything touching Qdrant/Postgres/Redis)
- [ ] `docs/codebase-guide.md` updated if files were added or moved
- [ ] ADR written in `docs/adr/` if this makes an architectural choice
- [ ] Eval suite passes: `make eval-gate` shows no faithfulness regression (> 5% drop fails CI)
- [ ] Conventional Commit title (`feat(retrieval): ...`, `fix(api): ...`)
