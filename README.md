# BountyFit Agent — Merry Shipmas (prep, not submitted)

Paste any bounty/hackathon text → get the deadline converted to WIB,
eligibility red flags, a GO / MAYBE / NO-GO score, a checklist, and an
`.ics` calendar file with reminders. Built for a phone-only, free-entry,
no-deposit, no-KYC-without-permission builder in Indonesia. As a Fetch.ai
agent it speaks the Agent Chat Protocol, so it is usable from ASI:One.

## Status (14 Dec 2026)
- ✅ Local prototype works, **84 unit tests pass** (65 core + 19 agent)
- ✅ `agent.py` deploy-ready (Chat Protocol ack + ack-handler, hosted &
  mailbox modes); `hosted_agent.py` single-file paste-ready bundle
- ⏳ NOT signed up, NOT deployed to Agentverse, NOT submitted anywhere
- Next steps need Jeki's OK first — see `CHECKLIST.md`

## Merry Shipmas facts used
- Deadline: **19 Dec 2026 23:59 PT = 20 Dec 2026 14:59 WIB** (verified conversion)
- Headline pool $10k / 18 places, but only ~$6,005 cash + $1,500 credits
  could be verified item-by-item — **do not promise the full $7k cash figure**
  that some summaries claim. Re-verify the prize table on the official
  challenges page before submitting.
- Main track: **Fetch.ai** — agent on Agentverse + Agent Chat Protocol,
  usable from ASI:One, public repo, demo video of it working in ASI:One
  ($1,500: 1st $1,000 / 2nd $500 per local research note)
- Stackable: Open build ($5 + People's Choice / Community Cup / Judge
  chances), Shelled AI power-up ($700) — confirm stacking rules officially
- Skipped: Nebius (credits only), Linq (iMessage / iPhone required)
- Sources checked 14 Dec 2026: NERDCONF invite (claw.beehiiv.com/p/merry-shipmas —
  kickoff 12 Dec, runs through 19 Dec, merryshipmas.com), local research note
  `goals/make-fun-bounty-entries/hidden_files/bounty-hunt-2026-12-14-morning.md`.
  Official challenges page itself still needs a direct read at signup time.

## Run it locally (no install, stdlib only, no API key)
```bash
python3 bountyfit.py --file examples/sample-bounty.txt --title "Merry Shipmas Fetch.ai" --ics deadline.ics
python3 bountyfit.py "Prize \$500, free entry, deadline Dec 30, 2026 11:59 PM PT"
python3 bountyfit.py --file examples/sample-bounty.txt --json
python3 agent.py --demo     # same logic through the agent chat wrapper
python3 agent.py --check    # is uagents installed? (deploy-time only)
python3 -m unittest discover -s tests -v   # 84 tests
```
Sample input/output: `examples/sample-bounty.txt` → `examples/sample-output.txt`
(snapshot; "days left" changes daily). Replies compute locally in well
under a second — no LLM call, so no API key and no per-message cost.

## Deploy path A — Agentverse hosted (recommended, phone-friendly)
Needs Jeki's OK + Agentverse signup first (CHECKLIST.md). No server,
no install; Agentverse runs the agent and ASI:One can chat with it.
1. Sign up / log in at agentverse.ai with the usual Gmail.
2. **Agents → + Launch an Agent → Create an Agent → Blank Agent**
   (or Skeleton Agent).
3. Open the **Build** tab, delete the template, paste the whole of
   **`hosted_agent.py`** (single file — core logic inlined, hosted mode
   `Agent()` no seed/mailbox + `agent.run()` under __main__ guard, per official hosted example).
4. Click **Start**, read the logs: agent should start and publish the
   `AgentChatProtocol` manifest with no traceback.
5. Fill the agent profile/README (name BountyFit, what it does, example
   prompt below) so it is discoverable — ASI:One routing uses this.
6. Test in ASI:One chat (see test prompts), screenshot proof.

