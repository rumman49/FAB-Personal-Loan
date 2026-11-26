"""Stage C building blocks that can be checked without models: the tokenizer, rank fusion, and the retrieval metrics."""
import numpy as np
import pytest

from fab import config
from fab.stage_c import light_stem, light_tokens, metrics, rrf, to_returned, tokenizer


def test_light_stemmer_joins_the_words_stage_b_missed():
    assert light_stem("reschedule") == light_stem("rescheduling")
    assert light_stem("cancel") == light_stem("cancellation") == light_stem("cancelled") == light_stem("cancelling")
    assert light_stem("fees") == light_stem("fee")
    assert light_stem("5.40") == "5.40" and light_stem("525") == "525"          # figures are never altered
    assert light_stem("aed") == "aed"


def test_light_stemmer_does_not_merge_different_fee_words():
    assert light_stem("settlement") != light_stem("late")
    assert light_stem("processing") != light_stem("rescheduling")


def test_tokenizer_context_restores_the_original():
    import common
    before = (common.tokens, dict(common.SYN))
    with tokenizer("light-nosyn"):
        assert common.tokens is light_tokens and common.SYN == {}
    assert common.tokens is before[0] and common.SYN == before[1]


def test_rrf_rewards_agreement():
    assert set(rrf([[1, 2, 3], [3, 2, 9]])[:2]) == {2, 3}      # both lists contain 2 and 3; 1 and 9 appear once


def test_to_returned_deduplicates_parents():
    assert to_returned([0, 1, 2, 3], [5, 5, 7, 5]) == [5, 7]


def test_metrics_on_a_tiny_hand_computed_case():
    # 3 chunks, 2 facts. chunk0 holds fact0, chunk1 holds nothing, chunk2 holds fact1.
    cp = np.array([[1, 0], [0, 0], [0, 1]], dtype=bool)
    chars = [10, 10, 10]
    # question evidence = fact1 only; ranking puts chunk1 first (wrong), chunk2 second (right)
    m = metrics([[1, 2, 0]], [[1]], cp, chars, [[1, 2, 0]], cp, cp, tagged=False)
    assert m["hit@1"] == 0 and m["hit@3"] == 1
    assert m["mrr"] == 0.5
    assert m["recall@1"] == 0 and m["recall@3"] == 1
    assert m["precision@3"] == pytest.approx(1 / 3, abs=1e-3)
    assert m["ndcg@3"] == pytest.approx(1 / np.log2(3), abs=1e-3)            # one relevant item at rank 2, ideal has it at rank 1
    # evidence = both facts, perfect order
    m2 = metrics([[0, 2, 1]], [[0, 1]], cp, chars, [[0, 2, 1]], cp, cp, tagged=False)
    assert m2["ndcg@3"] == pytest.approx(1.0, abs=1e-3) and m2["recall@3"] == 1.0 and m2["mrr"] == 1.0


def test_own_column_accuracy_counts_text_found_under_the_wrong_product():
    ut = np.array([[1], [1]], dtype=bool)            # both units contain the fact's text
    up = np.array([[0], [1]], dtype=bool)            # only unit 1 is under the fact's own product
    cp = up
    wrong = metrics([[0, 1]], [[0]], cp, [5, 5], [[0, 1]], ut, up, tagged=True)
    right = metrics([[1, 0]], [[0]], cp, [5, 5], [[1, 0]], ut, up, tagged=True)
    assert wrong["own_column_acc@1"] == 0.0 and right["own_column_acc@1"] == 1.0
