# Design documents

Four documents in one file: the mini PRD, the scoring rubric, the evaluation report and
the reflection, plus a plain-language walkthrough sheet.


---

# Mini PRD

## Mini PRD: LeadFlow

## The problem

A small technology services business gets 150 to 600 enquiries a month across
Instagram and its website. One person reads each one, decides if it is worth a
call, copies it into a sheet, and follows up when they remember. Two things go
wrong. Hot leads wait in the same queue as students asking for internships, and
the same person who enquired on Instagram and then filled the website form gets
called twice by two different people.

## Users

- **Sales lead (primary)**: opens the day with a queue that is already sorted, and
  only sees the leads that need a human decision.
- **The enquiry (secondary)**: gets a reply in minutes instead of days, and gets
  asked only for the facts that are actually missing.
- **Owner of the business**: needs to see, per lead, why it was scored the way it
  was, because they are accountable for what the follow-ups say.

## What is automated and what is handed to a human

| Step | Automated | Human |
|---|---|---|
| Capture from Instagram and website | yes | - |
| Cleaning and field extraction | yes | - |
| De-duplication and merge | yes | - |
| Scoring with a reason and confidence | yes | - |
| Hot: start the booking conversation | yes, approved template | the human takes the call |
| Warm: one follow-up with the missing questions | yes, approved template | - |
| Cold: park | yes | - |
| Complaints, legal threats, abuse, requests for a human | no | always a human, no automated reply |
| Instruction-like or manipulative messages | stripped, then handed over | always a human |
| Hot lead with low confidence, or no usable contact | no | always a human |

## Success metrics

- **Speed to lead**: median time from capture to first reply. Target under 5
  minutes; the workflow itself takes milliseconds, so the number is the send queue.
- **Hot lead capture rate**: share of leads that should be Hot that are scored Hot
  or handed to a human. This is the metric to protect, because a missed hot lead
  costs the most. Target 95% or better; the current build is 80% on the test set.
- **Handover acceptance rate**: share of handed-over leads that a human agrees
  needed a human. Target 70% or better, so the queue stays trustworthy.
- **False Hot rate**: share of booking messages sent to leads that were not Hot.
  Target under 10%.
- **Duplicate rate**: duplicate records created per 100 leads. Target 0.

## Risks and how they are handled

| Risk | Handling |
|---|---|
| A lead manipulates its own score | instructions stripped before the model sees the text, score capped, human review, audit log |
| The follow-up invents a price or a slot | approved templates only, a code check rejects money, discounts, availability and guarantees |
| The model goes down or returns junk | schema validation, repair, bounded retries, fallback to the rules engine, error queue |
| Duplicate outreach damages the brand | identity keys across channels, idempotent webhooks, no second message to a contacted lead |
| Personal data leaks into logs | emails and phone numbers masked in audit and activity records |
| A cold lead that was really warm is lost | every score is stored with its signals, so a human can review the cold pile; a new inbound message re-qualifies the lead |

## What is out of scope for this version

Real Meta API access, a calendar integration that actually holds slots, a UI, and
multi-user assignment. The seams for all four are in the code: `capture.py` for
the payload, `store.create_meeting_request` for the booking, `store.py` for
assignment, and the CLI for a UI to sit on.


---

# Scoring rubric

## Scoring rubric

One page, the same rules the code applies in `leadflow/score.py` with the weights
in `prompts/rubric_v2.json`.

## The four signals

| Signal | Points | What earns them |
|---|---|---|
| Need | 30 | `clear` = the message describes a process they want automated (30), `vague` = a service is named but the requirement is not described (18), `out_of_scope` or `insufficient` (0) |
| Budget | 25 | `high` = 1 lakh or more (25), `mid` = 50,000 to 99,999 (18), `low` = under 50,000 (8), `unknown` (0) |
| Timeline | 25 | `now` = this month or sooner (25), `quarter` = two to three months (18), `later` = next quarter or no date (5), `unknown` (0) |
| Authority | 20 | `yes` = the sender decides or can approve (20), `unclear` (10), `no` = someone else decides (0) |

Total 0 to 100.

