"""Golden-set eval runner.

    python -m tests.evals.run --golden tests/evals/golden.jsonl [--config full] [--limit N]
        [--gate tests/evals/baseline.json --max-drop 0.05] [--out eval-results/]

Ragas metrics are optional: without the ``eval`` extra the run still reports
citation_accuracy, numeric match and latency. Only ``main`` prints; everything else returns.
"""

import argparse
import asyncio
import inspect
import json
import statistics
import subprocess
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from tests.evals.gate import check_regression, format_table
from tests.evals.metrics import citation_accuracy, exact_numeric_match

from agentic_rag.core.config import Settings, get_settings
from agentic_rag.core.container import build_container
from agentic_rag.domain.models import Query
from agentic_rag.services.answer import AnswerService
from agentic_rag.services.retrieval import RetrievalService
from agentic_rag.services.rewrite import QueryRewriteService

CONFIGS: dict[str, dict[str, bool]] = {
    "naive": {"use_hybrid": False, "use_rerank": False, "use_rewrite": False},
    "hybrid": {"use_hybrid": True, "use_rerank": False, "use_rewrite": False},
    "rerank": {"use_hybrid": True, "use_rerank": True, "use_rewrite": False},
    "full": {"use_hybrid": True, "use_rerank": True, "use_rewrite": True},
}
RAGAS_METRICS = ("faithfulness", "context_precision", "context_recall", "answer_relevancy")
MAX_CONCURRENCY = 8
DEFAULT_OUT = Path("eval-results")


