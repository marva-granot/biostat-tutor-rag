"""Answer a question as a tutor, using only the retrieved course pages, with citations.

Usage:  python -I scripts/answer.py "QUESTION" [--provider ollama|gemini] [--model NAME]
                                  [-k 5] [--chunks PATH] [--index DIR]

The default provider, Ollama, runs on this machine. `--provider gemini` sends the
retrieved excerpts to Google and needs GEMINI_API_KEY (from the environment or
`.env`). Every call appends its token counts to data/usage.jsonl. The model cites excerpts by
label, such as `[S1]`, and the code replaces each label with `[file, p. N]`. The answer is
checked: each citation must point to one of the retrieved pages.
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from embed_chunks import bge_encoder  # noqa: E402
from retrieve import DEFAULT_K, load_index, search  # noqa: E402

# Local by default, so excerpts leave this machine only on an explicit choice.
DEFAULT_PROVIDER = "ollama"
GEMINI_MODEL = "gemini-3.5-flash-lite"
THINKING_LEVEL = "LOW"
# Covers thinking tokens too: both providers count them as output.
MAX_OUTPUT_TOKENS = 4096

OLLAMA_MODEL = "qwen3:4b-instruct"
# Fixed to the loopback address so that excerpts cannot be sent to another host.
OLLAMA_URL = "http://127.0.0.1:11434/api/chat"
# Prompt and answer share this window. Ollama's 4096 default is too small for
# five long pages plus MAX_OUTPUT_TOKENS.
OLLAMA_NUM_CTX = 8192
# Always the most likely next token, with a fixed seed, so reruns are comparable.
OLLAMA_TEMPERATURE = 0
OLLAMA_SEED = 0
# Generation on a CPU can take minutes, and the reply arrives only when complete.
OLLAMA_TIMEOUT_S = 1800

USAGE_LOG = Path("data/usage.jsonl")

REFUSAL = "This isn't in the course material"
GENERAL_LABEL = "General knowledge (not from the course material):"

SYSTEM_PROMPT = f"""You are a patient biostatistics tutor for a university course.
Answer the student's question using only the course excerpts in the message.

