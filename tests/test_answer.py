import json
import os
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import answer  # noqa: E402
from answer import (  # noqa: E402
    GENERAL_LABEL,
    REFUSAL,
    LLMError,
    answer_question,
    build_prompt,
    check_citations,
    is_refusal,
    load_env,
    log_usage,
    make_llm,
    name_sources,
    ollama_llm,
    post_ollama,
)
from test_retrieve import KeywordEncoder, record  # noqa: E402

HITS = [
    {"source_file": "04 MLE.pdf", "page": 16, "score": 0.8,
     "text": "Lecture: 04 MLE\n\n# MAP\n\nThe MAP estimator adds a prior.", "also": []},
    {"source_file": "Tirgul 2.pdf", "page": 16, "score": 0.7,
     "text": "Recitation: Tirgul 2\n\n# Types of experiments",
     "also": [{"source_file": "Tirgul 2.pdf", "page": 18}]},
]


class StubLLM:
    """Records the prompt it receives and returns a fixed reply."""

    def __init__(self, reply):
        self.reply, self.calls = reply, []

    def __call__(self, system, user):
        self.calls.append((system, user))
        return self.reply, {"model": "stub", "prompt_tokens": 1, "output_tokens": 1,
                            "thinking_tokens": 0}


class BuildPromptTest(unittest.TestCase):
    def setUp(self):
        self.system, self.user = build_prompt("What is MAP?", HITS)

    def test_question_and_every_excerpt_are_in_the_message(self):
        self.assertIn("Question: What is MAP?", self.user)
        self.assertIn("The MAP estimator adds a prior.", self.user)
        self.assertIn("# Types of experiments", self.user)

    def test_sources_have_only_a_label(self):
        self.assertIn("\n\n[S1]\n# MAP", self.user)
        self.assertIn("\n\n[S2]\n# Types of experiments", self.user)
        self.assertNotIn("04 MLE", self.user)
        self.assertNotIn("p. 16", self.user)

    def test_kind_prefix_is_not_repeated_in_the_excerpt(self):
        self.assertNotIn("Lecture: 04 MLE", self.user)

    def test_system_prompt_holds_the_fixed_phrases(self):
        self.assertIn(f'"{REFUSAL}."', self.system)
        self.assertIn(GENERAL_LABEL, self.system)

    def test_no_hits_still_gives_a_prompt(self):
        _, user = build_prompt("q", [])
        self.assertIn("(no excerpts were found)", user)


class NameSourcesTest(unittest.TestCase):
    def test_labels_become_file_and_page(self):
        text, unknown = name_sources("A prior is added [S1]. Designs vary [S2].", HITS)
        self.assertEqual(text, "A prior is added [04 MLE, p. 16]. Designs vary [Tirgul 2, p. 16].")
        self.assertEqual(unknown, [])

    def test_several_labels_in_one_bracket_become_one_bracket_each(self):
        text, _ = name_sources("Both say so [S1, S2].", HITS)
        self.assertEqual(text, "Both say so [04 MLE, p. 16] [Tirgul 2, p. 16].")

    def test_a_label_without_an_excerpt_stays_and_is_reported(self):
        self.assertEqual(name_sources("See [S3] and [S0].", HITS), ("See [S3] and [S0].", ["S3", "S0"]))


class CitationTest(unittest.TestCase):
    def test_retrieved_and_merged_pages_are_valid(self):
        answer = "A prior is added [04 MLE, p. 16]. Designs vary [Tirgul 2, p. 18]."
        valid, invalid = check_citations(answer, HITS)
        self.assertEqual(valid, [("04 MLE", 16), ("Tirgul 2", 18)])
        self.assertEqual(invalid, [])

    def test_page_that_was_not_retrieved_is_invalid(self):
        _, invalid = check_citations("See [04 MLE, p. 17] and [Other, p. 16].", HITS)
        self.assertEqual(invalid, [("04 MLE", 17), ("Other", 16)])

    def test_refusal_is_detected_only_at_the_start(self):
        self.assertTrue(is_refusal(f"{REFUSAL}. But in general..."))
        self.assertFalse(is_refusal(f"Here is the answer. {REFUSAL}."))


class AnswerQuestionTest(unittest.TestCase):
    def test_pipeline_passes_retrieved_pages_to_the_llm_and_checks_citations(self):
        texts = ["bootstrap bootstrap resampling", "anova anova groups", "mean of a sample"]
        records = [record(i + 1, f"Lecture: N\n\n{t}") for i, t in enumerate(texts)]
        matrix = KeywordEncoder()([r["text"] for r in records])
        llm = StubLLM("Resampling is used [S1]. Not here [S9], nor here [N, p. 9].")
        result = answer_question("bootstrap", records, matrix, KeywordEncoder(), llm, k=2)
        system, user = llm.calls[0]
        self.assertIn("bootstrap bootstrap resampling", user)
        self.assertIn("\n\n[S1]\nbootstrap", user)
        self.assertIn("Resampling is used [N, p. 1].", result["answer"])
        self.assertEqual(result["cited"], [("N", 1)])
        self.assertEqual(result["invalid_citations"], [("N", 9), ("S9", None)])
        self.assertFalse(result["refusal"])

    def test_refusal_reply_is_flagged(self):
        records = [record(1, "Lecture: N\n\nmean")]
        matrix = KeywordEncoder()([records[0]["text"]])
        llm = StubLLM(f"{REFUSAL}.")
        result = answer_question("cooking", records, matrix, KeywordEncoder(), llm)
        self.assertTrue(result["refusal"])