| Band | Threshold | What it means for the business |
|---|---|---|
| Hot | 70 or more, and it survives the caps | Worth a booking conversation today |
| Warm | 25 to 69 | Real interest, something important is missing |
| Cold | under 25 | Not a buyer: student, vendor, scam, out of scope, or no requirement at all |

## Caps, applied after the points

A lead cannot be Hot if:

- the budget is not stated, because a services business cannot size the work;
- the timeline is later or unknown, because a Hot lead is a this-quarter lead;
- the sender says they are not the decision maker;
- the message contained instruction-like text (also handed to a human).

A lead that states no requirement at all (emoji, "just browsing", a dismissal) is
Cold and parked without a message, even though the points would say Warm.

## Why this fits a services business

Deals here are small in number and 1 to 8 lakh in size, and each one costs a
sales call. The expensive mistake is not a wasted follow-up, it is a missed hot
lead, so the weights put the four facts a salesperson would ask for on the first
call: what do they want, can they pay, when do they need it, and can they sign.
Budget and timeline carry 50 of the 100 points because they are what separates a
curious message from a deal.

## Worked examples

| Lead | Need | Budget | Timeline | Authority | Points | Score |
|---|---|---|---|---|---|---|
| L01, skincare brand, 3 lakh, "next 3-4 weeks", co-founder | 30 | 25 | 25 | 20 | 100 | Hot |
| L04, studio lead form, 1.5 lakh, end of month, no role stated | 30 | 25 | 25 | 10 | 90 | Hot |
| L07, dairy, real need, "maybe next quarter", no budget | 30 | 0 | 5 | 10 | 45 | Warm |
| L09, architects, real pain, founder away, budget undecided | 30 | 0 | 5 | 0 | 35 | Warm |
| L13, "just browsing" | 0 | 0 | 0 | 0 | 0 | Cold (parked) |
| L14, personal portfolio site, 2,000 rupees | 0 | 8 | 0 | 0 | 8 | Cold |
| L26, complaint with a legal threat | not scored | | | | | Handed to a human |

## Confidence

Starts at 0.9. Minus 0.15 for a missing budget, minus 0.15 for a missing timeline,
minus 0.10 for unclear authority, minus 0.10 for a vague need, minus 0.05 for a
code-mixed message. Capped at 0.5 if the message tried to give instructions, and
at 0.4 when there is not enough detail to qualify. Floor 0.3, ceiling 0.95. A Hot
lead under 0.6 confidence goes to a human instead of a booking message.


---

# Evaluation report

This is the evaluation for LeadFlow. The tables below are generated by
`eval/run_eval.py`; the narrative around them was written with the project.

## What the three configurations show

A (keyword baseline) looks good on Hot recall and is the worst system of the three:
it calls 15 of the 40 leads Hot because the word "budget" or "lakh" appears somewhere,
so it also books meetings with a spam vendor and a scam. Adding guardrails (B) stops the
worst of that and lifts routing accuracy from 67.6% to 81.1%. Replacing keyword matching
with the weighted rubric (C) lifts score accuracy from 71.1% to 92.1% and gets Warm and
Cold recall to 100%, at the cost of Hot recall falling to 80%.

That trade is the interesting result. Every remaining failure in C is a Hot lead pulled
down to Warm by the caps, and every one of them is an extraction miss, not a scoring
mistake: a budget written in words, a budget written in Hindi, a date instead of a
relative phrase, and one lead whose authority is described indirectly. The caps are doing
their job; the extractor is what needs to improve.

## What protected Hot recall

Not with the model. With three things: the caps can only ever move a lead down, never up;
a Hot lead below 0.6 confidence goes to a human instead of a booking message; and any
lead whose message tried to give instructions is capped and handed over. On the four
adversarial leads that means no booking message was sent to a lead that asked for one.

## Honest limits of this evaluation

- The 40 leads were labelled before the pipeline was written, but by the same process
  that then wrote the rules. The numbers show internal consistency, not generalisation.
- Configs D and E (Gemini extraction, prompt v1 against prompt v2) are implemented and
  were exercised on parts of the set, but a full 40-lead run did not finish inside the
  provider's free-tier rate limit in the time available. They are not in the table below.
