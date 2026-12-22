import json
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from answer import GENERAL_LABEL, REFUSAL, check_citations, is_refusal, ollama_llm  # noqa: E402
from evaluate import (  # noqa: E402
    CachedPost,
    check_disjoint,
    cites_gold,
    closest_similarity,
    general_knowledge_ok,
    hit_counts,
    load_questions,
    score_answer,
    score_retrieval,
    summarize,
    uncited_claims,
)


def question(name, kind="in_scope", pages=(1,), text=None):
    q = {"id": name, "question": text or name, "kind": kind, "llm": True}
    if kind == "in_scope":
        q["expected"] = [{"file": "N.pdf", "pages": list(pages)}]
    return q


def hit(page, also=()):
    return {"source_file": "N.pdf", "page": page,
            "also": [{"source_file": "N.pdf", "page": p} for p in also]}


def result(text, pages):
    hits = [hit(p) for p in pages]
    cited, invalid = check_citations(text, hits)
    return {"answer": text, "hits": hits, "cited": cited, "invalid_citations": invalid,
            "refusal": is_refusal(text), "usage": {"seconds": 1.0}}


class RetrievalScoreTest(unittest.TestCase):
    def test_known_scores_on_a_fake_set(self):
        questions = [question("first"), question("fourth"), question("missed"),
                     question("outside", "out_of_scope")]
        found = {"first": [1, 2, 3, 4, 5], "fourth": [2, 3, 4, 1, 5], "missed": [2, 3, 4, 5, 6]}
        ranks = score_retrieval(questions, lambda q: [hit(p) for p in found[q]])
        self.assertEqual(ranks, {"first": 1, "fourth": 4, "missed": None})
        self.assertEqual(hit_counts(ranks), {1: 1, 3: 1, 5: 2})

    def test_a_repeated_slide_counts_as_its_gold_page(self):
        ranks = score_retrieval([question("q", pages=[9])], lambda q: [hit(2, also=[9])])
        self.assertEqual(ranks, {"q": 1})


class AnswerScoreTest(unittest.TestCase):
    def test_known_scores_on_a_fake_set(self):
        gk = f"{REFUSAL}.\n\n{GENERAL_LABEL} It ranks the data first."
        rows = [score_answer(q, r) for q, r in [
            (question("good"), result("The mean uses every value [N, p. 1]. It changes when one value changes.", [1, 2])),
            (question("wrong page"), result("The mean uses every value [N, p. 2].", [1, 2])),
            (question("refused"), result(f"{REFUSAL}.", [2, 3])),
            (question("near miss", "out_of_scope"), result(f"{REFUSAL}.", [2])),
            (question("fooled", "out_of_scope"), result("Sure, here it is [N, p. 7].", [2])),
            (question("general", "general_knowledge"), result(gk, [2])),
        ]]
        self.assertEqual(summarize(rows), {
            "cites a gold page, required format": (1, 3),
            "cites a gold page, any format": (1, 3),
            "cites a gold page, any format, when one was retrieved": (1, 2),
            "false refusals": (1, 3),
            "false refusals, when a gold page was retrieved": (0, 2),
            "refusal phrase anywhere in an in-scope answer": (1, 3),
            "claims without a citation": (1, 3),
            "answers citing a page that was not retrieved": (1, 6),
            "out-of-scope refusals": (1, 2),
            "general-knowledge paragraph correct": (1, 1),
        })

    def test_one_gold_citation_among_others_is_enough(self):
        r = result("Both matter [N, p. 2] [N, p. 1].", [1, 2])
        self.assertTrue(cites_gold(r, question("q")))

    def test_a_page_cited_by_label_counts_only_in_the_any_format_score(self):
        r = result("The formula is on this page [S2, p. 1].", [3, 1])
        row = score_answer(question("q"), r)
        self.assertFalse(row["cites_gold"])
        self.assertTrue(row["cites_gold_any_format"])
        self.assertEqual((row["label_citations"], row["not_retrieved"]), (1, 0))

    def test_a_label_with_the_wrong_page_or_number_is_not_a_source(self):
        for text in ("See this page [S1, p. 1].", "See this page [S9, p. 1]."):
            row = score_answer(question("q"), result(text, [3, 1]))
            self.assertFalse(row["cites_gold_any_format"])
            self.assertEqual((row["label_citations"], row["not_retrieved"]), (0, 1))

    def test_a_late_refusal_is_found_but_is_not_a_plain_refusal(self):
        row = score_answer(question("q"), result(f"One could try this.\n\n{REFUSAL}.", [1]))
        self.assertEqual((row["refusal"], row["says_missing"]), (False, True))

    def test_general_knowledge_needs_refusal_label_and_no_source(self):
        self.assertTrue(general_knowledge_ok(f"{REFUSAL}.\n\n{GENERAL_LABEL} It ranks data."))
        for text in (f"{REFUSAL}.", f"{GENERAL_LABEL} It ranks data.",
                     f"{REFUSAL}. It ranks data.", f"{REFUSAL}.\n\n{GENERAL_LABEL}",
                     f"{REFUSAL}.\n\n{GENERAL_LABEL} It ranks data [N, p. 1].",
                     f"{REFUSAL}.\n\n{GENERAL_LABEL} It ranks data [S1]."):
            self.assertFalse(general_knowledge_ok(text), text)


