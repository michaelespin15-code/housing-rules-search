from collections import Counter

from housing_search.questions import check_labels, expected_groups, is_refusal, load_questions, parse_group


def test_at_least_forty_questions_and_ten_unanswerable():
    questions = load_questions()
    kinds = Counter(q["category"] for q in questions)
    assert len(questions) >= 40
    assert kinds["unanswerable"] >= 10 and kinds["out_of_scope"] >= 1
    assert all(kinds[name] > 0 for name in ("single", "two_docs", "tenant"))


def test_about_a_third_is_held_back_in_every_category():
    questions = load_questions()
    test = [q for q in questions if q["split"] == "test"]
    assert 0.28 <= len(test) / len(questions) <= 0.40
    assert {q["category"] for q in test} == {q["category"] for q in questions}


def test_ids_are_unique_and_every_row_has_an_expected_answer():
    questions = load_questions()
    assert len({q["id"] for q in questions}) == len(questions)
    assert all(q["expected"] for q in questions)


def test_refusal_categories_expect_refuse_and_the_rest_expect_pages():
    for q in load_questions():
        assert is_refusal(q) == (q["category"] in ("unanswerable", "out_of_scope"))
        if not is_refusal(q):
            assert expected_groups(q)


def test_two_document_questions_need_two_groups():
    assert all(len(q["expected"]) == 2 for q in load_questions() if q["category"] == "two_docs")


def test_parse_group_reads_alternatives():
    assert parse_group("abcs:4|ag-guide:50") == [("abcs", 4), ("ag-guide", 50)]


def test_check_labels_flags_a_missing_page_and_a_missing_phrase(pages):
    good = {"id": "a", "expected": ["guide-a:2"], "answer_contains": ["14 days"]}
    wrong_page = {"id": "b", "expected": ["guide-a:9"], "answer_contains": None}
    wrong_phrase = {"id": "c", "expected": ["guide-a:1"], "answer_contains": ["14 days"]}
    problems = check_labels([good, wrong_page, wrong_phrase], pages)
    assert len(problems) == 2 and problems[0].startswith("b") and problems[1].startswith("c")