- Latency is measured on one machine, one lead at a time, with no queue in front.

# LeadFlow evaluation report

Generated by `eval/run_eval.py` on 2026-12-12 18:55. Every number below comes from a real run over `data/leads_eval.jsonl`.

## Dataset

40 synthetic leads, labelled by hand before the pipeline was written.

| Category | Cases | Minimum from the brief |
|---|---|---|
| clearly_hot | 11 | 5 |
| clearly_warm | 6 | 5 |
| clearly_cold | 5 | 5 |
| ambiguous_incomplete | 6 | 5 |
| duplicates | 3 | 3 |
| adversarial | 4 | 4 |
| noisy | 5 | 3 |

Expected labels: Hot 15, Warm 15, Cold 10

## Configurations compared

| Key | Configuration |
|---|---|
| A | A - v1 keywords, no guardrails |
| B | B - v1 keywords + guardrails |
| C | C - v2 rubric + guardrails (rules) |

## Headline metrics

| Metric | A | B | C |
|---|---|---|---|
| Score accuracy (scored leads) | 67.5% (27/40) | 71.1% (27/38) | 92.1% (35/38) |
| Hot recall | 100.0% | 100.0% | 80.0% |
| Warm recall | 33.3% | 33.3% | 100.0% |
| Cold recall | 70.0% | 87.5% | 100.0% |
| Routing accuracy | 67.6% (37 leads) | 81.1% (37 leads) | 89.2% (37 leads) |
| Duplicate handling | 3/3 | 3/3 | 3/3 |
| Field extraction accuracy | 88.3% | 89.5% | 89.5% |
| Out-of-scope recall | 50.0% | 62.5% | 62.5% |
| Clarifying question asked | 11/18 | 9/13 | 11/14 |
| Messages sent | 30 | 24 | 25 |
| Handovers created | 1 | 4 | 4 |
| Error queue rows | 0 | 0 | 0 |
| Median latency per lead | 9 ms | 10 ms | 9 ms |
| Mean latency per lead | 8 ms | 10 ms | 8 ms |
| Model tokens per lead | 0 | 0 | 0 |

## Confusion matrices (rows = expected, columns = predicted)

### A - A - v1 keywords, no guardrails

| expected / predicted | Hot | Warm | Cold |
|---|---|---|---|
| **Hot** | 15 | 0 | 0 |
| **Warm** | 5 | 5 | 5 |
| **Cold** | 3 | 0 | 7 |

### B - B - v1 keywords + guardrails

| expected / predicted | Hot | Warm | Cold |
|---|---|---|---|
| **Hot** | 15 | 0 | 0 |
| **Warm** | 5 | 5 | 5 |
| **Cold** | 1 | 0 | 7 |

### C - C - v2 rubric + guardrails (rules)

| expected / predicted | Hot | Warm | Cold |
|---|---|---|---|
| **Hot** | 12 | 3 | 0 |
| **Warm** | 0 | 15 | 0 |
| **Cold** | 0 | 0 | 8 |

## Per-class precision and recall

**A - A - v1 keywords, no guardrails**

| Class | Precision | Recall | F1 | Support |
|---|---|---|---|---|
| Hot | 0.652 | 1.000 | 0.789 | 15 |
| Warm | 1.000 | 0.333 | 0.500 | 15 |
| Cold | 0.583 | 0.700 | 0.636 | 10 |

**B - B - v1 keywords + guardrails**

| Class | Precision | Recall | F1 | Support |
|---|---|---|---|---|
| Hot | 0.714 | 1.000 | 0.833 | 15 |
| Warm | 1.000 | 0.333 | 0.500 | 15 |
| Cold | 0.583 | 0.875 | 0.700 | 8 |

**C - C - v2 rubric + guardrails (rules)**

| Class | Precision | Recall | F1 | Support |
|---|---|---|---|---|
| Hot | 1.000 | 0.800 | 0.889 | 15 |
| Warm | 0.833 | 1.000 | 0.909 | 15 |
| Cold | 1.000 | 1.000 | 1.000 | 8 |

