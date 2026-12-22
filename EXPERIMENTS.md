# Experiments

Scores come from `scripts/evaluate.py` on private questions; only totals and question types are shown here. Each score is a count out of a small total, so one question changes it a lot.

## Run 1 (replaced by run 2 as the baseline)

- **Date:** 2026-12-21
- **Retrieval:** `BAAI/bge-small-en-v1.5` with its query prefix, one chunk per page (long pages split), k = 5
- **Answers:** `qwen3:4b-instruct` in Ollama 0.40.23 on a laptop CPU, temperature 0, seed 0, context 8192
- **Questions:** 18 in-scope (8 of them answered by the model), 4 near-miss out-of-scope, 1 general-knowledge; file sha256 `242e864264ed`. Claude drafted the gold pages and the owner accepted them.

| Measure | Result |
|---|---|
| hit@1 | 13 of 18 |
| hit@3 | 15 of 18 |
| hit@5 | 17 of 18 |
| Cites a gold page, in the required `[file, p. N]` format | 5 of 8 |
| Cites a gold page, also counting excerpt labels such as `[S1, p. N]` (added after seeing the results) | 7 of 8 |
| Claims without a citation | 74 of 114 |
| In-scope answers that start with the refusal phrase | 0 of 8 |
| Out-of-scope questions refused | 4 of 4 |
| Labelled general-knowledge paragraph when asked for | 0 of 1 |
| Correct answers (manual check) | not done yet |

Typical time per in-scope answer: 89 s (mean of 6). Two answers are left out because the laptop went into standby or changed power source during them. Tokens: 14,722 prompt, 6,335 output; no cost.

**Findings**

- The one retrieval miss is a question that describes a need without naming the method. The model then said that the course does not cover it, which is wrong. The refusal phrase came late in that answer, so the false-refusal score does not count it.
- Two answers cited the right pages by their excerpt label instead of the file name. All 11 such labels matched the retrieved page.
- **Answers are not yet reproducible.** Temperature 0 and a fixed seed were not enough: repeating one question gave different wording. Two runs right after loading the model were identical to each other, and a run with the model already loaded was not, so the result depends on what the server processed before.

## Baseline: run 2

- **Date:** 2026-12-21 (7 answers) and 2026-12-22 (6 answers and the repeat check), same questions and settings as run 1. Finished answers were kept in a cache between the two days.
- **One change:** Ollama unloads the model after every answer (`keep_alive: 0`)
- **Why it is the baseline:** the rule, fixed before the run was finished, was that run 2 replaces run 1 if both repeated questions give identical answers. Both did.

