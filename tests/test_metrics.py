import pytest

from eval_attest.metrics import MetricError, compute, wilson


def items(*rows):
    return [{"id": f"q{i}", "scores": s} for i, s in enumerate(rows)]


def test_wilson_matches_published_values():
    # Newcombe 1998, table I (score interval without continuity correction).
    assert wilson(81, 263) == pytest.approx((0.2553, 0.3662), abs=5e-5)
    assert wilson(15, 148) == pytest.approx((0.0624, 0.1605), abs=5e-5)
    assert wilson(0, 20) == pytest.approx((0.0, 0.1611), abs=5e-5)
    assert wilson(1, 29) == pytest.approx((0.0061, 0.1718), abs=5e-5)


def test_wilson_stays_inside_zero_and_one():
    assert wilson(28, 28)[1] == 1.0
    assert wilson(0, 28)[0] == 0.0


def test_proportions_get_counts_and_an_interval():
    m = compute(items({"hit@1": 1}, {"hit@1": 0}, {"hit@1": 1}, {"hit@1": 1}))[0]
    low, high = wilson(3, 4)
    assert m == {
        "name": "hit@1",
        "kind": "proportion",
        "value": 0.75,
        "successes": 3,
        "trials": 4,
        "interval": {"method": "wilson", "confidence": 0.95, "low": low, "high": high},
    }


def test_means_get_no_interval():
    assert compute(items({"mrr": 1.0}, {"mrr": 0.5})) == [{"name": "mrr", "kind": "mean", "value": 0.75, "trials": 2}]


@pytest.mark.parametrize(
    "rows, message",
    [
        ([], "no items"),
        ([{}], "no scores"),
        ([{"a": 1}, {"b": 1}], "no score for a"),
        ([{"a": True}], "no score for a"),
        ([{"a": float("nan")}], "finite"),
        ([{"a": 10**400}], "finite"),
    ],
)
def test_bad_items_are_refused(rows, message):
    with pytest.raises(MetricError, match=message):
        compute(items(*rows))


def test_duplicate_item_ids_are_refused():
    with pytest.raises(MetricError, match="duplicate"):
        compute([{"id": "q", "scores": {"a": 1}}] * 2)