If `bountyfit.py`/`agent.py` change, regenerate the bundle first:
`python3 build_hosted.py` (a test fails if the bundle is stale).

## Deploy path B — mailbox agent (local/server, fallback)
Only if hosted is unavailable. Needs a machine that stays online.
```bash
pip install -r requirements-agent.txt   # uagents==0.25.5 (Chat Protocol 0.3.0)
cp .env.example .env                    # set AGENT_SEED yourself, never commit it
set -a; . ./.env; set +a
python3 agent.py                        # mailbox=True, publish_agent_details=True
```
Then open the Agent Inspector link printed in the logs →
**Connect → Mailbox**, and confirm it appears under My Agents with a
Mailbox tag. Seed = agent identity: same seed = same address; keep it
secret like a password, never in git/chat.

## ASI:One test prompts (also the demo-video script)
1. `help` → greeting + what to paste
2. `example` → sample bounty + GO report, deadline `2026-12-20 14:59 WIB`
3. Paste a real bounty text (prize + deadline + rules) → verdict report
4. `Students only, deposit required. Prize $5,000. Deadline Dec 30, 2026 11:59 PM PT.`
   → **NO-GO** (shows the red-flag logic, not just happy path)
Video: open ASI:One → find/chat BountyFit → prompts 2–4 → show the WIB
deadline + verdict on screen. Keep it under ~2 minutes, no cuts hiding
a failed reply — if a reply fails, fix and re-record.

## Troubleshooting (deploy time)
- **No reply in ASI:One:** agent not Started / crashed in Build logs;
  profile description too vague for routing — add "bounty hackathon
  deadline WIB eligibility GO NO-GO" keywords; wait a minute after Start.
- **ImportError in hosted editor:** template leftovers above the paste,
  or a partial paste — re-paste the whole `hosted_agent.py` file.
- **Mailbox agent unreachable:** process stopped, seed changed (new
  address), or Inspector Connect→Mailbox step skipped.
- **Wrong deadline:** text had no timezone → BountyFit assumes WIB and
  says so in the report; always verify on the official page.

## How it scores
Starts at 50. Prize size and days left add points; KYC (−25), deposit
(hard NO-GO), student-only (hard NO-GO), country restriction (hard NO-GO),
PC/iPhone required (−25), wallet signing (−10), in-person/travel or
team-required (−35), US-bank/check-only payout (hard NO-GO) and
credits-only prizes (−15) subtract. Hidden costs (stake-to-enter,
winner processing fee, gas fee, paid subscription) are hard NO-GO. Free entry, no-KYC, online, crypto payout add points.
GO ≥ 65, MAYBE 45–64, NO-GO < 45 or any hard blocker / past deadline.
Deadline parser handles EN + Indonesian month names, WIB/WITA/WIT, PT/ET/
UTC/CET/IST etc., `20/12/2026` day-first, and flags when it had to assume WIB.

## Files
- `bountyfit.py` — core logic + CLI (parser, scoring, checklist, .ics)
- `agent.py` — Fetch.ai uAgent + Agent Chat Protocol wrapper
  (hosted/mailbox modes, import-guarded, `--demo`/`--check`)
- `hosted_agent.py` — GENERATED single-file bundle for Agentverse paste
- `build_hosted.py` — regenerates `hosted_agent.py`
- `tests/test_bountyfit.py` (65) + `tests/test_agent.py` (19)
- `examples/` — sample bounty input + snapshot output
- `requirements-agent.txt` / `.env.example` — mailbox path only
- `CHECKLIST.md` — signup/submit checklist + what needs Jeki's permission
- `DRAFT-EMAIL-PAYOUT.md` — draft questions to hey@nerdconf.com (NOT sent)

## Plan
15–17 Dec build/polish + deploy agent · 18 Dec feedback from first users ·
19 Dec submit (a day early, WIB) · deadline 20 Dec 14:59 WIB.
