# PLAN

Private biostatistics tutor chatbot built with RAG. The goal is that the owner understands every part.

## How to read this plan

- **Time box:** active working time for the owner and Claude together, in minutes, not counting waiting for each other's OK. Step 0 took about 1 h; Steps 1–8 are budgeted at 3 h, so the whole project is about 4 h. The owner agreed to these time boxes; changing them needs the owner's OK.
- **Over-run rule:** if a step passes 150% of its time box, stop and cut scope using the "Cut" line of that step. Do not extend the box silently.
- **Done when:** measurable conditions. A step is not done without evidence from a command that can be re-run.
- **Status values:** `todo`, `in progress`, `awaiting OK`, `done`.
- After every step: tests, a ~10-line report, PLAN.md status update, a line in `AI_notes.md`, a commit and push after approval, then stop.

| Step | Time box | Status |
|------|----------|--------|
| 0. Rules, plan, scaffolding | about 60 min (spent) | done |
| 1. Understand the input | 15 min | done |
| 2. Choose the stack | 10 min | done |
| 3. Ingestion | 40 min + 40 min page transcription (approved extension) | done |
| 4. Retrieval | 20 min | done |
| 5. Answering | 20 min | done |
| 6. Evaluation | 30 min | done |
| 7. Improve | 25 min | done |
| 8. Interface, README, AI_USAGE.md | 20 min | todo |
| **Steps 1–8** | **180 min (3 h)** | |
| **Whole project** | **about 4 h** | |

---

## Step 0 — Rules, plan, scaffolding

- **Goal:** working rules and a plan agreed before any code; a repo that cannot leak course material.
- **We do together:** the rules and the plan (done); you run the git commands.
- **How we test:** privacy hooks block a forced `git add` of a PDF, `.pptx`, `data/`, `index/`, `eval/private/` and `.env` (8 scripted checks passed in a scratch repo; one real check in this repo after the first commit).
- **Done when:** `CLAUDE.md` and `PLAN.md` approved; `.gitignore` (the five listed patterns plus `~$*`, `*.docx`, `.venv/`, `__pycache__/`, `.pytest_cache/`), `README.md` skeleton, `.githooks/`, `scripts/check_no_private_data.sh` and `AI_notes.md` pushed to `marva-granot/biostat-tutor-rag`; the real hook check printed `BLOCKED`.
- **Cut:** none; this step is small.

## Step 1 — Understand the input

- **Goal:** know exactly what is in the 14 PDFs and which pages will cause trouble, before choosing tools.
- **We do together:** the inspection script and a list of the 3–5 topics you expect to ask about most, so we can check coverage by eye. The unzip goes to `data/raw/` only.
- **How we test:** a script prints one table per file: pages, words, characters per page, share of characters that are doubled math glyphs, and the pages with almost no text. The claims in the project brief (text layer present, "01 Introduction.pdf" nearly empty, Tirgul 4 mostly images, 316 pages, ~17k words) are checked against the script output, not assumed.
- **Done when:** the table covers all 14 files; every claim from the brief is marked confirmed or corrected with the number; at least 5 sample pages (including 2 formula-heavy and 1 near-empty) were shown to you; a list of problem pages with a cause for each exists in `data/` (local only).
- **Cut:** report on a subset of 6 files, then extend only if the numbers surprise us.

## Step 2 — Choose the stack together

- **Goal:** a decision on embeddings, vector database, PDF library and LLM API, with costs, made by you.
- **We do together:** the comparison and the decision, with a one-paragraph reason for each choice, for the README. You choose.
- **How we test:** each option is checked against current official docs (linked), installs cleanly in a fresh virtual environment, and a 3-line smoke script runs (embed two sentences, compare them). Cost estimates use the real token and page counts from Step 1 and current published prices (linked).
- **Done when:** 2–3 options per component are presented in one comparison table with a cost estimate and a source link per number; you chose one option per component; the choice and the dependency list (versions pinned) are written down; each chosen dependency passed the smoke script.
- **Cut:** fix the vector DB and PDF library to the simplest option and compare only embeddings and the LLM.

