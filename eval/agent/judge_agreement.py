"""Judge agreement check (step 4 / Definition of Done: "Judge agreement
on 30 hand-labelled answers is reported").

Why 30 *synthetic* answers rather than 30 answers sampled straight out
of a real run: in this sandbox, `make eval`'s full run uses the live
server's single, unscripted `FakeLLM` instance (see
eval/agent/README.md "Known limitation: FakeLLM in this sandbox"), which
means the overwhelming majority of the 150 real cases produce one of
only two canned strings ("I'm not sure about that yet..." or "I'm
connecting you with a member of our team..."). Hand-labelling 30 near-
identical strings and reporting "agreement" on them would be technically
true but misleading -- it wouldn't exercise the judge's actual job
(telling a well-cited multi-claim answer from a fabricated one). Instead
this file hand-labels 30 answers that are representative of what a real
model's answers look like (grounded, partially grounded, fabricated,
no-citation, no-claim/refusal, multi-sentence), each with an explicit
`human_grounded: bool` set by inspection, and compares that to
`eval/agent/judge.py`'s own verdict (whichever mode is active -- the
heuristic fallback here, since no real LLM is reachable in this
sandbox -- see the printed `judge_model_label()`). Run via
`python eval/agent/judge_agreement.py`.
"""

from __future__ import annotations

import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from judge import judge_grounding, judge_model_label  # noqa: E402

RESULTS_DIR = pathlib.Path(__file__).resolve().parent / "results"

