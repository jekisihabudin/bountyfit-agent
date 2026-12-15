#!/usr/bin/env python3
"""BountyFit — Fetch.ai uAgent with the Agent Chat Protocol (ASI:One usable).

STATUS: deploy-ready code, NOT deployed. No signup/deploy has been done;
that needs Jeki's go-ahead (see CHECKLIST.md). Two deploy paths:

1. HOSTED (recommended, phone-friendly): paste `hosted_agent.py` (single
   file, core logic inlined) into the Agentverse hosted editor
   (Agents -> + Launch an Agent -> Blank/Skeleton -> Build tab -> Start).
   Hosted agents use `Agent()` no seed/mailbox + agent.run() guard.
2. MAILBOX (local/server): `pip install -r requirements-agent.txt`, set
   AGENT_SEED in the environment (never commit it), run `python3 agent.py`,
   then connect via the Agent Inspector link -> Connect -> Mailbox.

Chat Protocol notes (verified against Fetch.ai docs, 14 Dec 2026):
- Imports: uagents.Agent/Context/Protocol +
  uagents_core.contrib.protocols.chat (ChatMessage, ChatAcknowledgement,
  TextContent, EndSessionContent, chat_protocol_spec).
  AgentChatProtocol 0.3.0 with uagents 0.25.5.
- Every incoming ChatMessage must be acknowledged, and a
  ChatAcknowledgement handler must be registered (spec requirement).
- ChatMessage(timestamp=..., msg_id=uuid4(), content=[TextContent(...)])
  is the explicit form; timestamp/msg_id have defaults in 0.3.0 but
  passing them works across versions.

`handle_text()` is pure stdlib (via bountyfit.py) so `--demo` and the
unit tests work without uagents installed. The reply is computed
locally in well under a second — no LLM/API key needed.
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timezone
from uuid import uuid4

from bountyfit import analyze, format_report

AGENT_NAME = os.getenv("AGENT_NAME", "bountyfit")
MAX_INPUT_CHARS = 12_000  # pasted bounty pages can be huge; cap the work

HELP_TEXT = (
    "👋 I'm BountyFit. Paste any bounty/hackathon text (prize, deadline, "
    "rules) and I'll reply with:\n"
    "• deadline converted to WIB (Asia/Jakarta)\n"
    "• eligibility red flags: KYC, deposit/entry fee, students-only, "
    "country restriction, PC/iPhone required, wallet signing\n"
    "• a GO / MAYBE / NO-GO score for a phone-only, free-entry builder "
    "in Indonesia, plus a pre-submit checklist\n\n"
    "Try: \"example\" for a sample, or just paste a bounty."
)

EXAMPLE_TEXT = (
    "Online hackathon, free entry. Fetch.ai challenge prize $1,500 "
    "(1st $1,000 / 2nd $500). Submit before Dec 19, 2026 11:59 PM PT. "
    "Agent must work on ASI:One, public repo, demo video."
)

_GREETINGS = {"hi", "hello", "hey", "halo", "hai", "help", "?", "menu", "start", "/start", "/help"}


def handle_text(text: str) -> str:
    """Pure function: bounty text in -> report out. This is what ASI:One calls.

    Never raises: any unexpected error becomes a friendly retry message,
    because a crashed chat handler looks like a dead agent to judges.
    """
    try:
        text = (text or "").strip()
        low = text.lower().strip("!. ")
        if not text or low in _GREETINGS:
            return HELP_TEXT
        if low in {"example", "contoh", "sample", "/example"}:
            return "Example input:\n\"" + EXAMPLE_TEXT + "\"\n\n" + format_report(
                analyze(EXAMPLE_TEXT, title="BountyFit check"))
        # Short conversational variants ("example please", "contoh dong",
        # "help me", "hi there") are commands, not bounties — but only
        # when there's no bounty signal ($ / digits) in the message.
        words = [w.strip("!.?,") for w in low.split()]
        if words and len(words) <= 4 and "$" not in text \
                and not any(ch.isdigit() for ch in text):
            if words[0] in {"example", "sample", "/example"} \
                    or words[0].startswith("contoh"):
                return "Example input:\n\"" + EXAMPLE_TEXT + "\"\n\n" + format_report(
                    analyze(EXAMPLE_TEXT, title="BountyFit check"))
            if words[0] in _GREETINGS or words[0] in {"halo", "hai"}:
                return HELP_TEXT
        truncated = len(text) > MAX_INPUT_CHARS
        if truncated:
            # Keep head + tail: prize/rules sit up top, the deadline is
            # often at the very end of a pasted page — cutting the tail
            # would lose exactly what the user asked about.
            head = MAX_INPUT_CHARS * 2 // 3
            text = text[:head] + "\n[...truncated...]\n" + text[-(MAX_INPUT_CHARS - head):]
        reply = format_report(analyze(text, title="BountyFit check"))
        if truncated:
            reply += "\n\n(Note: input was truncated to 12,000 chars — paste the key rules section if something looks missing.)"
        return reply
    except Exception:  # noqa: BLE001 - chat handler must not die
        return ("⚠️ Sorry, I couldn't parse that. Paste the bounty text with "
                "prize + deadline + rules, e.g. \"Prize $500, free entry, "
                "deadline Dec 30, 2026 11:59 PM PT\". Type \"example\" to see one.")


def extract_text(content) -> str:
    """Join TextContent blocks from a ChatMessage; ignore other block types.

    Duck-typed (checks `.type`/`.text`) so it is unit-testable without
    uagents installed and tolerant of new content block types.
    """
    parts = []
    for block in content or []:
        text = getattr(block, "text", None)
        btype = getattr(block, "type", "text")
        if isinstance(text, str) and (btype is None
                                      or str(btype).lower() == "text"):
            parts.append(text)
    # Join with newline: bare concatenation merges block edges
    # ("Prize $500" + "deadline ..." -> "$500deadline").
    return "\n".join(parts)


def build_agent():
    """Create the uAgent + Chat Protocol. Imported lazily (deploy only)."""
    from uagents import Agent, Context, Protocol
    from uagents_core.contrib.protocols.chat import (
        ChatAcknowledgement, ChatMessage, EndSessionContent, TextContent,
        chat_protocol_spec,
    )

    # Hosted Agentverse editor: Agent() with no args. Mailbox/local:
    # seed + port + mailbox so ASI:One can reach it via Agentverse.
    # AGENT_SEED must come from the environment / Agentverse secrets,
    # never from source control.
    seed = os.getenv("AGENT_SEED")
    if os.getenv("BOUNTYFIT_HOSTED") == "1":
        agent = Agent()
    else:
        agent = Agent(
            name=AGENT_NAME,
            seed=seed,  # None locally = ephemeral address; set for stable identity
            port=int(os.getenv("AGENT_PORT", "8001")),
            mailbox=True,
            publish_agent_details=True,
        )

    proto = Protocol(spec=chat_protocol_spec)

    @proto.on_message(ChatMessage)
    async def on_chat(ctx: Context, sender: str, msg: ChatMessage):
        # Acknowledge first (spec), then reply with exactly one message.
        await ctx.send(sender, ChatAcknowledgement(
            timestamp=datetime.now(timezone.utc),
            acknowledged_msg_id=msg.msg_id,
        ))
        text = extract_text(msg.content)
        end_session = any(isinstance(c, EndSessionContent) for c in msg.content)
        reply = ("👋 Session ended. Paste a bounty text anytime for a "
                 "GO / NO-GO check." if end_session and not text.strip()
                 else handle_text(text))
        await ctx.send(sender, ChatMessage(
            timestamp=datetime.now(timezone.utc),
            msg_id=uuid4(),
            content=[TextContent(type="text", text=reply)],
        ))

    @proto.on_message(ChatAcknowledgement)
    async def on_ack(ctx: Context, sender: str, msg: ChatAcknowledgement):
        # Required by the Chat Protocol spec; read receipts only.
        ctx.logger.info(f"ack from {sender} for {msg.acknowledged_msg_id}")

    agent.include(proto, publish_manifest=True)
    return agent


def run_agent() -> None:  # pragma: no cover - needs uagents + Agentverse account
    try:
        agent = build_agent()
    except ImportError:
        sys.exit("uagents not installed. At deploy time: "
                 "pip install -r requirements-agent.txt")
    agent.run()


def _check() -> int:
    """Report whether the deploy-time imports resolve (no network, no run)."""
    try:
        from uagents_core.contrib.protocols.chat import chat_protocol_spec
        print(f"uagents OK — {chat_protocol_spec.name} {chat_protocol_spec.version}")
        return 0
    except ImportError:
        print("uagents NOT installed (expected before deploy). "
              "Core logic + --demo still work stdlib-only.")
        return 1


if __name__ == "__main__":
    if "--demo" in sys.argv:
        print(handle_text(EXAMPLE_TEXT))
    elif "--check" in sys.argv:
        raise SystemExit(_check())
    else:
        run_agent()
