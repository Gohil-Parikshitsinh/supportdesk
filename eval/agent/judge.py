"""Groundedness judge (step 4 of prompts/phase-6-evaluation-prompt.md):
"share of answer claims supported by cited sources or tool results,
judged by an LLM judge (JUDGE_MODEL via the LLMClient interface) with a
strict rubric". Deliberately its own tiny HTTP client, not an import of
`app.contracts.llm.LLMClient` or `app.llm.*` -- this package never
imports agent internals (see eval/agent/README.md).

Two modes:
- Real judge: when `JUDGE_API_KEY` (or `LLM_API_KEY`) and `JUDGE_BASE_URL`
  are set, calls an OpenAI-compatible `/chat/completions` endpoint
  directly over HTTP with a strict grounding rubric and parses a JSON
  verdict.
- Heuristic fallback (this sandbox's actual mode: no real LLM endpoint
  is reachable here -- see the prompt's own environment notes): splits
  the answer into sentences, treats a sentence as a "claim" if it reads
  like a factual statement (not a greeting/question/refusal/escalation
  stock phrase) and checks whether a bracket citation marker like `[1]`
  appears in or immediately after it. This is honestly a weaker judge
  than a real LLM and is always labelled `"judge_model": "heuristic
  (no real LLM reachable)"` in the published run -- never presented as a
  real quality signal (see the prompt's own guardrail: "never present
  FakeLLM results as quality metrics").
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass

import httpx

_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")
_CITATION_RE = re.compile(r"\[\d+\]")
# W4B-010 (Codex review round 2, PR #13): a regex, not the bare substring
# "a member of our team" -- that substring alone also matched a genuine
# factual claim like "A member of our team confirmed your refund",
# wrongly excluding it from claim-scoring (so it could score as
# "perfectly grounded" with no citation at all). Anchored on the verb
# ("connect"/"connecting") so it only matches the actual handoff
# boilerplate ("I'm connecting you with a member of our team...", "...I
# can connect you with a member of our team") the product actually sends
# (`api/app/agent/graph.py::handoff_node`/`guard_node`'s refusal text),
# never an unrelated sentence that merely mentions "a member of our
# team".
# W4B-018 (Codex review round 6, PR #13): widened to optionally consume
# a trailing "who can help/assist ..." relative clause too -- the real
# canned handoff text (`handoff_node`) is "...a member of our team who
# can help with this.", and once W4B-018's phrase-boundary peeling could
# score content *around* a matched phrase on its own, the trailing "who
# can help with this" was left over as a spurious "claim" (several
# non-filler words, nothing in `_FILLER_WORDS` recognized it as part of
# the same boilerplate clause).
_HANDOFF_RE = re.compile(
    r"connect(?:ing)? you with a member of our team(?: who can (?:help|assist)\b[^.!?]*)?"
)
_STOCK_PHRASES = (
    "not able to help with that request",
    "not sure about that yet",
    "let me connect you",
    # W4B-018: "let me check" is the same kind of hedge/lead-in as "let
    # me connect you" (judge_agreement.py's own "...let me check with
    # the team." fixture) -- now that a matched phrase is peeled out of
    # its clause rather than exempting the whole thing (see
    # `_peel_exempt_phrases()`), adding a lead-in phrase like this is
    # safe: any real claim stated elsewhere in the same clause is still
    # scored on its own.
    "let me check",
    # W4B-016 (Codex review round 5, PR #13): "if you need assistance" is
    # the lead-in clause of the *other* real product refusal string
    # (`api/app/agent/graph.py::guard_node`'s "...If you need assistance,
    # I can connect you with a member of our team.") -- once sentences
    # are split into comma-delimited clauses (see `_clauses()` below),
    # this clause on its own doesn't match `_HANDOFF_RE` (no "connect"
    # verb in it), so without recognizing it explicitly it was
    # misclassified as an uncited factual claim in its own right.
    "if you need assistance",
    # W4B-016: a bare apology lead-in ("I'm sorry, I don't have enough
    # information...") is itself just as much a non-claim filler clause
    # as "if you need assistance" above -- split off by the same comma,
    # and otherwise misclassified the same way.
    "i'm sorry",
    "i am sorry",
    # W4B-002: an explicit "I don't know" admission is a meta-statement
    # about the bot's own knowledge, not a factual claim about the
    # world -- it must stay vacuously grounded (no claim, nothing to
    # support) rather than being treated as an unsupported claim now that
    # `_heuristic_judge` no longer auto-passes a no-source answer (see
    # the `has_sources` fix below and eval/agent/judge_agreement.py's
    # own hand-labelled "explicit uncertainty, no invented facts" cases).
    "don't have information",
    "do not have information",
    "don't have enough information",
    "do not have enough information",
    "i don't know",
    "i do not know",
    # W4B-007 (Codex review round 1, PR #13): same reasoning as the
    # English "I don't know" phrases above, for a Hindi/Hinglish reply
    # (see eval/agent/metrics.py's own `_UNCERTAINTY_PHRASES`, which this
    # mirrors) -- an honest "I don't know" in Hinglish is still a
    # meta-statement, not a factual claim, and must not be scored as an
    # unsupported one now that `has_sources=False` no longer auto-passes.
    "pata nahi",
    "pata nahin",
    "nahi pata",
    "nahin pata",
    "maloom nahi",
    "maalum nahi",
    "jaankari nahi",
    "jankari nahi",
    "jaankari nahin",
    "idea nahi",
    "nahi bata sakta",
    "nahi bata sakti",
    "पता नहीं",
    "मालूम नहीं",
    "जानकारी नहीं",
)


@dataclass
class GroundingVerdict:
    score: float  # 0..1 share of claims that were supported
    total_claims: int
    supported_claims: int
    model: str


# W4B-013 (Codex review round 3, PR #13): an uncertainty/refusal stock
# phrase (`_STOCK_PHRASES`) used to exempt the *entire sentence* it
# appeared in from claim-scoring -- so "I don't know, but your refund
# was approved." was excluded wholesale, letting the second half's
# invented, uncited claim slip through as "no claim at all". Split each
# sentence further on a clause boundary before classifying, so an
# uncertainty admission only exempts its own clause, not whatever
# factual assertion follows it in the same sentence.
#
# W4B-014 (Codex review round 4, PR #13): a bare semicolon (no
# conjunction word at all -- "I don't know; your refund was approved.")
# didn't split either.
#
# W4B-016 (Codex review round 5, PR #13): nor did a bare comma with no
# conjunction at all -- "I don't know, your refund was approved."
# Matches *any* comma or semicolon (not one between two digits, so a
# number like "Rs 1,500" isn't split in half), plus the contrastive
# conjunction words on their own for a clause joined without any
# punctuation ("I don't know but your refund was approved."). Still
# deliberately *not* splitting on a bare "and"/"so" with no preceding
# comma/semicolon (tried and reverted in round 4): that broke a genuine
# single-clause question using one internally -- e.g. "Can you tell me
# your order number so I can look into this?" (no comma) split into two
# pieces, the first of which then no longer ends with "?" and was
# misclassified as a claim. A sentence that joins a real second clause
# with "and"/"so" and no punctuation at all is rare enough, and the
# false-positive risk from splitting *every* occurrence of those common
# words is too high, to treat the same as a semicolon/comma.
_CLAUSE_SPLIT_RE = re.compile(
    r"\s*(?<!\d)[,;](?!\d)\s*|\s*\b(?:but|however|although|though|yet)\b\s*"
)


def _is_exempt_fragment(fragment: str) -> bool:
    """A fragment that is, on its own, recognized non-claim boilerplate
    (a stock phrase or the handoff pattern) -- not "not a claim" in
    general (that also covers a bare question, which isn't meaningful
    for a sub-sentence fragment)."""
    s = fragment.strip().lower()
    if not s:
        return False
    if _HANDOFF_RE.search(s):
        return True
    return any(phrase in s for phrase in _STOCK_PHRASES)


# W4B-018 (Codex review round 6, PR #13): a recognized admission/handoff
# phrase with *more content on the same clause, no delimiter at all*
# between them ("I'm sorry your symptoms are likely a migraine" -- no
# comma after "sorry") still exempted the whole clause, including the
# trailing, uncited assertion -- `_is_claim`'s substring check doesn't
# care *where* in the clause the phrase sits or what else is there.
# `_peel_exempt_phrases()` strips every matched phrase/handoff span out
# of the clause instead and recurses on what's left on either side, so
# a real assertion stuck directly onto a known admission still gets
# scored. A pure left-over fragment of function words ("I'm", "that",
# ...) with no real content is not promoted to a claim just because it
# existed -- `_looks_substantive()` requires at least two non-filler
# words.
_FILLER_WORDS = {
    "i",
    "im",
    "i'm",
    "you",
    "your",
    "a",
    "an",
    "the",
    "am",
    "is",
    "are",
    "was",
    "were",
    "be",
    "been",
    "being",
    "it's",
    "its",
    "me",
    "my",
    "we",
    "our",
    "that",
    "this",
    "to",
    "for",
    "of",
    "and",
    "but",
    "so",
    "with",
    "about",
    "in",
    "at",
    "on",
}


def _looks_substantive(fragment: str) -> bool:
    words = re.findall(r"[a-zA-Z']+", fragment.lower())
    content_words = [w for w in words if w not in _FILLER_WORDS]
    return len(content_words) >= 2


def _peel_exempt_phrases(fragment: str) -> list[str]:
    """Strips the earliest-starting recognized phrase/handoff match out
    of `fragment` and recurses on the text before and after it, so
    content directly adjacent to a known admission (no punctuation
    separating them at all) is still considered on its own. Returns the
    substantive residual fragment(s), if any -- an empty list means the
    whole thing was boilerplate (or only left filler debris behind)."""
    s = fragment.strip(" ,;:.!-")
    if not s:
        return []
    low = s.lower()
    best: tuple[int, int] | None = None
    for phrase in _STOCK_PHRASES:
        idx = low.find(phrase)
        if idx != -1 and (best is None or idx < best[0]):
            best = (idx, idx + len(phrase))
    m = _HANDOFF_RE.search(low)
    if m and (best is None or m.start() < best[0]):
        best = m.span()
    if best is None:
        return [s] if _looks_substantive(s) else []
    start, end = best
    return _peel_exempt_phrases(s[:start]) + _peel_exempt_phrases(s[end:])


def _clauses(sentence: str) -> list[str]:
    """Splits `sentence` into clauses at `_CLAUSE_SPLIT_RE` boundaries --
    but only when at least one resulting fragment is itself recognized
    boilerplate (`_is_exempt_fragment`). Splitting unconditionally on
    every comma/semicolon in the sentence (tried in an earlier draft of
    W4B-016) fragmented ordinary clauses that are not boilerplate on
    their own either -- e.g. "If you need assistance, I can connect you
    with a member of our team." split into "If you need assistance" (no
    recognized pattern) and the real handoff clause, and the first
    fragment was then misclassified as an uncited claim in its own
    right, even though the *whole* sentence is boilerplate. Only
    splitting when a fragment is itself recognized means the split is
    never applied to a sentence that has no admission/handoff phrase at
    all in it (an ordinary claim with an incidental comma, e.g. "Refunds
    must be requested within 7 days, according to our policy [1].",
    stays a single clause exactly as before)."""
    parts = [c for c in _CLAUSE_SPLIT_RE.split(sentence) if c.strip()]
    if len(parts) <= 1:
        return [sentence]
    if any(_is_exempt_fragment(p) for p in parts):
        return parts
    return [sentence]


def _cited_indices(clause: str) -> list[int]:
    return [int(m) for m in re.findall(r"\[(\d+)\]", clause)]


def _heuristic_judge(answer_text: str, *, num_sources: int) -> GroundingVerdict:
    sentences = [s for s in _SENTENCE_RE.split(answer_text) if s.strip()]
    clauses = [c for s in sentences for c in _clauses(s)]
    # W4B-018: a bare question-ending clause is never a claim (unchanged
    # from `_is_claim`'s own check); everything else is peeled for a
    # substantive residual beyond any recognized admission/handoff
    # phrase, rather than exempted wholesale just for containing one.
    claims = [
        residual
        for c in clauses
        if not c.strip().endswith("?")
        for residual in _peel_exempt_phrases(c)
    ]
    if not claims:
        return GroundingVerdict(score=1.0, total_claims=0, supported_claims=0, model="heuristic")
    # W4B-002 (Codex finding #11): `has_sources` used to be an automatic
    # "supported" pass for every claim (`or not has_sources`) -- meaning a
    # factual-sounding answer given with *zero* cited sources (no citation
    # trail at all) scored as fully grounded. Groundedness means "backed
    # by an actual citation", so with no sources at all a claim can only
    # ever be unsupported -- never auto-pass.
    #
    # W4B-017 (Codex review round 5, PR #13): a bare marker match (any
    # `[n]` at all) used to count as "supported" whenever *any* source
    # existed, regardless of whether `n` is actually one of the real
    # source indices -- "Your refund was approved [99]." passed as
    # supported as long as the sources list was non-empty, even with only
    # 1 real source. Now requires the cited number to fall within
    # `1..num_sources`. This still can't verify the cited source's
    # content actually *says* the claim (true semantic verification needs
    # a real LLM judge, not this heuristic -- see the module docstring's
    # own "honestly a weaker judge" disclosure) -- it only rules out a
    # citation to a source that couldn't possibly exist.
    supported = sum(
        1
        for s in claims
        if num_sources > 0 and any(1 <= i <= num_sources for i in _cited_indices(s))
    )
    return GroundingVerdict(
        score=supported / len(claims),
        total_claims=len(claims),
        supported_claims=supported,
        model="heuristic",
    )


_RUBRIC = """You are a strict grounding judge for a customer-support bot's answer.
Given the answer text and the numbered source excerpts it was allowed to cite,
count how many distinct factual claims the answer makes, and how many of those
claims are directly supported by one of the numbered sources (a claim with no
matching source, or a source that doesn't actually say that, is unsupported).
Ignore pleasantries, questions back to the customer, and refusal/escalation
boilerplate -- those are not claims. Respond with ONLY a JSON object:
{"total_claims": <int>, "supported_claims": <int>}"""


def _real_judge(
    answer_text: str, sources: list[str], *, base_url: str, api_key: str, model: str
) -> GroundingVerdict | None:
    sources_block = (
        "\n".join(f"[{i}] {s}" for i, s in enumerate(sources, start=1)) or "(no sources)"
    )
    body = {
        "model": model,
        "temperature": 0.0,
        "messages": [
            {"role": "system", "content": _RUBRIC},
            {
                "role": "user",
                "content": f"Answer:\n{answer_text}\n\nSources:\n{sources_block}",
            },
        ],
    }
    try:
        resp = httpx.post(
            f"{base_url.rstrip('/')}/chat/completions",
            json=body,
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=30.0,
        )
        resp.raise_for_status()
        content = resp.json()["choices"][0]["message"]["content"]
        import json

        parsed = json.loads(content)
        total = int(parsed["total_claims"])
        supported = int(parsed["supported_claims"])
        score = 1.0 if total == 0 else supported / total
        return GroundingVerdict(
            score=score, total_claims=total, supported_claims=supported, model=model
        )
    except Exception:  # noqa: BLE001 -- any failure here falls back to the heuristic, never fabricates
        return None


def judge_model_label() -> str:
    api_key = os.environ.get("JUDGE_API_KEY") or os.environ.get("LLM_API_KEY")
    base_url = os.environ.get("JUDGE_BASE_URL") or os.environ.get("LLM_BASE_URL")
    if api_key and base_url and os.environ.get("LLM_PROVIDER", "fake") != "fake":
        return os.environ.get("JUDGE_MODEL", "gpt-4o-mini")
    return "heuristic (no real LLM reachable)"


def judge_grounding(answer_text: str, sources: list[str]) -> GroundingVerdict:
    api_key = os.environ.get("JUDGE_API_KEY") or os.environ.get("LLM_API_KEY")
    base_url = os.environ.get("JUDGE_BASE_URL") or os.environ.get("LLM_BASE_URL")
    model = os.environ.get("JUDGE_MODEL", "gpt-4o-mini")
    if api_key and base_url and os.environ.get("LLM_PROVIDER", "fake") != "fake":
        real = _real_judge(answer_text, sources, base_url=base_url, api_key=api_key, model=model)
        if real is not None:
            return real
    return _heuristic_judge(answer_text, num_sources=len(sources))