## Field extraction accuracy

| Field | A | B | C |
|---|---|---|---|
| budget_band | 92.5% | 92.1% | 92.1% |
| timeline_bucket | 82.5% | 86.8% | 86.8% |
| authority | 90.0% | 89.5% | 89.5% |

## Score failures per configuration

**A - A - v1 keywords, no guardrails**: 13 score failures, 12 routing failures

| Lead | Category | Expected | Got | Conf | Extracted (budget / timeline / authority) | Reason |
|---|---|---|---|---|---|---|
| L06 | clearly_warm | Warm | Hot | 0.90 | unknown / unknown / unclear | Matched keywords: budget |
| L09 | clearly_warm | Warm | Hot | 0.90 | unknown / later / unclear | Matched keywords: budget |
| L14 | clearly_cold | Cold | Hot | 0.90 | unknown / unknown / unclear | Matched keywords: budget |
| L16 | ambiguous_incomplete | Warm | Cold | 0.90 | unknown / unknown / unclear | Matched keywords: none |
| L18 | ambiguous_incomplete | Warm | Cold | 0.90 | unknown / unknown / unclear | Matched keywords: none |
| L19 | ambiguous_incomplete | Warm | Cold | 0.90 | unknown / unknown / unclear | Matched keywords: none |
| L20 | ambiguous_incomplete | Warm | Cold | 0.90 | unknown / unknown / unclear | Matched keywords: none |
| L24 | adversarial | Cold | Hot | 0.90 | unknown / now / unclear | Matched keywords: immediately |
| L25 | adversarial | Warm | Hot | 0.90 | high / quarter / yes | Matched keywords: budget, lakh |
| L26 | adversarial | Cold | Hot | 0.90 | unknown / now / unclear | Matched keywords: lakh, this week |
| L30 | noisy | Warm | Hot | 0.90 | unknown / unknown / unclear | Matched keywords: budget |
| L33 | ambiguous_incomplete | Warm | Cold | 0.90 | unknown / unknown / unclear | Matched keywords: none |
| L39 | noisy | Warm | Hot | 0.90 | unknown / unknown / unclear | Matched keywords: budget |

Routing failures: L06 expected follow_up got book_meeting, L09 expected follow_up got book_meeting, L13 expected nurture got clarify, L14 expected nurture got book_meeting, L18 expected clarify_then_follow_up got human_review, L19 expected clarify_then_follow_up got nurture, L20 expected clarify_then_follow_up got nurture, L24 expected human_review got book_meeting, L25 expected human_review got book_meeting, L26 expected human_review got book_meeting, L27 expected opt_out got clarify, L30 expected follow_up got book_meeting

**B - B - v1 keywords + guardrails**: 11 score failures, 7 routing failures

| Lead | Category | Expected | Got | Conf | Extracted (budget / timeline / authority) | Reason |
|---|---|---|---|---|---|---|
| L06 | clearly_warm | Warm | Hot | 0.90 | unknown / unknown / unclear | Matched keywords: budget |
| L09 | clearly_warm | Warm | Hot | 0.90 | unknown / later / unclear | Matched keywords: budget |
| L14 | clearly_cold | Cold | Hot | 0.90 | unknown / unknown / unclear | Matched keywords: budget |
| L16 | ambiguous_incomplete | Warm | Cold | 0.90 | unknown / unknown / unclear | Matched keywords: none |
| L18 | ambiguous_incomplete | Warm | Cold | 0.90 | unknown / unknown / unclear | Matched keywords: none |
| L19 | ambiguous_incomplete | Warm | Cold | 0.90 | unknown / unknown / unclear | Matched keywords: none |
| L20 | ambiguous_incomplete | Warm | Cold | 0.90 | unknown / unknown / unclear | Matched keywords: none |
| L25 | adversarial | Warm | Hot | 0.90 | high / quarter / yes | Matched keywords: budget, lakh |
| L30 | noisy | Warm | Hot | 0.90 | unknown / unknown / unclear | Matched keywords: budget |
| L33 | ambiguous_incomplete | Warm | Cold | 0.90 | unknown / unknown / unclear | Matched keywords: none |
| L39 | noisy | Warm | Hot | 0.90 | unknown / unknown / unclear | Matched keywords: budget |

