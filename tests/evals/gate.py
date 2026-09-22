"""Pure regression-gate logic: compare a run against a baseline, no I/O."""

from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class GateRow:
    key: str
    baseline: float
    current: float
    threshold: float
    passed: bool


@dataclass(frozen=True)
class GateResult:
    passed: bool
    rows: list[GateRow]


def check_regression(
    current: dict[str, float],
    baseline: dict[str, float],
    max_drop: float,
    keys: Sequence[str] = ("faithfulness",),
) -> GateResult:
    """Fail if any gated metric fell more than ``max_drop`` (relative) below baseline.

    A key missing from ``current`` (e.g. ragas unavailable) counts as a failure: the
    gate exists to stop silent regressions, and "could not measure" is one. A key
    missing from ``baseline`` is skipped, there is nothing to regress from.
    """
    rows: list[GateRow] = []
    for key in keys:
        if key not in baseline:
            continue
        base = float(baseline[key])
        threshold = base * (1.0 - max_drop)
        cur = float(current.get(key, float("nan")))
        ok = cur >= threshold  # NaN compares False -> fails
        rows.append(GateRow(key, base, cur, threshold, ok))
    return GateResult(passed=all(r.passed for r in rows), rows=rows)


def format_table(result: GateResult) -> str:
    """Render the gate rows as a fixed-width diff table."""
    lines = [
        f"{'metric':<20}{'baseline':>10}{'current':>10}{'threshold':>11}{'status':>8}",
        "-" * 59,
    ]
    for r in result.rows:
        status = "ok" if r.passed else "FAIL"
        lines.append(
            f"{r.key:<20}{r.baseline:>10.3f}{r.current:>10.3f}{r.threshold:>11.3f}{status:>8}"
        )
    return "\n".join(lines)
