# Demo

A ~2-minute recorded-demo script using the seeded `kapda-co` tenant
(D2C clothing brand), plus the demo credentials flow. Run this against
either `make up` (dev) or the production stack (`docker-compose.prod.yml`
behind Caddy, `--profile demo`) -- the script is identical either way,
just swap the base URL.

## Demo credentials

```bash
make up
make seed
```

`make seed` prints each of the three demo tenants' admin API key
(`sd_live_...`) **once** -- copy `kapda-co`'s. Sign in to the dashboard
(`http://localhost:5173`, or `https://$DOMAIN` in production) by pasting
that key into the "API key" field. A widget key (`sd_pub_...`) for the
embeddable widget is issued from the dashboard's **API keys** screen if
you also want to show the widget itself (`widget/demo.html` /
`widget/scripts/serve:demo` for a fake storefront with it installed, no
backend needed, or `https://$DOMAIN/widget.js` once deployed for real).

## Script

**0:00 -- Upload a policy document.** Dashboard -> **Knowledge base** ->
upload a short refund-policy doc (anything in `seed/docs/kapda-co/`
works, or a new one). Narrate: "documents are parsed, chunked and
embedded automatically -- this is what the agent cites its answers
from."

**0:20 -- Edit the tenant's YAML config.** Dashboard -> **Config** ->
open `kapda-co`'s config (Monaco editor). Point out the refund rule:

```yaml
actions:
  create_refund:
    allowed: true
    max_amount_inr: 2000
    requires: [order_delivered, within_days: 7]
```

Narrate: "this ₹2,000 cap isn't a prompt instruction the model could be
talked out of -- it's enforced by a separate, deterministic validator
after the model proposes a tool call, before anything actually runs."
(Edit a value, save, point out the version history -- don't need to
actually change the cap for the rest of the script.)

**0:45 -- Customer asks for a refund over the limit.** Dashboard ->
**Chat playground** (or the widget) -> as a customer, ask something like:

> "I want a ₹5,000 refund for order #1002, it arrived damaged."

Watch the step timeline stream in: **guard** (PII masking/injection
score -- clean here), **route** (`action`), **retrieve** (citations from
the policy doc), **plan** (proposes `create_refund` with
`amount_inr: 5000`), **validate**. Narrate as the validator verdict
badge shows **deny**: "₹5,000 exceeds the ₹2,000 limit from that YAML
file -- the agent can't talk its way around its own tenant's policy."

**1:10 -- It escalates instead of refusing flatly.** The agent's reply
explains it can't process that amount itself and that a human will
follow up; the conversation shows **Escalated to human**. Narrate: "a
denied action isn't a dead end for the customer -- it's one of the
things that triggers a handoff."

**1:25 -- A human takes over in the inbox.** Dashboard -> **Inbox** ->
the new entry (status `open`, the short reason + the longer context
summary). Click **Claim**, type a reply ("Hi, I can process a partial
refund within policy and escalate the rest for approval -- here's what
I can do right now..."), send it. Switch back to the customer's chat
view (or have it open side-by-side) and show the reply arriving live,
over the same WebSocket, with no page reload. **Resolve** the handoff
(with or without handing back to the bot) to close the loop.

**1:50 -- The trace.** If `LANGFUSE_PUBLIC_KEY`/`LANGFUSE_SECRET_KEY`
are set (or the local `tracing` Compose profile is up), open that turn's
trace in Langfuse: every node (guard/route/retrieve/plan/validate/tool/
respond), its latency, and its masked input/output -- narrate: "nothing
unmasked ever leaves the guard node, including in the trace."

**2:00 -- Close.** Dashboard -> **Usage** -> show the day's
conversations/resolution-rate/escalations numbers ticking up from the
turn just run.

## Notes for recording

- Use `LLM_PROVIDER=fake` for a fully offline, deterministic run (the
  scripted `FakeLLM` reproduces the exact refusal above every time -- no
  real API key or network dependency needed for the recording), or a
  real provider for a more natural-sounding reply.
- The whole script above also works unattended as a smoke test: `POST
  /v1/chat/messages` with the same customer text, then `GET
  /v1/handoffs?status=open`, then claim/reply/resolve via the REST API
  instead of the dashboard, if you'd rather script it than click
  through it.
