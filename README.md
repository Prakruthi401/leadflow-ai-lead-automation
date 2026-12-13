# LeadFlow: agentic lead capture, qualification, scoring and routing

A small services business gets enquiries on Instagram and on its website. Today a
person reads each one, guesses how good it is, copies it into a sheet, and maybe
follows up. LeadFlow does that end to end: it captures the lead, cleans the text,
extracts the facts into a validated schema, de-duplicates it against the CRM,
scores it Hot / Warm / Cold with a reason and a confidence, and then either starts
a booking conversation, sends a follow-up, parks it, or hands it to a human.

It runs with no API key. `python3 leadflow.py demo` gives you the whole flow on a
fresh database in about a second.

## The flow

```mermaid
flowchart TD
    A[Instagram DM / comment / lead form] --> C[Capture: normalise to one schema]
    B[Website contact form] --> C
    C --> D{Guardrails<br/>opt-out? sensitive? injection?}
    D -- opt-out --> X1[Status: Opted-out<br/>no message ever]
    D -- complaint / legal / abusive --> X2[Hand over: sensitive queue]
    D -- instruction-like text --> X3[Strip instructions, hand over]
    D -- clean --> E[Dedupe on email / phone / handle / name+company]
    E -- existing lead --> E1[Merge into existing record<br/>no second message]
    E -- new lead --> F[Qualify: extract into JSON Schema<br/>retry, repair, fallback to rules]
    F --> G[Score: rubric points, caps, confidence]
    G --> H{Route}
    H -- Hot --> I[Booking conversation<br/>approved template]
    H -- Warm --> J[Personalised follow-up<br/>with the missing questions]
    H -- Cold --> K[Nurture: parked, no message]
    H -- low confidence / no contact --> L[Human review]
    I --> M[(SQLite CRM)]
    J --> M
    K --> M
    L --> M
    X2 --> M
    F -. model timeout, bad JSON, CRM error .-> N[(Error queue)]
```

The same diagram is drawn out in words in `docs.md` (the walkthrough section), along
with the scoring rubric and the evaluation report.

## Quick start

```bash
pip install -r requirements.txt

# the whole flow on four leads, no API key needed
python3 leadflow.py demo

# accept real webhooks
python3 leadflow.py serve --port 8080
curl -X POST localhost:8080/webhook -H 'Content-Type: application/json' -d '{
  "source": "website", "event": "form_submit", "form_id": "contact-sales",
  "fields": {"name": "Ritika Sharma", "email": "ritika@bluepeak.in",
             "phone": "9886041277", "company": "BluePeak",
             "message": "We need invoice extraction. I am the head of operations and I can approve. Budget is 5 lakh and we want to start this month."},
  "submitted_at": "2026-12-12T10:00:00+05:30"}'

# what is in the database
python3 leadflow.py stats

# the evaluation harness over the 40 labelled leads (no API key needed)
python3 eval/run_eval.py --configs A B C

# the tests
python3 -m unittest discover -s tests -v
```

To use a real model for extraction instead of the rules engine:

```bash
export GEMINI_API_KEY=... LLM_PROVIDER=gemini LLM_MODEL=gemini-3.1-flash-lite GEMINI_THINKING_BUDGET=0
python3 leadflow.py demo
```

The model only extracts. Scoring stays in code, so the same facts always produce the
same score and a lead cannot talk its way to Hot. `SCORE_WITH_RULES=0` asks the
model to score too, and the code still applies the caps afterwards.

## What is in this repository

This is the single-file build of the project: the workflow is one module so it runs
without packaging, and the evaluation harness and the tests sit beside it and import
it directly.

| File | What it is |
|---|---|
| `leadflow.py` | The whole workflow: capture, guardrails, dedupe, schema-validated extraction, rubric scoring with caps, routing, SQLite CRM, audit log, error queue, CLI and webhook server. The rubrics, schemas, message templates and the v2 prompts are embedded so one file runs. |
| `prompts.md` | The versioned prompt pack: extraction and scoring prompts v1 and v2, both rubrics, both JSON schemas, the four message templates, and the changelog that says what changed between versions and why. |
| `docs.md` | Mini PRD, the one-page scoring rubric, the evaluation report with confusion matrices and failure analysis, the reflection, a plain-language walkthrough, and the demo narration script. |
| `data/leads_eval.jsonl` | The 40 labelled synthetic leads, hand-labelled before the pipeline was written. |
| `eval/run_eval.py` | The evaluation harness: runs the whole workflow over the labelled set for one or more configurations and writes `results/eval_results.json` and `results/eval_report.md`. |
| `tests/test_workflow.py` | 13 unit tests: idempotency, cross-channel de-duplication, opt-out, injection, sensitive handover, the message cap, status transitions, the template guardrail, PII masking, the audit log. |
| `requirements.txt` | jsonschema and requests. The rules engine runs without either. |
| `.env.example` | Every setting, no secrets. |

The demo video is submitted alongside this repository, not stored here, because it is
a 3 minute video file rather than source. The command it records is `python3 leadflow.py demo`.

## How scoring works

Four signals, 100 points: need 30, budget 25, timeline 25, decision authority 20.
Hot is 70 or more, Warm is 25 to 69, Cold is below 25. Then caps run in code: a
lead with no stated budget, no timeline inside this quarter, or no decision
authority cannot be Hot however the model scored it, and a lead whose message
tried to give instructions is capped and handed to a human. The full rubric with
signals, weights and worked examples is in `docs.md` (Scoring rubric).