class FakeOllama:
    """Stands in for the HTTP call: records the request and returns a fixed reply."""

    def __init__(self, content="ok", **extra):
        self.payloads = []
        self.reply = {"message": {"role": "assistant", "content": content},
                      "done_reason": "stop", "prompt_eval_count": 120, "eval_count": 30,
                      "total_duration": 2_500_000_000, **extra}

    def __call__(self, payload):
        self.payloads.append(payload)
        return self.reply


class OllamaTest(unittest.TestCase):
    def test_request_has_model_messages_and_options(self):
        fake = FakeOllama()
        ollama_llm("some-model", post=fake)("the rules", "the question")
        payload = fake.payloads[0]
        self.assertEqual(payload["model"], "some-model")
        self.assertEqual(payload["messages"], [
            {"role": "system", "content": "the rules"},
            {"role": "user", "content": "the question"}])
        self.assertIs(payload["stream"], False)
        self.assertIs(payload["think"], False)
        self.assertEqual(payload["keep_alive"], 0)
        self.assertEqual(payload["options"], {
            "num_ctx": answer.OLLAMA_NUM_CTX, "num_predict": answer.MAX_OUTPUT_TOKENS,
            "temperature": 0, "seed": 0})

    def test_reply_becomes_text_and_usage_without_the_thinking(self):
        fake = FakeOllama(message={"content": "The mean.", "thinking": "Let me see"})
        text, usage = ollama_llm("m", post=fake)("s", "u")
        self.assertEqual(text, "The mean.")
        self.assertEqual(usage, {"provider": "ollama", "model": "m", "prompt_tokens": 120,
                                 "output_tokens": 30, "thinking_tokens": None, "seconds": 2.5})

    def test_thinking_inside_the_content_is_removed(self):
        fake = FakeOllama(f"Maybe [N, p. 9]?\n</think>\n\n{REFUSAL}.")
        text, _ = ollama_llm(post=fake)("s", "u")
        self.assertEqual(text, f"{REFUSAL}.")
        self.assertTrue(is_refusal(text))

    def test_pipeline_works_with_the_ollama_backend(self):
        records = [record(1, "Lecture: N\n\nbootstrap resampling")]
        matrix = KeywordEncoder()([records[0]["text"]])
        fake = FakeOllama("Resample [N, p. 1], not [N, p. 9].")
        result = answer_question("bootstrap", records, matrix, KeywordEncoder(),
                                 ollama_llm(post=fake))
        self.assertIn("bootstrap resampling", fake.payloads[0]["messages"][1]["content"])
        self.assertEqual(result["cited"], [("N", 1)])
        self.assertEqual(result["invalid_citations"], [("N", 9)])

    def test_cut_off_answer_is_an_error(self):
        with self.assertRaisesRegex(LLMError, "cut off"):
            ollama_llm(post=FakeOllama(done_reason="length"))("s", "u")

    def test_cloud_models_are_refused(self):
        for name in ("big:cloud", "big:120b-cloud"):
            with self.assertRaisesRegex(LLMError, "cloud"):
                ollama_llm(name, post=FakeOllama())

    def post_with_error(self, error):
        with mock.patch("urllib.request.OpenerDirector.open", side_effect=error):
            post_ollama({"model": "m"})

    def test_missing_model_error_says_how_to_pull_it(self):
        error = urllib.error.HTTPError(answer.OLLAMA_URL, 404, "Not Found", {}, None)
        with self.assertRaisesRegex(LLMError, "ollama pull m"):
            self.post_with_error(error)

    def test_server_down_error_says_how_to_start_it(self):
        with self.assertRaisesRegex(LLMError, "ollama serve"):
            self.post_with_error(urllib.error.URLError("refused"))


class MakeLLMTest(unittest.TestCase):
    def setUp(self):
        self.backends = {name: mock.Mock(return_value=name) for name in answer.PROVIDERS}
        patcher = mock.patch.dict(answer.PROVIDERS, self.backends)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_default_provider_is_local(self):
        self.assertEqual(make_llm(), "ollama")
        self.backends["gemini"].assert_not_called()

    def test_provider_and_model_are_passed_on(self):
        self.assertEqual(make_llm("gemini", "x"), "gemini")
        self.backends["gemini"].assert_called_once_with("x")

    def test_unknown_provider_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "unknown provider"):
            make_llm("other")


class EnvAndLogTest(unittest.TestCase):
    def test_env_file_fills_missing_values_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = Path(tmp) / ".env"
            env.write_text("# comment\nRAG_TEST_A='from file'\nRAG_TEST_B=file\n", encoding="utf-8")
            os.environ["RAG_TEST_B"] = "already set"
            try:
                load_env(env)
                self.assertEqual(os.environ["RAG_TEST_A"], "from file")
                self.assertEqual(os.environ["RAG_TEST_B"], "already set")
            finally:
                os.environ.pop("RAG_TEST_A", None)
                os.environ.pop("RAG_TEST_B", None)

    def test_usage_is_appended_as_json_lines(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "usage.jsonl"
            log_usage({"model": "m", "prompt_tokens": 3}, log)
            log_usage({"model": "m", "prompt_tokens": 4}, log)
            rows = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([r["prompt_tokens"] for r in rows], [3, 4])
        self.assertTrue(all("time" in r for r in rows))


if __name__ == "__main__":
    unittest.main()