def load_golden(path: Path, limit: int | None = None) -> list[dict[str, Any]]:
    rows = [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    return rows[:limit] if limit else rows


def git_sha() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"], text=True, stderr=subprocess.DEVNULL
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def p95(values: list[float]) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    return s[min(len(s) - 1, round(0.95 * (len(s) - 1)))]


async def _container(settings: Settings) -> Any:
    c = build_container(settings)
    return await c if inspect.isawaitable(c) else c


async def run_config(
    config: str, golden: list[dict[str, Any]], settings: Settings, container: Any
) -> list[dict[str, Any]]:
    """Answer every golden question under ``config``; return one result row per question.

    The semantic cache is disabled so repeated runs measure the pipeline, not Redis.
    """
    retrieval = RetrievalService(
        container.embedder,
        container.vector_store,
        container.reranker,
        QueryRewriteService(container.llm, settings.rewriter_model),
        top_k=settings.retrieval_top_k,
        rerank_top_k=settings.rerank_top_k,
        **CONFIGS[config],
    )
    answerer = AnswerService(retrieval, container.llm, None, container.embedder, settings.llm_model)
    sem = asyncio.Semaphore(MAX_CONCURRENCY)

    async def one(item: dict[str, Any]) -> dict[str, Any]:
        async with sem:
            t0 = time.perf_counter()
            ans = await answerer.answer(Query(text=item["question"]))
            total_ms = (time.perf_counter() - t0) * 1000
            cit_acc = await citation_accuracy(ans, container.llm, model=settings.judge_model)
        return {
            "id": item["id"],
            "category": item.get("category"),
            "question": item["question"],
            "ground_truth": item["ground_truth"],
            "answer": ans.text,
            "contexts": [sc.chunk.text for sc in ans.contexts],
            "citation_ids": [c.chunk_id for c in ans.citations],
            "citation_accuracy": cit_acc,
            "numeric_match": (
                exact_numeric_match(ans.text, item["ground_truth"])
                if item.get("category") == "numeric"
                else None
            ),
            "latency_ms": {**ans.latency_ms, "total": total_ms},
        }

    return list(await asyncio.gather(*(one(i) for i in golden)))


def compute_ragas(rows: list[dict[str, Any]], settings: Settings) -> dict[str, float] | None:
    """Ragas scores for ``rows`` or ``None`` (with a warning on stderr) if unavailable."""
    try:
        from datasets import Dataset
        from langchain_anthropic import ChatAnthropic
        from ragas import evaluate
        from ragas.embeddings import HuggingfaceEmbeddings
        from ragas.llms import LangchainLLMWrapper
        from ragas.metrics import (
            answer_relevancy,
            context_precision,
            context_recall,
            faithfulness,
        )
    except ImportError as exc:
        print(
            f"WARNING: ragas unavailable ({exc}). Install with `uv sync --extra eval`. "
            "Reporting citation_accuracy, numeric match and latency only.",
            file=sys.stderr,
        )
        return None
    try:
        ds = Dataset.from_dict(
            {
                "user_input": [r["question"] for r in rows],
                "response": [r["answer"] for r in rows],
                "retrieved_contexts": [r["contexts"] for r in rows],
                "reference": [r["ground_truth"] for r in rows],
            }
        )
        judge = LangchainLLMWrapper(
            ChatAnthropic(
                model=settings.judge_model,
                api_key=settings.anthropic_api_key.get_secret_value(),
                temperature=0,
            )
        )
        result = evaluate(
            ds,
            metrics=[faithfulness, context_precision, context_recall, answer_relevancy],
            llm=judge,
            embeddings=HuggingfaceEmbeddings(model_name=settings.embedding_model),
        )
        df = result.to_pandas()
        return {m: float(df[m].mean()) for m in RAGAS_METRICS if m in df.columns}
    except Exception as exc:  # ragas API drifts between minors; never lose the run over it
        print(f"WARNING: ragas evaluation failed: {exc!r}", file=sys.stderr)
        return None


def summarize(
    config: str, rows: list[dict[str, Any]], ragas: dict[str, float] | None
) -> dict[str, Any]:
    totals = [r["latency_ms"]["total"] for r in rows]
    numeric = [r["numeric_match"] for r in rows if r["numeric_match"] is not None]
    summary: dict[str, Any] = {
        "config": config,
        "timestamp": datetime.now(UTC).isoformat(timespec="seconds"),
        "git_sha": git_sha(),
        "n_questions": len(rows),
        "citation_accuracy": statistics.fmean(r["citation_accuracy"] for r in rows)
        if rows
        else 0.0,
        "numeric_match_rate": statistics.fmean(numeric) if numeric else None,
        "p50_latency_ms": statistics.median(totals) if totals else 0.0,
        "p95_latency_ms": p95(totals),
        "ragas_available": ragas is not None,
    }
    summary.update(ragas or {})
    return summary


def markdown_row(s: dict[str, Any]) -> str:
    def f(key: str) -> str:
        v = s.get(key)
        return "n/a" if v is None else f"{v:.3f}"

    return (
        f"| {s['config']} | {f('faithfulness')} | {f('context_precision')} | "
        f"{f('context_recall')} | {f('citation_accuracy')} | {s['p95_latency_ms']:.0f} |"
    )


MARKDOWN_HEADER = (
    "| Configuration | Faithfulness | Ctx Precision | Ctx Recall | Citation Acc | p95 ms |\n"
    "|---|---|---|---|---|---|"
)


def write_results(summary: dict[str, Any], rows: list[dict[str, Any]], out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    path = out_dir / f"{stamp}-{summary['config']}.json"
    path.write_text(json.dumps({"summary": summary, "rows": rows}, indent=2), encoding="utf-8")
    return path


async def store_run(summary: dict[str, Any], database_url: str) -> bool:
    """Insert the summary into ``eval_runs``; returns False (no raise) if the DB is away."""
    try:
        from sqlalchemy import text
        from sqlalchemy.ext.asyncio import create_async_engine

        engine = create_async_engine(database_url)
        try:
            async with engine.begin() as conn:
                # Schema is owned by alembic (0001_initial); this is an insert only.
                await conn.execute(
                    text(
                        "INSERT INTO eval_runs (id, created_at, config, metrics, git_sha) "
                        "VALUES (:id, now(), CAST(:config AS JSONB), CAST(:metrics AS JSONB), :sha)"
                    ),
                    {
                        "id": uuid.uuid4().hex,
                        "config": json.dumps({"name": summary["config"]}),
                        "metrics": json.dumps(summary),
                        "sha": summary["git_sha"],
                    },
                )
        finally:
            await engine.dispose()
    except Exception as exc:  # best effort: an eval run must not fail on bookkeeping
        print(f"WARNING: could not store run in Postgres: {exc!r}", file=sys.stderr)
        return False
    return True


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--golden", type=Path, required=True)
    p.add_argument("--config", choices=CONFIGS, default="full")
    p.add_argument("--limit", type=int, default=None)
    p.add_argument("--out", type=Path, default=DEFAULT_OUT)
    p.add_argument("--gate", type=Path, default=None, help="baseline.json to compare against")
    p.add_argument("--max-drop", type=float, default=0.05)
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    settings = get_settings()
    golden = load_golden(args.golden, args.limit)

    async def _run() -> list[dict[str, Any]]:
        container = await _container(settings)
        return await run_config(args.config, golden, settings, container)

    rows = asyncio.run(_run())
    ragas = compute_ragas(rows, settings)  # sync: ragas drives its own event loop
    summary = summarize(args.config, rows, ragas)
    path = write_results(summary, rows, args.out)
    asyncio.run(store_run(summary, settings.database_url))

    print(json.dumps(summary, indent=2))
    print(f"\nwrote {path}\n\n{MARKDOWN_HEADER}\n{markdown_row(summary)}")

    if args.gate is None:
        return 0
    baseline = json.loads(args.gate.read_text(encoding="utf-8"))
    result = check_regression(summary, baseline, args.max_drop)
    print(f"\nGate vs {args.gate} (max drop {args.max_drop:.0%}):\n{format_table(result)}")
    print("GATE PASSED" if result.passed else "GATE FAILED")
    return 0 if result.passed else 1


if __name__ == "__main__":
    sys.exit(main())
