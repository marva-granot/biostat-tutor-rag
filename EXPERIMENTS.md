# Experiments

Scores come from `scripts/evaluate.py` on private questions; only totals and question types are shown here. Each score is a count out of a small total, so one question changes it a lot.

## Baseline, run 1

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

## Baseline, run 2 (incomplete)

- **Date:** 2026-12-21, same questions and settings as run 1
- **One change:** Ollama unloads the model after every answer (`keep_alive: 0`)
- **Stopped early:** 7 of 13 questions were answered, all in-scope. The laptop went into standby during the 7th, the 8th timed out, and the run was then stopped because memory was low. The out-of-scope and general-knowledge questions and the repeat check did not run.

| Measure (7 in-scope answers) | Result |
|---|---|
| Cites a gold page, in the required format | 4 of 7 |
| Cites a gold page, any format | 6 of 7 |
| Starts with the refusal phrase | 0 of 7 |
| Contains the refusal phrase anywhere | 1 of 7 |
| Claims without a citation | 59 of 83 |

**Findings**

- In run 1, every answer after the first reused about 220 prompt tokens from the model's memory. In run 2 no answer reused any.
- Three of the 7 answers are identical to run 1 and four are worded differently. The first question started from a freshly loaded model in both runs, and its answer is identical.
- This fits the explanation that the reused state changes the answers, but it does not prove that the fix works. The repeat check still has to run.
- Loading the model again costs 3 to 4 s per answer.