## Step 3 — Ingestion

- **Goal:** turn the PDFs into chunks with file name and page, embeddings, and a stored vector index, with the formula problem handled.
- **We do together:** the chunking function and the metadata schema. Before writing, Claude explains the split rule, size and overlap, and the PDF reader, embedding and storage calls; you approve those choices.
- **How we test:** unit tests on a small open-licensed PDF in `sample_docs/` (source and license linked): every chunk has file name and page, no chunk is empty, chunk ids are stable between runs, the embedding cache is hit on a second run (no re-embedding). On the course PDFs, a local-only check prints page coverage. For formulas: at least two approaches are compared on about 5 formula-heavy pages with before/after text shown to you.
- **Done when:** the formula approach is chosen by you; all pages except an explicit exclusion list are covered by at least one chunk (the exclusion list starts with the exam-image pages Tirgul 4 p14–22 and any Hebrew-only content, which are skipped and documented as a known limitation in the README); the unit tests pass; running ingestion twice gives identical chunk ids and the second run makes 0 embedding calls; index files exist only under `index/` and `data/` (ignored by git); a git status check shows nothing derived staged.
- **Cut:** skip the second formula approach if the first already gives readable text on 4 of the 5 pages, and note the remainder as a known limitation.
- **Deviation (approved):** every page is transcribed from its image (316 pages), which does not fit the 40-minute box; a pilot on one 24-page file took about 3 minutes, and the box was extended by 40 minutes for transcription.
- **Formula approach (chosen):** page-image transcription to Markdown with LaTeX. Compared with the pypdf text layer on 5 formula-heavy pages (Tirgul 5 p7, 04 MLE p19, Tirgul 4 p13, Tirgul 3 p17, 06 ANOVA p18): the text layer gave readable formulas on 0 of 5 (1 partly), the transcription on 5 of 5, so the second approach was not pursued further.
- **Deviations (approved):**
  - The exclusion list is empty: the exam screenshots (Tirgul 4) are transcribed, and no page is Hebrew-only, so all 316 pages have at least one chunk. Hebrew text inside pages is replaced by a marker.
  - Chunks start with `<Kind>: <PDF name>`, where the kind (`Lecture`, `Recitation`, `Document`) comes from the PDF's folder, so recitations are not labelled as lectures.
  - Unit tests use transcriptions of a 3-page public-domain extract; `.gitignore` and the privacy hook allow PDFs directly inside `sample_docs/` only.
  - `index/chunk_ids.json` stores the chunk id of each index row, so a stale index can be detected.
  - Skipped by the owner's decision: a script that renders PDF pages to images (the course page images were rendered once with one-off commands), and a re-runnable page-coverage check against the PDF page counts (checked once by hand: 316 of 316 pages covered).
- **Result:** 351 chunks from 316 pages (20 pages split, largest chunk 403 of 512 tokens); a first embedding run sent 345 texts (59,398 tokens, local model, no cost), a second run sent 0 and produced a byte-identical index; 32 unit tests pass.

## Step 4 — Retrieval