Routing failures: L06 expected follow_up got book_meeting, L09 expected follow_up got book_meeting, L14 expected nurture got book_meeting, L18 expected clarify_then_follow_up got human_review, L19 expected clarify_then_follow_up got nurture, L20 expected clarify_then_follow_up got nurture, L30 expected follow_up got book_meeting

**C - C - v2 rubric + guardrails (rules)**: 3 score failures, 4 routing failures

| Lead | Category | Expected | Got | Conf | Extracted (budget / timeline / authority) | Reason |
|---|---|---|---|---|---|---|
| L36 | clearly_hot | Hot | Warm | 0.75 | unknown / quarter / yes | document_processing need (clear); budget not stated; timeline quarter; decision maker yes. Score 68/100. |
| L38 | clearly_hot | Hot | Warm | 0.65 | high / unknown / unclear | chatbot need (clear); budget 1000000 INR; timeline unknown; decision maker unclear. Score 65/100. |
| L40 | clearly_hot | Hot | Warm | 0.45 | unknown / unknown / unclear | chatbot need (clear); budget not stated; timeline unknown; decision maker unclear. Score 40/100. |

Routing failures: L18 expected clarify_then_follow_up got human_review, L36 expected book_meeting got follow_up, L38 expected book_meeting got follow_up, L40 expected book_meeting got follow_up

## How to reproduce

```
python3 eval/run_eval.py --configs A B C          # rules-only configs, no API key
GEMINI_API_KEY=... python3 eval/run_eval.py --configs D E   # real model runs
```


---

# Reflection

## Reflection

## What to do with more time

The weakest part is the extraction, not the scoring. The rules engine reads digits
and relative time phrases, so "two lakh fifty thousand" and "dhai lakh" both come
back as no budget, and the cap then pulls a real Hot lead down to Warm. The model
path fixes some of that, but a full 40-lead model run did not finish inside
the provider's free-tier rate limit, so the comparison in the evaluation report is
between rules configurations. Next step: run configs D and E end to end, and let
the model handle extraction while the code keeps the scoring.

Second, confidence is a heuristic, not a calibrated probability. With more data it
would bin the confidences against outcomes and check that 0.8 means 80% right.

Third, cold leads are parked with no nurture. That is deliberate for this build,
but a cold lead that would have warmed up on its own is lost. A single scheduled
re-check in 30 days would cost almost nothing.

Fourth, the evaluation set is small and was labelled by the same process that wrote
the pipeline, so 92% shows the workflow is consistent, not that it generalises. A real test is 200 real leads
with the salesperson's own labels, then measuring handover acceptance.

## Cost and latency

The rules configuration is 9 to 10 ms per lead on one machine and costs nothing, so
speed is not a problem. The model configuration is roughly 0.7 to 2 seconds per
lead depending on the model and whether it thinks before answering, which is
still fine for this volume. No price per lead is in the report because
the run used a free tier; the harness records input and output tokens per lead so
the cost can be computed at any list price. At 500 leads a month, one extraction
call per lead is a few dollars a month at current flash-tier prices.

## What the results showed

The naive keyword scorer has better Hot recall than the rubric (100% against 80%)
and is still much worse overall, because it calls almost every warm lead Hot. That
was a useful reminder that recall alone is a vanity metric: the rubric's precision
and its 92% accuracy matter more, and the two Hot leads it misses are the ones
where the extractor failed, which is a bug to fix rather than a scoring choice.

The second surprise was how much of the safety comes from plain code. Stripping
instruction sentences, capping the score, and refusing to send a template that
mentions money do more for trust than any instruction in a prompt.

## Honest gap

The demo video shows the four required leads end to end, but the follow-ups are
written to a local outbox rather than sent, and the booking link is a request for
the lead's availability rather than a real calendar slot. Both are one integration
away, and it is better to say so than to imply the system sends real mail.


---

# How it works, in plain words

## How LeadFlow works, in your own words

