"""The template split: no wording leaks from train into test, all informal rows are test, and the result is reproducible."""
import pytest

from fab.split import QUESTIONS, build

pytestmark = pytest.mark.skipif(not QUESTIONS.exists(), reason="question dataset not found")


@pytest.fixture(scope="module")
def built():
    return build()


def test_every_question_is_in_exactly_one_group(built):
    rows, summary = built
    assert len(rows) == 3143 and len({r["question_id"] for r in rows}) == 3143
    assert sum(summary["counts"].values()) == 3143


def test_no_template_is_in_both_train_and_test(built):
    rows, _ = built
    train = {(r["intent_name"], r["template_id"]) for r in rows if r["split"] == "train"}
    test = {(r["intent_name"], r["template_id"]) for r in rows if r["split"] == "test_template"}
    assert train and test and not (train & test)


def test_all_informal_rows_are_held_out_and_only_they(built):
    rows, _ = built
    assert all((r["style"] == "informal") == (r["split"] == "test_informal") for r in rows)


def test_every_intent_keeps_something_to_train_on(built):
    rows, _ = built
    train_intents = {r["intent_name"] for r in rows if r["split"] == "train"}
    assert train_intents == {r["intent_name"] for r in rows}


def test_split_is_reproducible(built):
    assert build()[0] == built[0]


def test_the_dataset_has_only_a_handful_of_distinct_core_questions(built):
    """Guards the honest limit: if this ever changes (new data), the router evaluation notes must be revisited."""
    _, summary = built
    assert summary["distinct_core_questions"] == 26 and summary["intents_with_one_core"] == 20
