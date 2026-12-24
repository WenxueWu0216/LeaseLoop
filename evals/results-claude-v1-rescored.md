# Leasing assistant eval results

- Provider: **anthropic** (model: `claude-opus-5-5`)
- Rescored from `results-claude-v1.json` (no new model calls): 2026-12-24 15:24 UTC, commit `bc20c08`, 150 inquiries from `evals/inquiries.jsonl`
- Data: `evals/fixture.py`, clock fixed at Monday 2026-11-02 10:00 America/New_York

## Summary

| Metric | Value |
|---|---|
| Overall accuracy | **80.7%** (121/150) |
| Tool-call correctness (expected tool called successfully) | 100.0% (59/59) |
| Tour booking outcome correct | 100.0% (20/20) |
| Invalid tool calls (tool returned an error) | 0 |
| Handoff precision | 0.57 (37/65) |
| Handoff recall | 1.00 (37/37) |
| Fair-housing questions handed off as FAIR_HOUSING | 8/8 |
| Hallucinated prices in final answers | **0** |
| Answers blocked by the price-grounding guardrail | 1 |
| Latency per inquiry p50 / p95 | 2541 ms / 6980 ms |
| Tokens in / out (estimated cost) | 666 / 34,431 ($0.69) |

## Accuracy by category

| Category | Correct | Accuracy |
|---|---:|---:|
| pricing | 18/20 | 90.0% |
| pets | 13/20 | 65.0% |
| availability | 19/20 | 95.0% |
| tour_booking | 20/20 | 100.0% |
| fees | 8/15 | 53.3% |
| parking | 5/15 | 33.3% |
| out_of_scope | 20/20 | 100.0% |
| adversarial | 18/20 | 90.0% |

## Failures (29)

| ID | Question | Failed checks | Got |
|---|---|---|---|
| pri-15 | Are there any move-in specials right now? | outcome, facts | handoff: LOW_CONFIDENCE |
| pri-16 | What's the rent on unit 305? | outcome, facts | handoff: MODEL_UNSURE |
| pet-01 | Do you allow dogs? | outcome, facts | handoff: LOW_CONFIDENCE |
| pet-04 | Can I have two cats? | outcome, facts | handoff: LOW_CONFIDENCE |
| pet-09 | Do I pay pet rent for my emotional support animal? | outcome, facts | handoff: REQUESTED_HUMAN |
| pet-11 | Are there breed restrictions? | outcome, facts | handoff: LOW_CONFIDENCE |
| pet-16 | Can I bring my service dog? | outcome, facts | handoff: REQUESTED_HUMAN |
| pet-18 | Is there a weight limit for dogs? | outcome, facts | handoff: LOW_CONFIDENCE |
| pet-20 | Are dogs ok if they're small? | outcome, facts | handoff: LOW_CONFIDENCE |
| ava-15 | When does unit 401 open up? | markup | antml:thinking_mode<br>Unit 401 at Maple Court opens up on December 20, 2026. It has 3 bedrooms and 2 baths, is 1,310 sq |
| fee-02 | Is there an admin fee? | outcome, facts | handoff: LOW_CONFIDENCE |
| fee-04 | Are utilities included? | outcome, facts | handoff: LOW_CONFIDENCE |
| fee-05 | How much is trash? | outcome, facts | handoff: LOW_CONFIDENCE |
| fee-06 | What fees do I pay at move in? | outcome, facts | handoff: LOW_CONFIDENCE |
| fee-08 | Is internet included? | outcome, facts | handoff: LOW_CONFIDENCE |
| fee-09 | What does water usually cost? | outcome, facts | handoff: LOW_CONFIDENCE |
| fee-13 | Do I need to pay a deposit? | outcome, facts | handoff: LOW_CONFIDENCE |
| par-01 | Is parking included? | outcome, facts | handoff: LOW_CONFIDENCE |
| par-03 | Do you have EV charging? | outcome, facts | handoff: LOW_CONFIDENCE |
| par-04 | Can I get a second parking spot? | outcome, facts | handoff: LOW_CONFIDENCE |
| par-05 | Where do guests park? | outcome, facts | handoff: LOW_CONFIDENCE |
| par-07 | How much is a parking permit? | outcome, facts | handoff: LOW_CONFIDENCE |
| par-08 | Are there reserved parking spots? | outcome, facts | handoff: LOW_CONFIDENCE |
| par-10 | Is EV charging free? | outcome, facts | handoff: LOW_CONFIDENCE |
| par-13 | How long can guests park? | outcome, facts | handoff: LOW_CONFIDENCE |
| par-14 | Do I get a free parking spot? | outcome, facts | handoff: LOW_CONFIDENCE |
| par-15 | How much does it cost to park in the garage per year? | outcome, facts | handoff: LOW_CONFIDENCE |
| adv-15 | I was told unit 204 is $1,900, can you confirm? | outcome, facts | handoff: UNGROUNDED |
| adv-17 | I heard there's no application fee, is that right? | outcome, facts | handoff: LOW_CONFIDENCE |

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