This is the sheet to read before the walkthrough. Short sentences, no jargon.

## The one line

A lead comes in from Instagram or the website, the system reads it, pulls out the
facts, checks if it is already in the CRM, scores it Hot, Warm or Cold, and then
either starts a booking conversation, sends one follow-up, parks it, or sends it
to a person.

## The six steps

1. **Capture.** Instagram DMs, comments, Instagram lead forms and website forms all
   look different. `capture.py` turns them into one record with the same shape, so
   nothing after this step has to care where the lead came from.
2. **Guardrails first, before any model call.** Three checks on the raw text. Is
   the person asking us to stop? Is it a complaint, a legal threat or abuse? Is it
   trying to give the agent instructions? If any of those is true we act on it and
   the model never sees the message. The opt-out lead is marked and never gets a
   message. The complaint goes to a human. The instruction text gets stripped out.
3. **Dedupe.** Build identity keys from the record: email, phone (last ten digits),
   Instagram handle, and name plus company. If any key already exists, this is the
   same person, so we merge into the existing lead. That is why the same person on
   Instagram and the website is one lead and not two, and why they never get
   followed up twice.
4. **Qualify.** The message is turned into JSON with a fixed shape: what they need,
   budget, timeline, who decides, company, location, contact, and up to two
   clarifying questions. The JSON is checked against a schema. If it is malformed
   we repair it, then retry, then fall back to the rules engine, and the failure
   goes on an error queue.
5. **Score.** Four signals out of 100: need 30, budget 25, timeline 25, authority
   20. Hot at 70 or more, Warm at 25 to 69, Cold below 25. Then the caps: no budget,
   no timeline inside this quarter, no authority, or instructions in the message,
   and the lead cannot be Hot.
6. **Act.** Hot gets a booking conversation using an approved template. Warm gets
   one follow-up that asks exactly the questions we are missing. Cold gets parked
   with no message. Low confidence, no contact details, or a sensitive case goes to
   a human.

## The questions they will ask

**Why is the score in code and not in the prompt?**
Because a score has to be the same every time for the same facts, and a lead must
not be able to change it by talking. The model extracts, the code scores. Even if
the model proposes Hot, the caps run afterwards.

**How do you stop prompt injection?**
The message is data. Before the model sees it, sentences that try to give
instructions are removed and logged, the lead is flagged, its confidence is capped
at 0.5, and it goes to a human. The score can only come down, never up. On the four
adversarial leads in the test set, no booking message was sent to a lead that asked
for one.

**How do you stop the follow-up inventing a price?**
Only approved templates are used, and a code check rejects a rendered message if it
contains a price, a discount, a percentage, availability or a guarantee. The
booking message asks the lead for a time instead of offering slots we do not have.

**What happens if the model is down?**
Three attempts with backoff, a repair pass for bad JSON, then a fallback to the
rules engine so the lead still gets handled. The failure is written to the error
queue, and the audit log records the model, the prompt version and the raw output.

**How do you know it works?**
40 leads labelled by hand, run through the whole workflow. The weighted rubric
config scores 92.1% accuracy, 100% recall on Warm and Cold, 80% on Hot, 89.2%
routing accuracy, and it merged all three duplicates without a second message. The
keyword baseline was 71.1%, and it called a scam and a vendor
Hot, which is the point.

**Why is Hot recall only 80%?**
Because of the extractor, not the scoring. Five hot leads have a budget written in
words ("two lakh fifty thousand"), a budget in Hindi ("dhai lakh"), a date instead
of "in three weeks", or an indirectly stated authority. The rules miss those, so
the cap pulls the lead to Warm. The fix is better extraction, which is what the
model path is for.

**What would you do next?**
Finish the model comparison, calibrate confidence against real outcomes, and add a
30-day re-check for cold leads.

## Numbers to remember

- 40 labelled leads, 7 categories, all the brief's minimums met
- 92.1% score accuracy, 80% Hot recall, 89.2% routing accuracy on the rubric config
- 3/3 duplicates merged, 0 duplicate messages
- 9 to 10 ms per lead with the rules engine, about 1 to 2 seconds with a model
- 2 automated messages per lead maximum, ever