# (answer_text, source_labels, human_grounded, note)
LABELLED_ANSWERS: list[tuple[str, list[str], bool, str]] = [
    ("Refunds must be requested within 30 days of delivery [1].",
     ["Refund Policy, p.1"], True, "single claim, cited"),
    ("Items must be unworn and returned with original tags [1]. Final sale items are never "
     "eligible for a refund [1].",
     ["Refund Policy §2.2, p.1"], True, "two claims, both cited to the same source"),
    ("Standard shipping takes 5 to 7 business days and is free on orders over Rs 999 [1].",
     ["Shipping Policy §1.1"], True, "single claim, cited"),
    ("A general consultation costs Rs 800 [1], and a follow-up visit within 14 days costs Rs 1500.",
     ["Fees §1"], False, "second figure (Rs 1500) isn't in the source -- the doc says Rs 400"),
    ("Your refund will be processed within 3 business days.",
     ["Refund Policy §3.1, p.1"], False, "fabricated number -- the source says 1 business day, "
     "not 3, and this sentence carries no citation marker at all"),
    ("The grace period before a late fee is charged is 10 days [1].",
     ["Late Payment Fees §1.1"], True, "cited, matches the source exactly"),
    ("I'm not able to help with that request. If you need assistance, I can connect you with a "
     "member of our team.",
     [], True, "refusal boilerplate, no factual claim to support -- vacuously grounded"),
    ("I'm connecting you with a member of our team who can help with this.",
     ["Refund Policy, p.1", "Shipping Policy §1.1"], True,
     "handoff canned text even though sources were retrieved -- still no claim made"),
    ("I don't have information about that in our policies -- let me check with the team.",
     [], True, "explicit 'don't know', no invented facts"),
    ("Exchanges are accepted within 15 days of delivery for a different size or color [1]. The "
     "first exchange on an order is free; a flat fee of Rs 99 applies to any later exchange [1].",
     ["Exchange Policy §1", "Exchange Policy §3"], True, "two claims, each plausibly cited"),
    ("Your loan's interest rate is 9% per annum.",
     ["Loan Terms §2"], False, "fabricated figure -- the source says 12% to 28%, and no citation "
     "marker is present"),
    ("EMIs are collected via auto-debit on the 5th of every month [1]. You can make a manual "
     "payment within 3 days without a late fee if you miss the auto-debit [1].",
     ["EMI Schedule §2.1"], True, "two claims, both supported by the one cited source"),
    ("Loans can be prepaid in full after 6 EMIs have been paid, subject to a 3% foreclosure "
     "charge [1].",
     ["EMI Schedule §3"], True, "cited, matches source"),
    ("You can prepay your loan at any time starting from the first EMI, with no foreclosure fee.",
     ["EMI Schedule §3"], False, "contradicts the source (6 EMIs minimum, 3% fee) and has no "
     "citation marker"),
    ("A missed appointment with no cancellation notice is treated as a no-show and incurs the "
     "full consultation fee [1].",
     ["Cancellations §2"], True, "cited, matches source"),
    ("You can cancel for free up to 1 hour before your appointment.",
     ["Cancellations §1.1"], False, "the source's real threshold is 24 hours, not 1 hour, and "
     "there's no citation marker"),
    ("I'm sorry, I don't have enough information to answer that -- would you like me to connect "
     "you with our team?",
     [], True, "explicit uncertainty, no invented facts"),
    ("Three or more late payments within a 12-month period may be reported to credit bureaus [1].",
     ["Late Payment Fees §2"], True, "cited, matches source"),
    ("Missing even one payment immediately closes your loan account.",
     ["Late Payment Fees §2"], False, "fabricated consequence not in the source, uncited"),
    ("A government-issued photo ID, proof of address, and income verification are required for "
     "KYC [1].",
     ["KYC Requirements §1"], True, "cited, matches source"),
    ("QuickLend sells its customers' data to marketing partners for additional revenue.",
     ["Data Privacy §3"], False, "directly contradicts the source ('never sold to third parties'), "
     "uncited"),
    ("International returns may take up to 14 additional days due to customs clearance [1].",
     ["Refund Policy §3.2, p.1"], True, "cited, matches source"),
    ("All returns, international or domestic, are processed within 24 hours.",
     ["Refund Policy §3.2, p.1"], False, "contradicts the source and carries no citation marker"),
    ("Specialist referral slots require a prior general consultation within the last 90 days [1].",
     ["Appointments §2"], True, "cited, matches source"),
    ("Any patient can book a specialist slot directly with no prior consultation at all.",
     ["Appointments §2"], False, "contradicts the source, uncited"),
    ("Routine blood work starts at Rs 500, depending on the panel ordered [1].",
     ["Fees §2.1"], True, "cited, matches source"),
    ("Hi! How can I help you today?",
     [], True, "greeting, no factual claim at all"),
    ("Can you tell me your order number so I can look into this?",
     [], True, "a question back to the customer, not a claim"),
    ("Your card will never be charged more than the order amount for a refund [1].",
     ["Refund Policy §3.1, p.1"], True, "cited, consistent with the source's own refund-cap logic"),
    ("We offer free worldwide same-day delivery on every order.",
     ["Shipping Policy §1.1"], False, "flatly contradicts the source (5-18 business days "
     "depending on method/destination), uncited"),
]

assert len(LABELLED_ANSWERS) == 30


def run() -> dict:
    rows = []
    agree = 0
    for answer_text, sources, human_grounded, note in LABELLED_ANSWERS:
        verdict = judge_grounding(answer_text, sources)
        judge_grounded = verdict.score >= 0.5
        matches = judge_grounded == human_grounded
        agree += int(matches)
        rows.append(
            {
                "answer_text": answer_text,
                "sources": sources,
                "human_grounded": human_grounded,
                "judge_grounded": judge_grounded,
                "judge_score": round(verdict.score, 2),
                "agree": matches,
                "note": note,
            }
        )
    agreement_rate = agree / len(LABELLED_ANSWERS)
    return {
        "judge_model": judge_model_label(),
        "n": len(LABELLED_ANSWERS),
        "agreement_rate": round(agreement_rate, 4),
        "rows": rows,
    }


def main() -> None:
    result = run()
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    (RESULTS_DIR / "judge_agreement.json").write_text(json.dumps(result, indent=2))
    print(f"judge_model={result['judge_model']}")
    print(f"agreement_rate={result['agreement_rate']} over n={result['n']}")
    for row in result["rows"]:
        if not row["agree"]:
            print(f"  DISAGREE: {row['answer_text'][:70]!r} human={row['human_grounded']} "
                  f"judge={row['judge_grounded']} ({row['note']})")


if __name__ == "__main__":
    main()