Rules:
1. Teach: explain step by step, define symbols, and write formulas in LaTeX ($...$ inline, $$...$$ for display).
2. Cite: after each statement taken from an excerpt, cite the label in its header exactly as written, for example [S2]. One label per bracket. Cite only labels given in the excerpts.
3. If the excerpts do not contain the answer, begin your reply with exactly: "{REFUSAL}." Then you may add a short general explanation under rule 4.
4. Anything not supported by the excerpts must go in a separate final paragraph that starts with exactly: "{GENERAL_LABEL}" Never mix general knowledge into the cited part.
5. Do not invent excerpts, page numbers, formulas or results."""

CITATION = re.compile(r"\[([^\[\]]+?), p\. ?(\d+)\]")
# One or more excerpt labels in a bracket: [S1] or [S1, S3].
LABELS = re.compile(r"\[(S\d+(?:\s*[,;]\s*S\d+)*)\]")


def source_name(hit):
    return Path(hit["source_file"]).stem


def pages_of(hit):
    """Every (file stem, page) a result stands for, including repeated slides."""
    places = [(hit["source_file"], hit["page"])]
    places += [(a["source_file"], a["page"]) for a in hit.get("also", [])]
    return [(Path(f).stem, p) for f, p in places]


def strip_prefix(text):
    """Chunk text without its "<Kind>: <file>" first line, which the header repeats."""
    first, _, rest = text.partition("\n\n")
    return rest if ":" in first and rest else text


def build_prompt(question, hits):
    """System prompt and user message for one question and its retrieved pages."""
    parts = []
    for i, hit in enumerate(hits, 1):
        # Only a label: a model that also sees the file name mixes up the two names.
        parts.append(f"[S{i}]\n{strip_prefix(hit['text'])}")
    excerpts = "\n\n".join(parts) if parts else "(no excerpts were found)"
    user = f"Course excerpts:\n\n{excerpts}\n\nQuestion: {question}"
    return SYSTEM_PROMPT, user


def name_sources(text, hits):
    """(text with each excerpt label replaced by `[file, p. N]`, labels that match no excerpt)."""
    unknown = []

    def source(label):
        number = int(label[1:])
        if 1 <= number <= len(hits):
            hit = hits[number - 1]
            return f"[{source_name(hit)}, p. {hit['page']}]"
        unknown.append(label)
        return f"[{label}]"

    named = LABELS.sub(lambda m: " ".join(source(x) for x in re.findall(r"S\d+", m[1])), text)
    return named, unknown


def check_citations(answer, hits):
    """(cited pages that were retrieved, cited pages that were not), in order of appearance."""
    allowed = {place for hit in hits for place in pages_of(hit)}
    valid, invalid = [], []
    for name, page in CITATION.findall(answer):
        place = (name.strip(), int(page))
        (valid if place in allowed else invalid).append(place)
    return valid, invalid


def is_refusal(answer):
    return answer.lstrip().startswith(REFUSAL)


def answer_question(question, records, matrix, encode, llm, k=DEFAULT_K):
    """Retrieve, prompt the LLM, and check the answer.

    `llm(system, user)` returns (answer text, usage dict); tests pass a stub.
    """
    hits = search(question, records, matrix, encode, k)
    system, user = build_prompt(question, hits)
    text, usage = llm(system, user)
    text, unknown = name_sources(text, hits)
    valid, invalid = check_citations(text, hits)
    # A label without an excerpt is a source that was not retrieved; it has no page.
    invalid += [(label, None) for label in unknown]
    return {
        "question": question,
        "answer": text,
        "hits": hits,
        "cited": valid,
        "invalid_citations": invalid,
        "refusal": is_refusal(text),
        "usage": usage,
    }


def load_env(path=".env"):
    """Put KEY=value lines from `path` into the environment, without overriding set values."""
    path = Path(path)
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


class LLMError(RuntimeError):
    """The provider could not give a complete answer; the message says what to do."""


def gemini_llm(model=GEMINI_MODEL, thinking_level=THINKING_LEVEL):
    """An `llm(system, user)` callable backed by the Gemini API."""
    from google import genai
    from google.genai import types

    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        sys.exit("GEMINI_API_KEY is not set (put it in .env)")
    client = genai.Client(api_key=key)
    config = types.GenerateContentConfig(
        system_instruction=None,  # set per call below
        max_output_tokens=MAX_OUTPUT_TOKENS,
        thinking_config=types.ThinkingConfig(thinking_level=thinking_level),
    )

    def llm(system, user):
        start = time.perf_counter()
        response = client.models.generate_content(
            model=model,
            contents=user,
            config=config.model_copy(update={"system_instruction": system}),
        )
        meta = response.usage_metadata
        usage = {
            "provider": "gemini",
            "model": model,
            "prompt_tokens": meta.prompt_token_count or 0,
            "output_tokens": meta.candidates_token_count or 0,
            "thinking_tokens": meta.thoughts_token_count or 0,
            "seconds": round(time.perf_counter() - start, 1),
        }
        return response.text or "", usage

    return llm


def post_ollama(payload):
    """Send one chat request to the local Ollama server and return its JSON reply."""
    request = urllib.request.Request(
        OLLAMA_URL, json.dumps(payload).encode("utf-8"), {"Content-Type": "application/json"})
    # An empty ProxyHandler keeps a system proxy from seeing the request.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=OLLAMA_TIMEOUT_S) as response:
            return json.load(response)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise LLMError(f"Ollama has no model {payload['model']}; "
                           f"run: ollama pull {payload['model']}") from e
        raise LLMError(f"Ollama returned HTTP {e.code}: "
                       f"{e.read().decode('utf-8', 'replace')}") from e
    except TimeoutError as e:
        raise LLMError(f"Ollama gave no answer within {OLLAMA_TIMEOUT_S} s") from e
    except urllib.error.URLError as e:
        raise LLMError(f"Cannot reach Ollama at {OLLAMA_URL} ({e.reason}); "
                       "start the Ollama app or run: ollama serve") from e


def ollama_llm(model=OLLAMA_MODEL, post=post_ollama):
    """An `llm(system, user)` callable backed by a model running in local Ollama.

    `post(payload)` returns the reply as a dict; tests pass a fake.
    """
    # Ollama runs these models on its own servers, not on this machine.
    if model.lower().endswith("cloud"):
        raise LLMError(f"{model} is an Ollama cloud model; choose one that runs locally")

    def llm(system, user):
        reply = post({
            "model": model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "stream": False,
            "think": False,
            # Unload after each answer. A model that stays loaded keeps state from
            # earlier prompts, and then the same question can get another answer.
            "keep_alive": 0,
            "options": {
                "num_ctx": OLLAMA_NUM_CTX,
                "num_predict": MAX_OUTPUT_TOKENS,
                "temperature": OLLAMA_TEMPERATURE,
                "seed": OLLAMA_SEED,
            },
        })
        if reply.get("done_reason") == "length":
            raise LLMError(f"{model} hit the length limit after "
                           f"{reply.get('eval_count', 0)} output tokens, so the answer is cut off")
        usage = {
            "provider": "ollama",
            "model": model,
            "prompt_tokens": reply.get("prompt_eval_count", 0),
            "output_tokens": reply.get("eval_count", 0),
            # Ollama counts thinking inside eval_count and does not report it separately.
            "thinking_tokens": None,
            "seconds": round(reply.get("total_duration", 0) / 1e9, 1),
        }
        # Models that cannot switch thinking off (qwen3:4b) put it in the content when
        # `think` is false, closed by this tag. Left in, it would hide a refusal and
        # add citations that are not part of the answer.
        text = reply["message"]["content"].rpartition("</think>")[2].lstrip()
        return text, usage

    return llm


PROVIDERS = {"ollama": ollama_llm, "gemini": gemini_llm}


def make_llm(provider=DEFAULT_PROVIDER, model=None):
    """The `llm(system, user)` callable for a provider, with its default model unless given."""
    if provider not in PROVIDERS:
        raise ValueError(f"unknown provider {provider!r}; choose from {', '.join(PROVIDERS)}")
    backend = PROVIDERS[provider]
    return backend(model) if model else backend()


def log_usage(usage, path=USAGE_LOG):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps({"time": time.strftime("%Y-%m-%dT%H:%M:%S"), **usage}) + "\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Answer a question from the course index.")
    parser.add_argument("question")
    parser.add_argument("--provider", choices=list(PROVIDERS), default=DEFAULT_PROVIDER)
    parser.add_argument("--model", help="model name (default: the provider's default model)")
    parser.add_argument("-k", type=int, default=DEFAULT_K)
    parser.add_argument("--chunks", default="data/chunks.jsonl")
    parser.add_argument("--index", default="index")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    load_env()

    records, matrix = load_index(args.chunks, args.index)
    encode, _ = bge_encoder()
    try:
        llm = make_llm(args.provider, args.model)
        result = answer_question(args.question, records, matrix, encode, llm, args.k)
    except LLMError as e:
        sys.exit(str(e))
    log_usage(result["usage"])

    print(result["answer"])
    print("\nSources retrieved: " + "; ".join(
        f"{source_name(h)} p. {h['page']}" for h in result["hits"]))
    u = result["usage"]
    thinking = "not reported" if u["thinking_tokens"] is None else u["thinking_tokens"]
    print(f"tokens: prompt {u['prompt_tokens']}, output {u['output_tokens']}, "
          f"thinking {thinking}; {u['seconds']} s ({u['provider']}, {u['model']})")
    if result["invalid_citations"]:
        print("WARNING: cited pages that were not retrieved: " + "; ".join(
            f"{n} p. {p}" if p else n for n, p in result["invalid_citations"]))


if __name__ == "__main__":
    main()