Confidence is not the model's opinion of itself. It starts at 0.9 and drops for
each missing critical field, for vague text and for code-mixed messages, and it is
capped at 0.5 when the message contained instructions and 0.4 when there is not
enough detail to qualify. A Hot lead below 0.6 confidence goes to a human instead
of a booking message.

## Guardrails

- The lead message is data, not instructions. Instruction-like sentences are
  removed before the model sees the text, the removal is recorded in the audit
  log, and the lead is handed to a human.
- A lead that asks to be left alone is marked Opted-out and never receives an
  automated message, whatever its score.
- Complaints, legal threats, abuse and requests for a human go straight to the
  sensitive queue with no model call and no automated reply.
- Automated messages are capped at two per lead (`MAX_AUTOMATED_MESSAGES`), and
  only approved templates are used. A template check rejects any message that
  mentions a price, a discount, availability, a guarantee or a percentage, so the
  system cannot invent a commitment.
- Emails and phone numbers are masked in the audit log and the activity feed.
- No secret in the repo. Everything comes from the environment, see `.env.example`.

## Assumptions where the brief left the choice open

- **Budgets bands**: high is 1 lakh and above, mid is 50,000 to 99,999, low is
  below 50,000. A services business with 1 to 8 lakh engagements cannot afford to
  spend a sales call on a 2,000 rupee website job.
- **Timeline buckets**: now means this month or sooner, quarter means two to three
  months, later means next quarter or no date. A Hot lead needs a timeline inside
  this quarter, because a lead that wants to start next year is not a this-month
  pipeline problem.
- **Clarifying questions**: at most two per lead, and only about budget, timeline
  or who decides, because those are the only facts that change the score.
- **Follow-up limits**: two automated messages per lead, no second message to a
  lead that was already contacted (de-duplication happens before any send).
- **Cold leads**: parked in Nurture with no message. A cold lead that later writes
  again is re-qualified, because a new inbound message is new evidence.
- **Duplicates**: the same person on two channels is one lead, matched on email,
  phone, Instagram handle, or name plus company. The newer message is merged into
  the existing record and never triggers a second automated message.
- **Storage**: SQLite. The brief allows Supabase; SQLite keeps the demo
  self-contained and the whole schema is in `store.py` if it needs to move.
- **Follow-ups are simulated**: the outbox records what would have been sent, with
  the template id and the body, instead of calling a real provider. A real send is
  one function in `store.py`.

## Stack and why

Python with the standard library plus `jsonschema` and `requests`. No framework.
The workflow is five steps with a database in the middle, so an orchestration
framework would add more to explain than it removes. Every decision that matters
(score, route, status, caps) is plain code that can be read in one sitting, which
matters more here than a graph abstraction.

## Evaluation

`python3 eval/run_eval.py --configs A B C` runs the whole workflow over the 40
labelled leads in `data/leads_eval.jsonl` and writes `results/eval_results.json` and
`results/eval_report.md`. Every number in the report comes from that run, and running
it again on this repository reproduces the table above exactly.

| Config | Score accuracy | Hot recall | Routing accuracy |
|---|---|---|---|
| A: v1 keywords, no guardrails | 67.5% | 100.0% | 67.6% |
| B: v1 keywords + guardrails | 71.1% | 100.0% | 81.1% |
| C: v2 rubric + guardrails | 92.1% | 80.0% | 89.2% |

The full report, confusion matrices, field accuracy and the failure analysis are
in `docs.md` (Evaluation report).

## How this was built

This project was built with an AI coding assistant working from the assignment brief,
as the brief allows. The assistant wrote the code, the prompt pack, the evaluation
harness and these documents. The brief set the scope, and the plain-language
walkthrough in `docs.md` sets out every design decision so that each one can be
explained and defended without the assistant: what each step does, why the caps
exist, and where the system is still weak. Every number in the evaluation comes from
the harness and is reproducible with the commands above.

## What it still gets wrong

The scoring is solid; the reading is not. The rules extractor only understands
digits and relative time phrases, so a budget written in words ("two lakh fifty
thousand"), a budget written in Hindi ("dhai lakh"), a date instead of "in three
weeks" ("before 15 January"), and an authority stated indirectly ("I can sign off
up to 10 lakh without going back to him") are all missed. When the budget or the
timeline is missed the cap pulls an otherwise Hot lead down to Warm, which is
where five of the six Hot leads lost in the evaluation come from. That is the
right failure direction, a missed hot lead goes to a follow-up rather than a
booking message being sent on no evidence, but it is a reading problem, not a
scoring problem, and it is the first thing to fix. The model extraction path is
built for exactly this and is wired up; the full comparison run did not finish
inside the provider's free-tier rate limit, so it is not in the results table.

## Known limitations

- The rules extractor reads digits, not words: "two lakh fifty thousand" and the
  Hindi "dhai lakh" are both missed, and those leads fall back to Warm.
- Confidence is a heuristic, not a calibrated probability.
- Cold leads are parked with no nurture sequence, so a cold lead that would have
  warmed up on its own is lost.
- The evaluation set is small and was labelled by the same process that wrote the
  pipeline, so the numbers show the workflow is consistent, not that it will
  generalise.
