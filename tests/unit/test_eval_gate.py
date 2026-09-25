import math

import pytest
from tests.evals.gate import check_regression, format_table

BASE = {"faithfulness": 0.80, "context_precision": 0.70}


def test_passes_when_within_tolerance():
    r = check_regression({"faithfulness": 0.77}, BASE, max_drop=0.05)
    assert r.passed is True
    assert r.rows[0].threshold == pytest.approx(0.76)


def test_fails_when_drop_exceeds_tolerance():
    r = check_regression({"faithfulness": 0.75}, BASE, max_drop=0.05)
    assert r.passed is False
    assert r.rows[0].passed is False


def test_exact_threshold_passes():
    r = check_regression({"faithfulness": 0.76}, BASE, max_drop=0.05)
    assert r.passed is True


def test_improvement_passes():
    assert check_regression({"faithfulness": 0.95}, BASE, max_drop=0.05).passed


def test_missing_current_metric_fails():
    r = check_regression({}, BASE, max_drop=0.05)
    assert r.passed is False
    assert math.isnan(r.rows[0].current)


def test_missing_baseline_key_is_skipped():
    r = check_regression({"faithfulness": 0.9}, {}, max_drop=0.05)
    assert r.rows == []
    assert r.passed is True


def test_multiple_keys_all_must_pass():
    cur = {"faithfulness": 0.80, "context_precision": 0.50}
    r = check_regression(cur, BASE, max_drop=0.05, keys=("faithfulness", "context_precision"))
    assert r.passed is False
    assert [row.passed for row in r.rows] == [True, False]


def test_format_table_marks_failures():
    r = check_regression({"faithfulness": 0.5}, BASE, max_drop=0.05)
    table = format_table(r)
    assert "faithfulness" in table
    assert "FAIL" in table
    assert "0.800" in table