- **Goal:** a function that takes a question and returns the top 3–5 chunks, verified by hand before any LLM is added.
- **We do together:** the retrieval function (embed the question, search, return chunks with file, page and score) and the ~10 test questions.
- **How we test:** unit tests with a tiny fixed index (known best chunk for a given query; `k` is respected; results are sorted by score). Hand check: for each of ~10 questions, the top 5 chunks are printed with file, page and score, and you judge each as relevant or not.
- **Done when:** unit tests pass; the hand-check table (question, top-5 pages, relevant yes/no) is complete; and a threshold you agree on is met — proposal: at least 7 of 10 questions have a relevant chunk in the top 5. If not, we list the failures and their likely causes, and stop for your decision.
- **Cut:** use 6 questions instead of 10.
- **Decisions (approved):** questions get bge's query prefix `Represent this sentence for searching relevant passages: ` (model card: https://huggingface.co/BAAI/bge-small-en-v1.5); each result is one page, so pieces of a split page and slides repeated word for word take one slot; questions were drafted by Claude and kept by the owner, 12 instead of ~10.
- **Result:** 12 of 12 questions have a relevant page in the top 5 (owner's judgment: all results relevant; threshold 7 of 10). The question-level table is private, in `eval/private/retrieval_check_results.md`, because eval questions stay out of git. 42 unit tests pass.
- **Candidate experiments for Step 7:** (1) chunks that are mostly a formula rank below prose chunks (on the sample, the $s^2$ formula page ranked 5th of 5 for a question asking for that formula); (2) a question that never names the method (post-hoc tests after ANOVA) retrieved general ANOVA pages but no page of the post-hoc lecture; (3) code-listing pages (`.m` files) take top slots for some questions.

## Step 5 — Answering

- **Goal:** a teacher-style answer built only from the retrieved chunks, with file and page citations, and a fixed refusal when the answer is not there.
- **We do together:** the system prompt and the rule for what counts as "not in the course material". Claude explains how the prompt, chunks and question are put together first.
- **How we test:** tests with a stubbed LLM check prompt assembly (chunks and question present, sources labelled). Live checks with a small set of in-scope and out-of-scope questions check three things: citations point to chunks that were actually retrieved; the out-of-scope answer starts with "This isn't in the course material"; any general-knowledge part is labelled as not from the material. The estimated API cost is shown before the first paid call and token use is logged.
- **Done when:** stubbed tests pass; on the live check set, 100% of cited file/page pairs exist in the retrieved chunks, and every out-of-scope question triggers the exact phrase; cost estimate and actual token use are in the report.
- **Cut:** drop the "general knowledge, labelled" branch and only refuse.
- **Deviation (approved):** a local Ollama backend was added next to Gemini and is the default, because Gemini's free tier may use submitted text to improve Google's products (https://aistudio.google.com/docs/terms). Gemini has not been called.
- **Model (chosen by the owner):** `qwen3:4b-instruct`, after comparing three local models on one in-scope and one out-of-scope question about the public-domain sample. `qwen3:4b` took about 270 s per answer because it always thinks first; `gemma3:4b` took 73 s but explained degrees of freedom wrongly and did not refuse; `qwen3:4b-instruct` took 86 s, refused correctly and was mostly correct.
- **Result:** 65 unit tests pass. Live check on the course index (3 in-scope, 2 out-of-scope questions): 12 of 12 citations point to retrieved pages, 2 of 2 out-of-scope questions got the exact refusal phrase, no in-scope question was refused. In-scope answers took 48–131 s (mean 88 s), refusals 9–29 s; 4,886 prompt and 1,348 output tokens, no cost. The answers are private, in `eval/private/step5_live_check.md`.
- **Not tested live:** the labelled general-knowledge paragraph, which this model did not write in any run.

## Step 6 — Evaluation

- **Goal:** numbers that say how good retrieval and answering are, on questions you wrote.
- **We do together:** the 15–20 tuning questions with the correct file and page, and the 3–4 out-of-scope questions, kept in `eval/private/`. **You write alone:** a held-out set of 4–5 more questions (including 1 out-of-scope) in `eval/private/heldout/`; Claude does not see them. Claude builds the runner and the format template.
- **How we test:** the runner prints only aggregate numbers for the held-out set. It computes hit@k (k = 1, 3, 5), citation correctness (cited file and page match the expected page or a page that contains the answer) and out-of-scope behaviour (exact refusal phrase). The runner is itself tested on a 3-question fake set with known expected scores.
- **Done when:** runner tests pass; the metrics for all three measures are computed on the tuning set and saved as the baseline (with date, parameters and seed) in `EXPERIMENTS.md`; `eval/template.json` (format only, no real questions) is committed; no real question is in git; the held-out set exists and is not used for any tuning.
- **Manual check:** valid citations do not prove a correct answer, so the owner also checks answer correctness by hand on a few questions.
- **Cut:** 12 tuning questions instead of 15–20, 2 out-of-scope instead of 3–4, and 3 held-out questions instead of 4–5.
- **Decisions (approved):**
  - Retrieval metrics run without the LLM on all 18 in-scope tuning questions. The slow LLM runs cover 8 of them (formula, post-hoc and code pages, one uncited-claims case, one ordinary question), 4 near-miss out-of-scope questions (statistics topics the material does not teach) and 1 general-knowledge question. The questions were fixed before any baseline result.
  - An answer's citation is correct if at least one cited page is in the question's gold page list. Claude drafted the gold pages; the owner checks and corrects them before the baseline, and they are then frozen.
  - Also measured: false refusals, the share of claims without a citation, and the labelled general-knowledge paragraph.
  - Citation correctness has two scores: the required `[file, p. N]` format, and any format that identifies a gold page. A second refusal score counts the refusal phrase anywhere in an in-scope answer. Both were added after seeing run 1.
  - Temperature and seed are 0, and the model is unloaded after every answer. Answers are cached by a hash of the whole request and the model's digest.
  - The runner refuses a held-out question that repeats a tuning question, and shows how similar each one is to its closest tuning question.
- **Status:** the runner and its tests are written (89 tests pass) and the owner accepted the gold pages. Run 2, with the model unloaded after every answer, is complete and is the baseline in `EXPERIMENTS.md`; both repeated questions gave identical answers. The owner marked 6 of 8 in-scope answers correct and 2 partly correct; the reasons are in `EXPERIMENTS.md`. The held-out set (4 in-scope, 1 out-of-scope) exists, passes the format check and repeats no tuning question; it has not been run.

## Step 7 — Improve

- **Goal:** find out which changes help, one at a time, with evidence.
- **We do together:** the hypothesis for each experiment, written before it is run, and the conclusion afterwards.
- **How we test:** each experiment changes exactly one parameter (for example chunk size, k, hybrid search, reranking) with the seed fixed, re-runs the same evaluation and records before/after numbers. Nothing is tuned on hidden test data.
- **Done when:** the held-out set is run once, on the final configuration only, and its numbers are logged next to the tuning-set numbers; at least 2 experiments are logged in `EXPERIMENTS.md` with parameter, hypothesis, before/after for each metric and a keep-or-revert decision; the final configuration reproduces its logged numbers on a re-run.
- **Cut:** stop at 1 experiment, the one with the largest expected effect (for example k or chunk size).
- **Status:** two experiments are in `EXPERIMENTS.md`: one source name per excerpt (reverted), and citing by label with the source added by the code (kept). The owner decided to run no more experiments with the language model. A full re-run with an empty cache gave 13 of 13 identical answers, so the numbers are reproduced. The owner's manual check of the kept configuration gave 6 of 8 correct and 2 partly correct. The held-out set was run once and its numbers are next to the tuning numbers. The owner marked 3 of 4 in-scope held-out answers correct and 1 wrong.

## Step 8 — Interface, README, AI_USAGE.md

- **Goal:** something a recruiter can run on open material, and an honest write-up.
- **We do together:** the README's "lessons learned" and the final text of `AI_USAGE.md`. The `AI_USAGE.md` part starts only after you give clear instructions, and is built from `AI_notes.md`.
- **How we test:** a CLI or Streamlit app (your choice) is run from a fresh clone and a fresh virtual environment on `sample_docs/` following only the README. A scripted check scans the repository for PDFs, derived data and course-specific text.
- **Done when:** the README has architecture, how to run on `sample_docs/`, results and lessons learned, and a note that the course material is private; the fresh-clone run works with the commands in the README; the leak scan finds nothing; `AI_USAGE.md` is written from `AI_notes.md` after your instructions. Optional: a baseline that puts the whole corpus into one prompt, if the time box allows.
- **Cut:** CLI instead of Streamlit; skip the optional baseline.

---

## Open decisions

- ~~Where `sample_docs/` material comes from.~~ Decided in Step 3: pages 330–332 of Lane, *Online Statistics Education* (public domain); see `sample_docs/SOURCE.md`.