| Measure | Run 1 | Run 2 (baseline) |
|---|---|---|
| hit@1 / hit@3 / hit@5 (retrieval did not change) | 13 / 15 / 17 of 18 | same |
| Cites a gold page, in the required format | 5 of 8 | 4 of 8 |
| Cites a gold page, any format | 7 of 8 | 6 of 8 |
| Claims without a citation | 74 of 114 | 71 of 99 |
| In-scope answers that start with the refusal phrase | 0 of 8 | 0 of 8 |
| In-scope answers with the refusal phrase anywhere | 1 of 8 | 1 of 8 |
| Out-of-scope questions refused | 4 of 4 | 4 of 4 |
| Labelled general-knowledge paragraph when asked for | 0 of 1 | 0 of 1 |
| Repeated questions with an identical answer | not comparable | 2 of 2 |
| Correct answers (owner's manual check) | not done | 6 of 8, the other 2 partly correct |

Typical time per in-scope answer: 123 s (mean of 7; one answer is left out because the laptop went into standby during it). Refusals took 32 to 42 s. Tokens: 14,722 prompt, 6,500 output; no cost.

**Findings**

- **Answers were repeatable in this check.** Two questions were generated again without the cache, after other questions had run, and both answers were identical. This supports the explanation that a model that stays loaded carries state over between prompts. Two questions do not prove it for all of them.
- Three of the 8 in-scope answers are identical to run 1 and five are worded differently.
- Both citation scores are one answer lower than in run 1. With 8 questions this is too small to call a real difference.
- In any format, two answers do not cite a gold page. For one, retrieval did not find the page. For the other, the page was retrieved but the model cited a different one.
- In run 1, every answer after the first reused about 220 prompt tokens from the model's memory. In the first 7 answers of run 2, none did.
- Loading the model again costs 3 to 4 s per answer.
- **Two answers are only partly correct, although their statistics are right:**
  - One wrongly says that the course does not cover the topic. Its explanation, labelled as general knowledge, is right. This is the question where retrieval missed the page.
  - One gives the right formulas but cites the wrong document for them. The cited page was retrieved too, so the check that citations point to retrieved pages does not notice. The quoted text is on another retrieved page.

## Experiment 1: one source name per excerpt

- **Date:** 2026-12-22. The hypothesis and the rule were written before the run.
- **One change:** the excerpt header in the prompt goes from `[S1] [file, p. N]` to `[file, p. N]`. The rules, model, seed and retrieval stay the same.
- **Why:** the prompt asks the model to cite the header exactly, but the header holds two names. In the baseline, 5 of 8 in-scope answers copied both, 2 merged them into `[S1, p. N]`, which loses the file name, and 1 used the file and page alone.
- **Hypothesis:** the required format rises from 4 to 6 of 8, because the two merged answers already cite the right pages. Any format stays at 6 of 8: the other two answers fail for other reasons (a retrieval miss and a wrong document). Refusals stay at 4 of 4.
- **Keep if** the required format reaches at least 6 of 8, any format is at least 6 of 8, refusals are 4 of 4 and the manual check finds at least 6 correct answers. Otherwise revert.
- **Reported but not decisive:** claims without a citation, because the count can shift when bare `[S3]` labels disappear.

| Measure | Baseline | Experiment 1 | Needed |
|---|---|---|---|
| Cites a gold page, in the required format | 4 of 8 | 4 of 8 | at least 6 |
| Cites a gold page, any format | 6 of 8 | 4 of 8 | at least 6 |
| Out-of-scope questions refused | 4 of 4 | 4 of 4 | 4 |
| Answers citing a page that was not retrieved | 0 of 13 | 2 of 13 | |
| Claims without a citation | 71 of 99 | 75 of 97 | |
| In-scope answers that start with the refusal phrase | 0 of 8 | 0 of 8 | |
| Labelled general-knowledge paragraph when asked for | 0 of 1 | 0 of 1 | |

Retrieval did not change. Tokens: 14,501 prompt, 5,856 output; no cost.

**Decision: reverted.** Both citation scores miss the rule, so the manual check could not change the outcome and was not done.

**Findings**

- **The prediction was wrong.** It said 6 of 8 in the required format; the result was 4 of 8.
- The format problem itself was fixed: the two answers that had merged the names now cite the right page in the required format.
- Two other answers lost their gold citation, which the hypothesis did not foresee:
  - One quotes a formula and names a page of another document that was not retrieved. That is a real error.
  - One (`n1`) cites only a page outside the gold list that does contain the full derivation. The frozen gold list missed a valid page. It stays frozen; counting this answer as right would give 5 of 8, still below the rule.
- **Known limit of the gold lists:** they can miss valid pages, so a citation score can be lower than the real quality.
- Another answer names a page that was not retrieved for one of its quotes, although it also cites gold pages. The baseline had no such citations.
- A possible explanation, not tested: the short label helps the model keep track of which excerpt a statement came from.

## Experiment 2: the model cites a label, the code adds the source

- **Date:** 2026-12-22. The hypothesis and the rule were written before the run.
- **One change:** how sources are named. The excerpt header goes from `[S1] [file, p. N]` to `[S1]`, the citation rule in the prompt asks for that label only, and the code replaces each label with `[file, p. N]`. Model, seed and retrieval stay the same, and it is compared with the baseline.
- **Why:** in experiment 1, removing the label made the model name wrong pages. In run 1, all 11 labels merged with a page number matched the retrieved page.
- **Hypothesis:** the required format reaches 6 of 8, because the code writes the format. The question with the retrieval miss stays wrong, and the one that credits the wrong document may stay wrong too, because the code cannot correct a wrong label.
- **Keep if** a gold page is cited in the required format in at least 6 of 8 answers, out-of-scope refusals are 4 of 4, and no answer cites a page that was not retrieved (a label that does not exist counts as one). Otherwise revert.
- **Reported separately:** citations with a wrong label, found by reading each cited statement against the excerpt. The code cannot fix these.
- This is the last experiment with the language model.

| Measure | Baseline | Experiment 2 | Needed |
|---|---|---|---|
| Cites a gold page, in the required format | 4 of 8 | 6 of 8 | at least 6 |
| Out-of-scope questions refused | 4 of 4 | 4 of 4 | 4 |
| Answers citing a page that was not retrieved | 0 of 13 | 0 of 13 | 0 |
| Cites a gold page, any format | 6 of 8 | 6 of 8 | |
| Claims without a citation | 71 of 99 | 59 of 88 | |
| In-scope answers that start with the refusal phrase | 0 of 8 | 0 of 8 | |
| Labelled general-knowledge paragraph when asked for | 0 of 1 | 0 of 1 | |
| Correct answers (owner's manual check) | 6 of 8, the other 2 partly correct | 6 of 8, the other 2 partly correct | |

Retrieval did not change. Tokens: 13,488 prompt, 4,559 output; no cost.

**Decision: kept.** All three conditions are met, the first one with nothing to spare.

**Wrong labels: 0 of 42 citations.** Claude read every citation against the page it names; the owner has not checked this. The answer that credited the wrong document in the baseline now names the right pages, which the hypothesis did not expect. In one answer, two correct labels are attached to advice that goes further than the pages do, which the automatic checks do not notice.

**Findings**

- The two answers without a gold citation are the retrieval miss, which still wrongly says that the course does not cover the topic, and `n1`, which cites only valid pages that its frozen gold list lacks.
- The manual check found no improvement: 6 of 8 correct, as in the baseline. The two partly correct answers are the one with the retrieval miss and the one whose advice goes further than its cited pages.
- The total was predicted correctly, but not which answers would make it up.
- Part of the format score is now guaranteed by the code, so a higher score does not by itself mean that the model understands its sources better.
- This is one run on 8 in-scope questions, so a difference of two answers is weak evidence.

**Reproducibility check**

- All 13 questions were answered again the same day with an empty cache and the same settings: 13 of 13 answers are identical word for word, so every score is the same. Tokens: 13,488 prompt, 4,559 output; no cost.
- With the 2 of 2 repeats in the baseline, this is good evidence that unloading the model after every answer makes answers repeatable on this laptop. It was not tested on another computer or another Ollama version.
- Repeatable does not mean more accurate: a second identical run adds no evidence about the quality of the answers.

## Held-out test of the final configuration

- **Date:** 2026-12-22, run once, on the configuration kept in experiment 2. Nothing is changed because of the result.
- **Questions:** 5 written by the owner alone (4 in-scope, 1 out-of-scope); file sha256 `27b44febfaf9`. Claude saw only the totals below, not the questions or the answers.
- **Overlap:** no question repeats a tuning question. The similarity to the closest tuning question is 0.56 to 0.63 for four of them and 0.79 for one.

| Measure | Tuning | Held-out |
|---|---|---|
| hit@1 | 13 of 18 | 1 of 4 |
| hit@3 | 15 of 18 | 3 of 4 |
| hit@5 | 17 of 18 | 3 of 4 |
| Cites a gold page, in the required format | 6 of 8 | 3 of 4 |
| Cites a gold page, when one was retrieved | 6 of 7 | 3 of 3 |
| Out-of-scope questions refused | 4 of 4 | 1 of 1 |
| Answers citing a page that was not retrieved | 0 of 13 | 0 of 5 |
| In-scope answers that start with the refusal phrase | 0 of 8 | 1 of 4 |
| Claims without a citation | 59 of 88 | 13 of 18 |
| Correct answers (owner's manual check) | 6 of 8, the other 2 partly correct | 3 of 4, the other 1 wrong |

Tokens: 5,242 prompt, 756 output; no cost.

**Findings**

- Whenever a gold page was retrieved, the answer cited one and did not start with a refusal.
- The one in-scope refusal is the question whose gold page was not retrieved. In both sets, a retrieval miss led the model to say that the course does not cover a topic that it does cover. Better retrieval is therefore the most useful next improvement.
- The right page came first less often than on the tuning questions (1 of 4 against 13 of 18). With 4 questions, this is too little to measure how large the difference really is.