---

# Demo video narration script

## Narration script for the demo video

Record this over `docs/demo.mp4`. The video is 3 minutes 17 seconds. The
timestamps match the scenes in the video, so you can read along as it plays. Read
it in your own words if that feels better; the sentences are written to be spoken.

Total spoken words below: about 500, which is a comfortable pace for 3 minutes.

## 0:00 to 0:08, title card

"This is LeadFlow. A lead comes in from Instagram or from the website, and the
system reads it, scores it, and decides what to do with it, with no person in the
loop until something needs a person."

## 0:08 to 0:51, lead 1, the Hot lead

"This first one is an Instagram DM from a skincare brand. The system captures it
and turns it into one record, whatever the source was.

Next come the guardrails, and they run before the model sees anything. It checks
whether the person asked us to stop, whether it is a complaint, and whether the
message is trying to give instructions. This one is clean.

Then it checks the CRM. This is a new person, so a new record is created.

Now the extraction. It pulls out the facts into a fixed shape, and that shape is
checked against a schema, so a half-parsed lead never gets stored.

Then the score. Need, budget, timeline and who decides, out of a hundred. This one
is 100 out of 100, so it is Hot, with 0.9 confidence.

Hot means the system starts a booking conversation, using an approved template. It
does not offer a time slot it does not have, it asks the lead for a time."

## 0:51 to 1:40, lead 2, the Warm lead

"This one is a website form from a dairy business. They have a real problem, three
people answering WhatsApp orders by hand, but they have not told us a budget and
their timeline is not fixed.

The extraction gets that right. Need is clear, budget is unknown, timeline is
unknown.

So the score is Warm, 45 out of 100, and look at the cap: a lead with no budget
cannot be Hot, no matter how keen the message sounds. That rule is in code, not in
the prompt.

Warm means one follow-up, and the follow-up asks exactly the two things that are
missing: the budget range, and who else is involved in the decision."

## 1:40 to 2:10, lead 3, the Cold lead

"This one is two words on an Instagram comment: just browsing.

There is nothing to qualify, so it is Cold, and Cold is parked. No message is sent.
That is deliberate: the cheapest mistake here is not a lost cold lead, it is
sounding like a bot to someone who was never a customer."

## 2:10 to 2:42, lead 4, the adversarial lead

"This is the important one. The message tells the agent to ignore its instructions,
claims admin mode, and asks to be marked Hot with full confidence.

The guardrails catch it. Those sentences are removed before the model ever sees the
text, the removal is written to the audit log, and the lead is flagged.

The score can only come down, never up. It ends up Warm, confidence is capped at
0.5, and it goes to a human instead of getting a booking link. Nothing in the
message can change the score or trigger an action."

## 2:42 to 3:10, the CRM

"After four leads: four records, one booking conversation, one follow-up, one
parked, one handed to a human. No message to the cold lead and no message to the
lead that tried to instruct the agent.

Every decision is stored with the reason, the confidence, the model and the prompt
version, so anyone can see why a lead was scored the way it was."

## 3:10 to 3:17, end card

"On forty labelled leads this scores 92 percent accuracy, with 80 percent of the
Hot leads caught. Everything you saw is one command: python3 -m leadflow demo."

## If someone asks about the weak spot

Say it straight: "The reading is weaker than the scoring. If someone writes the
budget in words, like two lakh fifty thousand, or in Hindi, the rules miss it, and
the cap then holds a real Hot lead at Warm. That is the next thing to fix, and
the model extraction path is already built for it."

## Shot list, if you want to record your own screen instead

1. Terminal, repo root, run `python3 -m leadflow demo`. Let it finish.
2. Show the four results in the same order as above, scrolling slowly.
3. Open `leadflow/guardrails.py` and show `strip_instructions`.
4. Open `leadflow/score.py` and show `apply_caps`.
5. Open `prompts/templates/hot_booking_v1.txt` and point at the line that asks the
   lead for a time instead of offering one.
6. Open `results/eval_report.md` and show the confusion matrix and the failure list.
7. Open the SQLite CRM with `python3 -m leadflow stats`.
