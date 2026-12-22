"""Score retrieval and answers on a file of questions with known gold pages.

Usage:
  python -I scripts/evaluate.py retrieval QUESTIONS_JSON [--chunks PATH] [--index DIR]
  python -I scripts/evaluate.py answers QUESTIONS_JSON --out ANSWERS_MD [--repeat ID ...]
                                [--chunks PATH] [--index DIR] [--cache DIR]
  Add `--tuning TUNING_JSON` to either one for a held-out file.

`retrieval` needs no LLM. `answers` runs the local model on the questions marked
"llm": true and writes the answers to ANSWERS_MD with a line for a manual verdict.
With `--tuning`, the questions must not repeat a tuning question, and only
totals are printed. The question format is shown in eval/template.json.
"""
import argparse
import hashlib
import json
import re
import sys
import urllib.request
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import answer  # noqa: E402
from embed_chunks import bge_encoder  # noqa: E402
from retrieve import is_expected, load_index, search  # noqa: E402

KS = (1, 3, 5)
KINDS = ("in_scope", "out_of_scope", "general_knowledge")
OLLAMA_TAGS_URL = "http://127.0.0.1:11434/api/tags"
# Shorter fragments ("In summary", "Where") are not claims.
MIN_CLAIM_WORDS = 5

LIST_ITEM = re.compile(r"(?:[-*+]|\d+[.)])\s+")
SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"“$*])")
# Stands for a removed display formula or code block, so the text around it stays whole.
FORMULA = "$formula$"
SOURCE_LABEL = re.compile(r"\[S\d+\]")
# The excerpt's label used in place of the file name: [S1, p. 24].
LABEL_CITATION = re.compile(r"\[S(\d+), p\. ?(\d+)\]")


# --- questions ---------------------------------------------------------------

def load_questions(path, records=None):
    """Questions from a JSON file, checked for the mistakes that would skew a score."""
    questions = json.loads(Path(path).read_text(encoding="utf-8"))
    pages = {(r["source_file"], r["page"]) for r in records} if records is not None else None
    seen = set()
    for q in questions:
        name = q.get("id")
        if not name or name in seen:
            raise ValueError(f"missing or repeated id: {name!r}")
        seen.add(name)
        if q.get("kind") not in KINDS:
            raise ValueError(f"{name}: kind must be one of {', '.join(KINDS)}")
        gold = gold_pages(q)
        if (q["kind"] == "in_scope") != bool(gold):
            raise ValueError(f"{name}: in-scope questions need gold pages and others must have none")
        if pages is not None and not gold <= pages:
            raise ValueError(f"{name}: a gold page is not in the index (check file name and page)")
    return questions


def gold_pages(question):
    return {(e["file"], p) for e in question.get("expected", []) for p in e["pages"]}


def normalized(text):
    return " ".join(re.findall(r"\w+", text.lower()))


def check_disjoint(heldout, tuning):
    """Refuse a held-out file that repeats a tuning question."""
    used = {normalized(q["question"]) for q in tuning}
    repeated = [q["id"] for q in heldout if normalized(q["question"]) in used]
    if repeated:
        raise ValueError("held-out questions repeat a tuning question: " + ", ".join(repeated))


def closest_similarity(heldout, tuning, encode):
    """{held-out id: cosine similarity to its nearest tuning question}, to spot rewordings."""
    a = np.asarray(encode([q["question"] for q in heldout]))
    b = np.asarray(encode([q["question"] for q in tuning]))
    return {q["id"]: float(row.max()) for q, row in zip(heldout, a @ b.T)}


# --- scores ------------------------------------------------------------------

def gold_rank(hits, question):
    """1-based position of the first result on a gold page, or None."""
    for rank, hit in enumerate(hits, 1):
        if is_expected(hit, question["expected"]):
            return rank
    return None


def label_places(result):
    """(file stem, page) for each citation that names a retrieved page by its excerpt label."""
    hits, places = result["hits"], []
    for label, page in LABEL_CITATION.findall(result["answer"]):
        if 1 <= int(label) <= len(hits):
            places += [p for p in answer.pages_of(hits[int(label) - 1]) if p[1] == int(page)]
    return places


