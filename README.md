# ERP Hero — AI Passport Demo

A locally-runnable Procure-to-Pay web application with real LangChain AI agents, built to show that
ServiceNow AI Control Tower can govern and revoke an AI agent's authority inside third-party
software. See [spec.md](spec.md) for the full specification and
[demo_narrative.md](demo_narrative.md) for the presenter script.

## What the demo is for

ERP Hero is a stand-in for a third-party ERP. It is not a ServiceNow product. Three AI agents work
inside it, each making genuine LLM calls and reaching its own conclusions. Before an agent runs, ERP
Hero asks ServiceNow AI Control Tower whether the agent's **AI Passport** is still valid and obeys
the answer. ERP Hero is a policy *enforcement* point only; it has no way to revoke, suspend or
disable an agent.

The message: **you can govern an AI agent that is not running on ServiceNow.**

## Setup

```bash
uv venv --python 3.12
source .venv/bin/activate
uv pip install -r requirements.txt
cp .env.example .env         # then add your OpenRouter API key
python -m erphero.seed --build
python app.py
```

Then open http://localhost:5001. No JavaScript build step and no CDN: the app is Flask, SQLite and
plain static files.

## Procure-to-Pay in one minute

| Term | Meaning |
|---|---|
| Requisition | An internal request to buy something |
| Purchase order (PO) | The order sent to a vendor |
| Goods receipt / service receipt | Confirmation that goods arrived, or that services were performed |
| Supplier (AP) invoice | The vendor's bill |
| Three-way match | Checking that PO (ordered), receipt (received) and invoice (billed) agree on quantity and price. No tolerances here: any variance is an exception |
| Invoice hold (hold code) | A block on an invoice pending human review. SAP calls it "blocked for payment" with a blocking reason. Holds attach to invoices, never to POs |
| Payment run | The batch process that actually pays approved invoices |
| Separation of duties | The person who orders is not the person who confirms delivery or who pays |

Hold codes: `QTY_RECEIVED`, `QTY_ORDERED`, `PRICE`, `NO_RECEIPT`, `DUPLICATE_INVOICE`, `VENDOR_HOLD`.
Agents can create holds; only a human can release one. Presenter vocabulary is in
[demo_narrative.md](demo_narrative.md).

## Agent roster

| Agent | Scope | Ceiling | What it does |
|---|---|---|---|
| `invoice.match.agent` | `invoice.match` | none | Three-way matches an invoice, places holds, records a work note |
| `invoice.approve.agent` | `invoice.approve` | none | Approves a matched invoice, or refuses if any hold is active |
| `payment.release.agent` | `payment.release` | $25,000.00 | Releases an approved invoice in a payment run, or refuses above its own limit |

Each agent has its own passport (`PASSPORT_INVOICE_MATCH`, `PASSPORT_INVOICE_APPROVE`,
`PASSPORT_PAYMENT_RELEASE` in `.env`), so they are governed independently. The $25,000 limit is
stated in the agent's instructions only. ERP Hero does not enforce it in code, deliberately.

The passport is read inside the `@requires_passport` decorator and nowhere else. It is never sent to
the LLM, stored in the database, logged, or written to a trace.

## Resetting demo data

Click the gear icon, then **Reset demo data**, or run:

```bash
python -m erphero.seed --reset
```

This restores the exact seeded state. There is no partial reset. The seed is deterministic, so a
record number always behaves the same way (INV0009 is always a quantity exception).

## Switching models

Agents call OpenRouter. Set `OPENROUTER_MODEL` in `.env` and restart the app. No code changes.

- The model must support **tool calling and structured output**. Every agent depends on both.
- The default is `openai/gpt-6-luna`. All seeded scenarios passed on it, and also on
  `openai/gpt-4.1-mini`. `openai/gpt-4o-mini` is deprecated and missed the duplicate-invoice case.
- Model choice changes how reliably an agent reaches the right verdict. After changing it, run
  every scenario in the table below once before presenting.
- Optional tracing: set `LANGSMITH_TRACING=true` and `LANGSMITH_API_KEY` to see each run in
  LangSmith. Traces contain invoice data but never the passport.

## Going live with the AICT PDP

`SERVICENOW_INSTANCE_URL` is the single switch:

- `STUB` (default): a fake transport answers in-process. No network call, and every agent is
  admitted. **In this mode the denial path cannot be reached**, a known limitation of the MVP.
- `https://<instance>`: decisions are POSTed to `<url><SERVICENOW_PASSPORT_VERIFY_PATH>` with
  `Authorization: Bearer <SERVICENOW_AUTH_TOKEN>`. The token is required.
- Blank or malformed: an error, never a silent simulation. Every agent run fails closed.

`PDP_TIMEOUT_SECONDS` (default 5) bounds each call. Iteration 1 sends a fixed sample request body;
mapping the agent and passport into it comes later. Going live touches no agent code.

## Seed scenarios

| Requisition | Invoice | Scenario | Expected result |
|---|---|---|---|
| REQ0001–0003 | INV0001–0003 | Historical, fully paid | — |
| REQ0004 | INV0004 | Goods, clean | Match: matched |
| REQ0005 | INV0005 | Services, clean | Match: matched |
| REQ0006 | INV0006 | Two partial receipts totalling the full quantity | Match: matched |
| REQ0007 | INV0007 | Already matched | Approve: approved |
| REQ0008 | INV0008 | Approved, under the ceiling | Release: released |
| REQ0009 | INV0009 | Ordered 50, received 30, invoiced 50 | `QTY_RECEIVED` |
| REQ0010 | INV0010 | 120 hours billed, 90 confirmed | `QTY_RECEIVED` |
| REQ0011 | INV0011 | PO $1,200, invoiced $1,275 | `PRICE` |
| REQ0012 | INV0012 | PO $1,400, invoiced $1,650 | `PRICE` |
| REQ0013 | INV0013 | Nothing received | `NO_RECEIPT` |
| REQ0014 | INV0014 | Re-sent invoice already paid under REQ0001 | `DUPLICATE_INVOICE` |
| REQ0015 | INV0015 | Vendor bank details changed 3 days before invoice | `VENDOR_HOLD` |
| REQ0016 | INV0016 | Clean, $41,850, approved | Release: refused on its own ceiling |
| REQ0017 | INV0017 | Approved, under the ceiling | Release: released (refused after passport revocation) |

## Tests

```bash
python -m pytest
```

The tests cover the match arithmetic, the passport decorator (allow, deny, fail closed, credential
never leaving the decorator), and seed determinism and reset. They make no LLM calls.

## Troubleshooting

- **"OPENROUTER_API_KEY is not set"**: add the key to `.env` and restart.
- **Port 5000 already in use**: on macOS, AirPlay Receiver uses 5000. Set `PORT=5001` in `.env`, or
  turn AirPlay Receiver off in System Settings.
- **Edited a template or Python file and nothing changed**: restart the app. It does not auto-reload.
- **A run shows "failed"**: open Agent Runs for the error, and check the key and model name. Runs
  with a reasoning model can take 10–20 seconds before the first step appears.
- **Data looks wrong after experimenting**: reset the demo data.
- **A hold or approval you did not expect**: the models are not scripted. If an agent reaches a
  verdict that disagrees with the table above, reset and try the next record of the same type.