class UncitedClaimsTest(unittest.TestCase):
    def test_only_the_uncited_sentence_is_listed(self):
        text = ("The prior is multiplied by the likelihood [N, p. 1]. "
                "MAP is preferred when prior knowledge is available.")
        self.assertEqual(uncited_claims(text), ["MAP is preferred when prior knowledge is available."])

    def test_citation_after_the_full_stop_belongs_to_the_sentence(self):
        self.assertEqual(uncited_claims("The mean uses all of the values. [N, p. 1]"), [])

    def test_a_citing_introduction_covers_the_next_paragraph_only(self):
        text = ("From [N, p. 1]:\n\n$$a = b$$\n\nThe estimator is unbiased for every sample size.\n\n"
                "It is also the best one for small samples.")
        self.assertEqual(uncited_claims(text), ["It is also the best one for small samples."])

    def test_a_citing_introduction_covers_the_whole_list(self):
        items = "1. The data are normally distributed here.\n\n2. The errors are independent of each other."
        self.assertEqual(uncited_claims(f"The assumptions are [N, p. 1]:\n\n{items}"), [])
        self.assertEqual(len(uncited_claims(f"The assumptions are:\n\n{items}")), 2)

    def test_a_citation_on_an_indented_line_belongs_to_its_item(self):
        text = "1. The data are normally distributed here.\n   [S1] [N, p. 1]\n2. The errors are independent of each other."
        self.assertEqual(uncited_claims(text), ["2. The errors are independent of each other."])

    def test_a_formula_inside_a_sentence_does_not_split_it(self):
        text = "If the mean is unknown, then\n$$a = b$$\nis an unbiased estimator of the variance [N, p. 1]."
        self.assertEqual(uncited_claims(text), [])

    def test_a_list_right_after_a_line_of_text_is_split_into_items(self):
        text = "In summary:\n- MLE maximizes the likelihood of the data.\n- MAP adds a prior to the likelihood [N, p. 1]."
        self.assertEqual(uncited_claims(text), ["- MLE maximizes the likelihood of the data."])

    def test_headings_formulas_code_questions_and_general_part_are_ignored(self):
        text = ("# A heading that has many words in it\n\n$$x = \\text{one two three four five}$$\n\n"
                "```matlab\n% a comment that has many words\n```\n\n"
                "When would you want to use this one?\n\nIn summary\n\n"
                f"{GENERAL_LABEL} This sentence is general and has no citation.")
        self.assertEqual(uncited_claims(text), [])


class QuestionFileTest(unittest.TestCase):
    RECORDS = [{"source_file": "N.pdf", "page": 1}]

    def load(self, questions):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "q.json"
            path.write_text(json.dumps(questions), encoding="utf-8")
            return load_questions(path, self.RECORDS)

    def test_valid_file_loads(self):
        self.assertEqual(len(self.load([question("a"), question("b", "out_of_scope")])), 2)

    def test_mistakes_are_refused(self):
        no_gold = {**question("a"), "expected": []}
        gold_outside = {**question("a"), "kind": "out_of_scope"}
        for bad, message in (([question("a"), question("a")], "repeated id"),
                             ([question("a", pages=[99])], "not in the index"),
                             ([no_gold], "gold pages"), ([gold_outside], "gold pages"),
                             ([question("a", "other")], "kind")):
            with self.assertRaisesRegex(ValueError, message):
                self.load(bad)

    def test_heldout_must_not_repeat_a_tuning_question(self):
        tuning = [question("t", text="What is MAP?")]
        check_disjoint([question("h", text="What is MLE?")], tuning)
        with self.assertRaisesRegex(ValueError, "h1"):
            check_disjoint([question("h1", text="what is  map")], tuning)

    def test_similarity_is_to_the_closest_tuning_question(self):
        vectors = {"h": [1.0, 0.0], "a": [0.0, 1.0], "b": [0.6, 0.8]}
        scores = closest_similarity([question("h")], [question("a"), question("b")],
                                    lambda texts: np.array([vectors[t] for t in texts]))
        self.assertAlmostEqual(scores["h"], 0.6)

    def test_template_has_the_right_format(self):
        records = [{"source_file": "Lane - Degrees of Freedom.pdf", "page": p} for p in (1, 2, 3)]
        self.assertEqual(len(load_questions(ROOT / "eval" / "template.json", records)), 4)


class CacheTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir, self.calls = Path(tmp.name) / "cache", []

    def post(self, payload):
        self.calls.append(payload)
        return {"message": {"content": f"reply {len(self.calls)}"}, "done_reason": "stop"}

    def test_same_request_is_sent_once(self):
        cached = CachedPost(self.post, self.dir, "d1")
        llm = ollama_llm("m", post=cached)
        self.assertEqual(llm("s", "u")[0], "reply 1")
        self.assertFalse(cached.reused)
        self.assertEqual(llm("s", "u")[0], "reply 1")
        self.assertTrue(cached.reused)
        self.assertEqual(len(self.calls), 1)

    def test_any_change_makes_a_new_request(self):
        base = {"model": "m", "messages": ["q"], "options": {"temperature": 0, "seed": 0}}
        changed = [{**base, "model": "n"}, {**base, "messages": ["r"]},
                   {**base, "options": {"temperature": 1, "seed": 0}},
                   {**base, "options": {"temperature": 0, "seed": 1}}]
        cached = CachedPost(self.post, self.dir, "d1")
        for payload in [base, *changed]:
            cached(payload)
        CachedPost(self.post, self.dir, "d2")(base)
        self.assertEqual(len(self.calls), 6)

    def test_cut_off_reply_is_not_kept(self):
        cached = CachedPost(lambda p: {"done_reason": "length"}, self.dir, "d1")
        cached({"model": "m"})
        cached({"model": "m"})
        self.assertFalse(cached.reused)


if __name__ == "__main__":
    unittest.main()