def cites_gold(result, question, any_format=False):
    """True if at least one cited page is in the question's gold list.

    Only `[file, p. N]` counts, the format the prompt asks for. With
    `any_format`, a page cited by its excerpt label counts too, which separates
    a wrong source from a right source in the wrong format.
    """
    gold = {(Path(f).stem, p) for f, p in gold_pages(question)}
    places = result["cited"] + result["invalid_citations"]
    if any_format:
        places = places + label_places(result)
    return any(place in gold for place in places)


def course_part(text):
    """The answer without the refusal phrase and the labelled general-knowledge paragraph."""
    text = text.partition(answer.GENERAL_LABEL)[0].strip()
    return text[len(answer.REFUSAL):].lstrip(". ") if text.startswith(answer.REFUSAL) else text


def list_items(block):
    """A markdown list as one string per top-level item; indented lines stay with their item."""
    items = []
    for line in block.split("\n"):
        if LIST_ITEM.match(line) or not items:
            items.append(line)
        else:
            items[-1] += " " + line.strip()
    return items


def is_claim(text):
    words = re.sub(r"\$[^$]*\$|[*_`#]", " ", LIST_ITEM.sub("", text, count=1))
    return (len(re.findall(r"[A-Za-z]{2,}", words)) >= MIN_CLAIM_WORDS
            and not text.rstrip(" *").endswith(("?", ":")))


def split_blocks(text):
    """Paragraphs and lists; a list that directly follows a line of text is its own block."""
    lines, in_list = [], False
    for line in text.split("\n"):
        if LIST_ITEM.match(line):
            if not in_list:
                lines.append("")
            in_list = True
        elif not line.strip():
            in_list = False
        lines.append(line)
    blocks = [b.strip("\n") for b in re.split(r"\n\s*\n", "\n".join(lines))]
    return [b for b in blocks if b.strip() not in ("", FORMULA) and not b.lstrip().startswith("#")]


def claims(text):
    """(claim, has a citation) for each sentence and list item of the course part.

    The citation may also be in the line introducing the claim. A rule of thumb
    that points at text to read, not proof of an error: a sentence that only
    explains the cited one before it counts as uncited.
    """
    text = re.sub(r"```.*?```|\$\$.*?\$\$", lambda _: FORMULA, course_part(text), flags=re.S)
    found, introduced = [], False
    for block in split_blocks(text):
        is_list = bool(LIST_ITEM.match(block))
        units = list_items(block) if is_list else SENTENCE_END.split(" ".join(block.split()))
        found += [(u.strip(), introduced or bool(answer.CITATION.search(u)))
                  for u in units if is_claim(u)]
        last = units[-1].replace(FORMULA, "").rstrip(" *")
        if last.endswith(":"):
            introduced = bool(answer.CITATION.search(last))
        elif not is_list:
            # An introduction covers one paragraph, or every item of the list after it.
            introduced = False
    return found


def uncited_claims(text):
    return [claim for claim, cited in claims(text) if not cited]


def general_knowledge_ok(text):
    """Refusal phrase first, then the labelled paragraph, with no source cited in it."""
    _, label, general = text.partition(answer.GENERAL_LABEL)
    return bool(answer.is_refusal(text) and label and general.strip()
                and not answer.CITATION.search(general) and not SOURCE_LABEL.search(general))


def score_retrieval(questions, find):
    """Rank of the first gold page for every in-scope question; `find(question)` returns hits."""
    return {q["id"]: gold_rank(find(q["question"]), q)
            for q in questions if q["kind"] == "in_scope"}


def hit_counts(ranks):
    return {k: sum(r is not None and r <= k for r in ranks.values()) for k in KS}


