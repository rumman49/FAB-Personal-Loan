"""Draft relevance labels: structural checks only. Whether the labels are right is the second person's decision."""
import csv

import pytest

from fab.labels import QUESTIONS, build_labels

pytestmark = pytest.mark.skipif(not QUESTIONS.exists(), reason="question dataset not found")


@pytest.fixture(scope="module")
def labels():
    return build_labels()


def test_one_label_per_question_and_all_unverified(labels):
    with open(QUESTIONS, encoding="utf-8", newline="") as fh:
        ids = [r["id"] for r in csv.DictReader(fh)]
    assert [l["question_id"] for l in labels] == ids and len(ids) == 3143
    assert all(l["label_status"] == "UNVERIFIED" and l["review_status"] == "PENDING" and l["reviewer"] == "" for l in labels)


def test_product_mapping_is_not_decided(labels):
    assert {l["relevant_product_ids"] for l in labels} == {"PENDING_MAPPING"}


def test_silent_topics_are_labelled_not_stated(labels):
    by_intent = {l["intent_name"]: l for l in labels}
    assert by_intent["part_payment"]["expected_behaviour"] == "NOT_STATED_HANDOFF"
    assert by_intent["vat_on_fees"]["expected_behaviour"] == "NOT_STATED_HANDOFF"
    assert by_intent["part_payment"]["relevant_fact_ids"] == ""


def test_every_cited_fact_id_exists(labels):
    from fab.facts import build_rows
    ids = {f["fact_id"] for f in build_rows()}
    for l in labels:
        assert set(filter(None, l["relevant_fact_ids"].split(";"))) <= ids
