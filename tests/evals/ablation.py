"""Run every retrieval config on the golden set and write the README ablation table.

python -m tests.evals.ablation [--golden golden.jsonl] [--limit N] [--out eval-results/]
"""

import argparse
import asyncio
import sys
from pathlib import Path

from tests.evals.run import (
    CONFIGS,
    DEFAULT_OUT,
    MARKDOWN_HEADER,
    _container,
    compute_ragas,
    load_golden,
    markdown_row,
    run_config,
    store_run,
    summarize,
    write_results,
)

from agentic_rag.core.config import get_settings


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--golden", type=Path, default=Path("tests/evals/golden.jsonl"))
    p.add_argument("--limit", type=int, default=None)
    p.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = p.parse_args(argv)

    settings = get_settings()
    golden = load_golden(args.golden, args.limit)
    container = asyncio.run(_container(settings))

    lines = [MARKDOWN_HEADER]
    for config in CONFIGS:  # sequential: configs share one GPU/CPU reranker and one rate limit
        print(f"== {config} ({len(golden)} questions)", file=sys.stderr)
        rows = asyncio.run(run_config(config, golden, settings, container))
        summary = summarize(config, rows, compute_ragas(rows, settings))
        write_results(summary, rows, args.out)
        asyncio.run(store_run(summary, settings.database_url))
        lines.append(markdown_row(summary))

    table = "\n".join(lines)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "ablation.md").write_text(table + "\n", encoding="utf-8")
    print(table)
    return 0


if __name__ == "__main__":
    sys.exit(main())