def score_answer(question, result):
    """The automatic checks that apply to one answered question."""
    by_label = len(label_places(result))
    row = {"id": question["id"], "kind": question["kind"], "refusal": result["refusal"],
           "label_citations": by_label,
           "not_retrieved": len(result["invalid_citations"]) - by_label,
           "seconds": result["usage"]["seconds"]}
    if question["kind"] == "in_scope":
        row["gold_retrieved"] = gold_rank(result["hits"], question) is not None
        row["cites_gold"] = cites_gold(result, question)
        row["cites_gold_any_format"] = cites_gold(result, question, any_format=True)
        # A refusal further down still tells the student that the topic is missing.
        row["says_missing"] = answer.REFUSAL in result["answer"]
        row["claims"] = len(claims(result["answer"]))
        row["uncited"] = uncited_claims(result["answer"])
    elif question["kind"] == "general_knowledge":
        row["general_ok"] = general_knowledge_ok(result["answer"])
    return row


def summarize(rows):
    """{measure: (count, total)} over the scored answers; total 0 means not measured."""
    inside = [r for r in rows if r["kind"] == "in_scope"]
    found = [r for r in inside if r["gold_retrieved"]]
    outside = [r for r in rows if r["kind"] == "out_of_scope"]
    general = [r for r in rows if r["kind"] == "general_knowledge"]

    def count(group, key):
        return sum(bool(r[key]) for r in group), len(group)

    return {
        "cites a gold page, required format": count(inside, "cites_gold"),
        "cites a gold page, any format": count(inside, "cites_gold_any_format"),
        "cites a gold page, any format, when one was retrieved": count(found, "cites_gold_any_format"),
        "false refusals": count(inside, "refusal"),
        "false refusals, when a gold page was retrieved": count(found, "refusal"),
        "refusal phrase anywhere in an in-scope answer": count(inside, "says_missing"),
        "claims without a citation": (sum(len(r["uncited"]) for r in inside),
                                      sum(r["claims"] for r in inside)),
        "answers citing a page that was not retrieved": count(rows, "not_retrieved"),
        "out-of-scope refusals": count(outside, "refusal"),
        "general-knowledge paragraph correct": count(general, "general_ok"),
    }


# --- cached local model --------------------------------------------------------

class CachedPost:
    """Wraps `post(payload)` and keeps every reply on disk.

    The key covers the whole request (model, prompt, temperature, seed, limits)
    and the model's digest, so an answer is reused only if nothing changed.
    """

    def __init__(self, post, cache_dir, digest):
        self.post, self.dir, self.digest = post, Path(cache_dir), digest
        self.reused = False

    def path(self, payload):
        text = json.dumps([self.digest, payload], sort_keys=True, ensure_ascii=False)
        return self.dir / (hashlib.sha256(text.encode("utf-8")).hexdigest() + ".json")

    def __call__(self, payload):
        path = self.path(payload)
        self.reused = path.exists()
        if self.reused:
            return json.loads(path.read_text(encoding="utf-8"))
        reply = self.post(payload)
        # A cut-off reply is an error for the caller, so it must not be reused.
        if reply.get("done_reason") != "length":
            self.dir.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(reply, ensure_ascii=False), encoding="utf-8")
        return reply


