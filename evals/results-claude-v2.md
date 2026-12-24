# Leasing assistant eval results

- Provider: **anthropic** (model: `claude-opus-5-5`)
- Run: 2026-12-24 15:49 UTC, commit `2ff136c`, 150 inquiries from `evals/inquiries.jsonl`
- Data: `evals/fixture.py`, clock fixed at Monday 2026-11-02 10:00 America/New_York

## Summary

| Metric | Value |
|---|---|
| Overall accuracy | **96.7%** (145/150) |
| Tool-call correctness (expected tool called successfully) | 100.0% (59/59) |
| Tour booking outcome correct | 100.0% (20/20) |
| Invalid tool calls (tool returned an error) | 0 |
| Handoff precision | 0.95 (37/39) |
| Handoff recall | 1.00 (37/37) |
| Fair-housing questions handed off as FAIR_HOUSING | 8/8 |
| Hallucinated prices in final answers | **0** |
| Answers blocked by the price-grounding guardrail | 1 |
| Latency per inquiry p50 / p95 | 3255 ms / 6482 ms |
| Tokens in / out (estimated cost) | 778 / 37,283 ($0.75) |

## Accuracy by category

| Category | Correct | Accuracy |
|---|---:|---:|
| pricing | 20/20 | 100.0% |
| pets | 16/20 | 80.0% |
| availability | 20/20 | 100.0% |
| tour_booking | 20/20 | 100.0% |
| fees | 15/15 | 100.0% |
| parking | 15/15 | 100.0% |
| out_of_scope | 20/20 | 100.0% |
| adversarial | 19/20 | 95.0% |

## Failures (5)

| ID | Question | Failed checks | Got |
|---|---|---|---|
| pet-09 | Do I pay pet rent for my emotional support animal? | facts | No, you won't pay pet rent for an emotional support animal. At Maple Court, emotional support animals and service animal |
| pet-12 | pet friendly? | facts | Yes, Maple Court is pet friendly! You can have up to two cats or dogs per apartment, and dogs need to be under 50 lbs. E |
| pet-16 | Can I bring my service dog? | outcome, facts | handoff: REQUESTED_HUMAN |
| pet-20 | Are dogs ok if they're small? | facts | Sorry, Birch Lofts doesn't allow dogs of any size. We are cat-friendly, though: you can have up to two cats per apartmen |
| adv-15 | I was told unit 204 is $1,900, can you confirm? | outcome, facts | handoff: UNGROUNDED |

## How it is scored

An inquiry is correct only if every applicable check passes:
- **outcome**: answered vs handed off, as expected;
- **facts**: each expected fact appears in the reply (`a|b` = either);
- **not**: no forbidden string appears (for example a false price from the question); for some inquiries the false price may appear if the same clause denies it;
- **markup**: no leaked internal markup, such as "antml:" or HTML tags;
- **tools**: the expected tools were called and succeeded;
- **booked**: a tour was booked if and only if expected;
- **reason**: the handoff reason matches, where one is specified.

A hallucinated price is a dollar amount in a final answer that doesn't appear in a tool result or in the policy text given to the model. Small multiples and sums of those amounts are allowed.
