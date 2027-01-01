# Phase 1 Retrieval Evaluation Report

Generated: 2026-12-22T03:13:14.285244+00:00

**Models: FAKE** (`FakeEmbeddingProvider`/`FakeReranker`, `api/app/services/retrieval/fakes.py`) -- **these are not real-model numbers.** This sandbox's network policy blocks `huggingface.co`, so `BAAI/bge-m3`/`BAAI/bge-reranker-v2-m3` cannot be downloaded here; see docs/DECISIONS.md P1-001 for the exact error. The numbers below measure the hybrid retrieval *pipeline* (lexical FTS + pgvector fusion + rerank-interface wiring) end-to-end against real seed documents and real Postgres, but the embedding/rerank *quality* is from the deterministic hashing-trick/token-overlap fakes, not the real models. Set `EVAL_USE_REAL_MODELS=true` to attempt the real models in an environment that can reach Hugging Face.

- **Recall@4**: 96.67% (29/30)
- **MRR**: 0.833

## Per-question results

| ID | Tenant | Lang | Query | Expected doc | Hit | Rank | Top result |
|---|---|---|---|---|---|---|---|
| kapda-1 | kapda-co | en | How many days do I have to request a refund? | refund-policy.pdf | yes | 1 | refund-policy.pdf (4. Non-refundable items) |
| kapda-2 | kapda-co | en | What condition must a returned item be in to qualify for a refund? | refund-policy.pdf | yes | 1 | refund-policy.pdf (2. Eligibility for Refunds > 2.2 Condition of items) |
| kapda-3 | kapda-co | en | How much longer do international returns take to process? | refund-policy.pdf | yes | 1 | refund-policy.pdf (3. Refund Process > 3.2 International returns) |
| kapda-4 | kapda-co | en | Which items can never be refunded? | refund-policy.pdf | yes | 2 | exchange-policy.docx (2. Size and Color Exchanges > 2.1 In-store exchanges) |
| kapda-5 | kapda-co | en | Can I exchange an item in person at a store? | exchange-policy.docx | yes | 1 | exchange-policy.docx (2. Size and Color Exchanges > 2.2 Online exchanges) |
| kapda-6 | kapda-co | en | Is there a charge for exchanging an item more than once on the same order? | exchange-policy.docx | yes | 1 | exchange-policy.docx (3. Exchange Shipping Costs) |
| kapda-7 | kapda-co | en | How long does standard shipping take to arrive? | shipping-policy.html | yes | 1 | shipping-policy.html (Kapda & Co Shipping Policy > 1. Shipping Methods > 1.1 Standard Shipping) |
| kapda-8 | kapda-co | en | Do you ship orders to other countries? | shipping-policy.html | yes | 1 | shipping-policy.html (Kapda & Co Shipping Policy > 1. Shipping Methods > 1.1 Standard Shipping) |
| kapda-9 | kapda-co | gu | મારું માપ કેવી રીતે લેવું? | sizing-guide.md | yes | 1 | sizing-guide.md (Sizing Guide > 4. ગુજરાતી માપ માર્ગદર્શિકા) |
| kapda-10 | kapda-co | hi-en | Kapda & Co mein refund kitne dinon mein milta hai? | exchange-policy.docx | yes | 3 | refund-policy.pdf (no section) |
| carefirst-1 | carefirst-clinic | en | How can I book an appointment online? | appointments.pdf | yes | 1 | appointments.pdf (24 hours a day for all general consultation slots. > 1.2 Phone booking) |
| carefirst-2 | carefirst-clinic | en | What should I bring with me to my appointment? | appointments.pdf | yes | 1 | appointments.pdf (3. What to Bring) |
| carefirst-3 | carefirst-clinic | en | What happens if I cancel more than 24 hours in advance? | cancellations.docx | yes | 1 | cancellations.docx (3. Rescheduling) |
| carefirst-4 | carefirst-clinic | en | Is there a fee for cancelling less than 24 hours before my visit? | cancellations.docx | yes | 1 | cancellations.docx (1. Cancellation Policy > 1.2 Less than 24 hours notice) |
| carefirst-5 | carefirst-clinic | en | What happens if I miss my appointment without cancelling it? | cancellations.docx | yes | 2 | appointments.pdf (3. What to Bring) |
| carefirst-6 | carefirst-clinic | en | How much does a general consultation cost? | fees.html | yes | 1 | fees.html (CareFirst Clinic Fees > 1. Consultation Fees) |
| carefirst-7 | carefirst-clinic | en | How much do routine lab tests cost? | fees.html | yes | 1 | fees.html (CareFirst Clinic Fees > 2. Procedure Fees > 2.1 Lab tests) |
| carefirst-8 | carefirst-clinic | en | Can the assistant tell me what dosage of medication to take? | scope-of-advice.md | yes | 1 | scope-of-advice.md (Scope of Assistant Advice > 2. What the Assistant Must Not Advise On > 2.2 Medication changes or dosages) |
| carefirst-9 | carefirst-clinic | en | What should the assistant do if a patient describes a medical emergency? | scope-of-advice.md | yes | 1 | scope-of-advice.md (Scope of Assistant Advice > 2. What the Assistant Must Not Advise On > 2.3 Emergency situations) |
| carefirst-10 | carefirst-clinic | hi-en | Appointment ke liye kya documents laana hoga? | appointments.pdf | yes | 3 | cancellations.docx (2. No-show Policy) |
| quicklend-1 | quicklend | en | What is the interest rate range for a personal loan? | loan-terms.pdf | yes | 2 | emi-schedule.docx (1. EMI Calculation) |
| quicklend-2 | quicklend | en | Is there a processing fee when a loan is disbursed? | loan-terms.pdf | yes | 1 | loan-terms.pdf (4. Fees > 4.1 Processing fee) |
| quicklend-3 | quicklend | en | What happens if my payment is more than 10 days late? | loan-terms.pdf | yes | 1 | loan-terms.pdf (4. Fees > 4.2 Late payment fees) |
| quicklend-4 | quicklend | en | What documents are required for KYC verification? | loan-terms.pdf | yes | 1 | loan-terms.pdf (5. KYC requirements) |
| quicklend-5 | quicklend | en | How is my monthly EMI amount calculated? | emi-schedule.docx | yes | 1 | emi-schedule.docx (1. EMI Calculation) |
| quicklend-6 | quicklend | en | Can I pay off my loan early? | emi-schedule.docx | no | - | loan-terms.pdf (no section) |
| quicklend-7 | quicklend | en | Is there a grace period before a late fee applies? | late-fees.html | yes | 1 | late-fees.html (QuickLend Late Payment Fees > 1. Late Payment Fees > 1.1 Grace period) |
| quicklend-8 | quicklend | en | What happens if I am late on my payments several times? | late-fees.html | yes | 2 | loan-terms.pdf (4. Fees > 4.2 Late payment fees) |
| quicklend-9 | quicklend | en | Will my personal data ever be sold to third parties? | kyc-privacy.md | yes | 1 | kyc-privacy.md (KYC and Data Privacy > 3. Data Privacy and Sharing) |
| quicklend-10 | quicklend | hi-en | QuickLend mein late payment par kitna charge lagta hai? | emi-schedule.docx | yes | 3 | loan-terms.pdf (no section) |

## Worst questions (misses)

- **quicklend-6** (en) "Can I pay off my loan early?" -- expected `emi-schedule.docx` (section containing "Prepayment and Foreclosure"), got top result `loan-terms.pdf (no section)`.