def model_digest(model):
    """Digest of an installed Ollama model: it changes when a tag is updated."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(OLLAMA_TAGS_URL, timeout=10) as response:
            models = json.load(response)["models"]
    except OSError as e:
        raise answer.LLMError(f"Cannot reach Ollama ({e}); start the app or run: ollama serve") from e
    for m in models:
        if m["name"] == model:
            return m["digest"]
    raise answer.LLMError(f"Ollama has no model {model}; run: ollama pull {model}")


# --- output --------------------------------------------------------------------

def answer_section(question, result, row):
    """One answered question as markdown, with a line for the owner's verdict."""
    lines = [f"## {question['id']}: {question['question']}", "", result["answer"].strip(), "",
             "- Retrieved: " + "; ".join(
                 f"{answer.source_name(h)} p. {h['page']}" for h in result["hits"])]
    if question["kind"] == "in_scope":
        lines.append("- Gold: " + "; ".join(
            f"{Path(f).stem} p. {p}" for f, p in sorted(gold_pages(question))))
        lines.append(f"- Cites a gold page: {'yes' if row['cites_gold'] else 'no'}")
        lines += [f"- Possibly uncited: {c}" for c in row["uncited"]]
        lines.append("- Verdict (correct / partly correct / wrong): ")
    return "\n".join(lines) + "\n\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description="Score retrieval and answers.")
    parser.add_argument("command", choices=["retrieval", "answers"])
    parser.add_argument("questions")
    parser.add_argument("--tuning", help="tuning questions; marks QUESTIONS as held-out")
    parser.add_argument("--out", help="markdown file for the answers (answers only)")
    parser.add_argument("--repeat", nargs="+", default=[], metavar="ID",
                        help="question ids to generate again without the cache")
    parser.add_argument("--chunks", default="data/chunks.jsonl")
    parser.add_argument("--index", default="index")
    parser.add_argument("--cache", default="data/llm_cache")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    if args.command == "answers":
        if not args.out:
            parser.error("answers needs --out")
        if Path(args.out).exists():
            # It may hold verdicts written by hand.
            parser.error(f"{args.out} already exists; choose another name")

    records, matrix = load_index(args.chunks, args.index)
    questions = load_questions(args.questions, records)
    encode, _ = bge_encoder()
    print(f"questions file sha256: {hashlib.sha256(Path(args.questions).read_bytes()).hexdigest()[:12]}")
    if args.tuning:
        tuning = load_questions(args.tuning, records)
        check_disjoint(questions, tuning)
        for name, similarity in closest_similarity(questions, tuning, encode).items():
            print(f"{name}: similarity to the closest tuning question {similarity:.2f}")

    if args.command == "retrieval":
        ranks = score_retrieval(questions, lambda q: search(q, records, matrix, encode, max(KS)))
        if not args.tuning:
            for name, rank in ranks.items():
                print(f"{name}: " + (f"gold page at rank {rank}" if rank else f"no gold page in the top {max(KS)}"))
        for k, n in hit_counts(ranks).items():
            print(f"hit@{k}: {n} of {len(ranks)}")
        return

    asked = [q for q in questions if q.get("llm")]
    unknown = set(args.repeat) - {q["id"] for q in asked}
    if unknown:
        parser.error(f"--repeat: not marked for the LLM: {', '.join(sorted(unknown))}")
    try:
        post = CachedPost(answer.post_ollama, args.cache, model_digest(answer.OLLAMA_MODEL))
    except answer.LLMError as e:
        sys.exit(str(e))
    llm = answer.ollama_llm(post=post)
    rows, texts, failed = [], {}, 0
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    with open(args.out, "x", encoding="utf-8") as out:
        for q in asked:
            try:
                result = answer.answer_question(q["question"], records, matrix, encode, llm)
            except answer.LLMError as e:
                failed += 1
                print(f"{q['id']}: no answer ({e})", flush=True)
                continue
            if not post.reused:
                answer.log_usage(result["usage"])
            row = score_answer(q, result)
            rows.append(row)
            texts[q["id"]] = result["answer"]
            out.write(answer_section(q, result, row))
            out.flush()
            if not args.tuning:
                shown = {k: len(v) if k == "uncited" else v for k, v in row.items() if k not in ("id", "kind")}
                print(f"{q['id']} ({q['kind']}{', cached' if post.reused else ''}): {shown}", flush=True)
    for name, (n, total) in summarize(rows).items():
        if total:
            print(f"{name}: {n} of {total}")
    print(f"questions without an answer: {failed} of {len(asked)}")
    for q in asked:
        if q["id"] not in args.repeat or q["id"] not in texts:
            continue
        again = answer.answer_question(q["question"], records, matrix, encode, answer.ollama_llm())
        answer.log_usage(again["usage"])
        print(f"repeat of {q['id']} without the cache: "
              + ("identical" if again["answer"] == texts[q["id"]] else "DIFFERENT"), flush=True)


if __name__ == "__main__":
    main()
