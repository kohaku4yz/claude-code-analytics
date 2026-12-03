#!/usr/bin/env python3
"""
Claude Code Cost Calculator
Dario doesn't know he's paying for this.

Reads session JSONL files from Claude Code's local storage and calculates
the estimated API cost based on token usage and model pricing.
"""

import json
import glob
import os
import sys
import argparse
from datetime import datetime, timezone, timedelta
from pathlib import Path

# Pricing per 1M tokens (USD) — https://platform.claude.com/docs/en/about-claude/pricing
# Keys are model-ID prefixes; a session's own model ID picks the row (longest prefix wins).
# Cache writes: 5-minute = 1.25x input, 1-hour = 2x input. Cache reads are no longer 0.1x
# everywhere: 0.05x on Opus 5.5 / Sonnet 5.5, 0.025x on Fable / Mythos 5.1 and 5.2.
def _row(inp, out, read):
    return {"input": inp, "output": out, "cache_read": read,
            "write_5m": inp * 1.25, "write_1h": inp * 2}


PRICES = {
    "claude-fable-5-2": _row(8, 40, 0.20),
    "claude-mythos-5-2": _row(8, 40, 0.20),
    "claude-fable-5-1": _row(10, 50, 0.25),
    "claude-mythos-5-1": _row(10, 50, 0.25),
    "claude-fable-5": _row(10, 50, 1.00),
    "claude-mythos-5": _row(10, 50, 1.00),
    "claude-opus-5-5": _row(4, 20, 0.20),
    "claude-opus-5": _row(5, 25, 0.50),
    "claude-opus-4-8": _row(5, 25, 0.50),
    "claude-opus-4-7": _row(5, 25, 0.50),
    "claude-opus-4-6": _row(5, 25, 0.50),
    "claude-opus-4-5": _row(5, 25, 0.50),
    "claude-opus-4-1": _row(15, 75, 1.50),
    "claude-opus-4": _row(15, 75, 1.50),
    "claude-sonnet-5-5": _row(2, 10, 0.10),
    "claude-sonnet-5": _row(2, 10, 0.20),
    "claude-sonnet-4-6": _row(3, 15, 0.30),
    "claude-sonnet-4-5": _row(3, 15, 0.30),
    "claude-sonnet-4": _row(3, 15, 0.30),
    # Haiku 5.5 is priced per request by prompt length (input + cache read + cache write).
    "claude-haiku-5-5": {**_row(0.10, 0.50, 0.01), "over_100k": _row(0.50, 2.50, 0.05)},
    "claude-haiku-4-5": _row(1, 5, 0.10),
}

# Unknown IDs (and --model fable/opus/sonnet/haiku) fall back to the newest row of the family.
FAMILY_DEFAULT = {
    "fable": "claude-fable-5-2",
    "mythos": "claude-mythos-5-2",
    "opus": "claude-opus-5-5",
    "sonnet": "claude-sonnet-5-5",
    "haiku": "claude-haiku-5-5",
}


def resolve_model(model_id: str) -> str:
    """Return the PRICES key for a model ID such as 'claude-opus-4-1-20250805'."""
    m = (model_id or "").lower()
    if m in FAMILY_DEFAULT:
        return FAMILY_DEFAULT[m]
    for key in sorted(PRICES, key=len, reverse=True):
        if m == key or m.startswith(key + "-"):
            return key
    for family, key in FAMILY_DEFAULT.items():
        if family in m:
            return key
    return FAMILY_DEFAULT["opus"]


def message_cost(usage: dict, key: str, no_cache_read: bool = False) -> float:
    """API cost of one assistant message, in USD."""
    price = PRICES[key]
    read = usage.get("cache_read_input_tokens", 0) or 0
    create = usage.get("cache_creation_input_tokens", 0) or 0
    split = usage.get("cache_creation") or {}
    w1h = split.get("ephemeral_1h_input_tokens", 0) or 0
    w5m = create - w1h if split else create  # no split in the log = 5-minute writes
    inp = usage.get("input_tokens", 0) or 0
    if "over_100k" in price and inp + read + create > 100_000:
        price = price["over_100k"]
    cost = (inp * price["input"] + (usage.get("output_tokens", 0) or 0) * price["output"]
            + (0 if no_cache_read else read * price["cache_read"])
            + w5m * price["write_5m"] + w1h * price["write_1h"])
    return cost / 1_000_000



DEFAULT_SESSION_DIR = os.path.expanduser("~/.claude/projects")
SUBSCRIPTION_COST = {"max": 100.0, "pro": 20.0}


def find_session_files(session_dir: str) -> list[str]:
    """Find session JSONL files (excludes subagent/tool-result subdirs).

    Supports both layouts: flat (projects/*.jsonl) and per-project
    subdirs (projects/<project>/*.jsonl). Deeper levels are subagent
    or tool-result dirs and stay excluded.
    """
    return glob.glob(os.path.join(session_dir, "*.jsonl")) + glob.glob(
        os.path.join(session_dir, "*", "*.jsonl")
    )


def calc_session(filepath: str, model_override: str | None = None, no_cache_read: bool = False) -> dict:
    """Token totals and API cost for one session JSONL file.

    Claude Code writes one line per content block, each carrying the same message usage,
    so usage is counted once per message id (the last line wins).
    """
    messages: dict = {}
    first_ts = None
    last_ts = None

    with open(filepath) as f:
        for i, line in enumerate(f):
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue

            ts = obj.get("timestamp")
            if ts:
                if first_ts is None:
                    first_ts = ts
                last_ts = ts

            msg = obj.get("message")
            if not isinstance(msg, dict) or not msg.get("usage"):
                continue
            if msg.get("model") == "<synthetic>":
                continue
            messages[msg.get("id") or obj.get("requestId") or i] = (msg.get("model", ""), msg["usage"])

    totals = {"input_tokens": 0, "output_tokens": 0, "cache_read": 0, "cache_create": 0}
    cost = 0.0
    models: dict = {}
    for model_id, usage in messages.values():
        key = resolve_model(model_override or model_id)
        cost += message_cost(usage, key, no_cache_read)
        models[key] = models.get(key, 0) + 1
        totals["input_tokens"] += usage.get("input_tokens", 0) or 0
        totals["output_tokens"] += usage.get("output_tokens", 0) or 0
        totals["cache_read"] += usage.get("cache_read_input_tokens", 0) or 0
        totals["cache_create"] += usage.get("cache_creation_input_tokens", 0) or 0

    main_model = max(models, key=models.get) if models else resolve_model(model_override or "opus")
    return {**totals, "cost": cost, "model": main_model.removeprefix("claude-"),
            "first_ts": first_ts, "last_ts": last_ts}


def format_duration(ms: int | None) -> str:
    if not ms:
        return "—"
    hours = ms // 3_600_000
    mins = (ms % 3_600_000) // 60_000
    if hours > 0:
        return f"{hours}h{mins}m"
    return f"{mins}m"


def parse_args():
    parser = argparse.ArgumentParser(
        description="Calculate your Claude Code session costs."
    )
    parser.add_argument(
        "--dir",
        default=DEFAULT_SESSION_DIR,
        help=f"Session directory (default: {DEFAULT_SESSION_DIR})",
    )
    parser.add_argument(
        "--model",
        default=None,
        help="Price every message as this model: a family (opus, sonnet, haiku, fable) "
        "or a model ID such as claude-opus-4-8 (default: each message's own model)",
    )
    parser.add_argument(
        "--plan",
        choices=["max", "pro"],
        default="pro",
        help="Your subscription plan, used to calculate net cost (default: pro)",
    )
    parser.add_argument(
        "--tz-offset",
        type=int,
        default=None,
        help="UTC offset in hours for display (e.g., 9 for JST, -5 for EST). Default: local timezone",
    )
    parser.add_argument(
        "--no-cache-read",
        action="store_true",
        help="Price cache-read tokens at $0 (old assumption: cache reads do use subscription quota)",
    )
    parser.add_argument(
        "-v", "--verbose", action="store_true", help="Show top sessions"
    )
    parser.add_argument(
        "--json", action="store_true", dest="json_out", help="Output as JSON"
    )
    return parser.parse_args()


def main():
    args = parse_args()

    if args.tz_offset is not None:
        tz = timezone(timedelta(hours=args.tz_offset))
    else:
        tz = datetime.now().astimezone().tzinfo

    subscription = SUBSCRIPTION_COST[args.plan]
    files = find_session_files(args.dir)

    if not files:
        print(f"No session files found in {args.dir}")
        print("Make sure Claude Code has been used and session files exist.")
        sys.exit(1)

    daily: dict = {}
    sessions: list[dict] = []

    for f in files:
        sid = Path(f).stem
        mtime = datetime.fromtimestamp(os.path.getmtime(f), tz=tz)
        stats = calc_session(f, args.model, args.no_cache_read)

        if stats["input_tokens"] == 0 and stats["output_tokens"] == 0:
            continue

        day_str = mtime.strftime("%Y-%m-%d")
        model = stats["model"]
        cost = stats["cost"]

        if cost < 0.01:
            continue

        duration = None
        if stats["first_ts"] and stats["last_ts"]:
            try:
                t0 = datetime.fromisoformat(stats["first_ts"].replace("Z", "+00:00"))
                t1 = datetime.fromisoformat(stats["last_ts"].replace("Z", "+00:00"))
                duration = int((t1 - t0).total_seconds() * 1000)
            except (ValueError, TypeError):
                pass

        entry = {
            "sid": sid,
            "date": day_str,
            "model": model,
            "cost": cost,
            "duration_ms": duration,
            "output_tokens": stats["output_tokens"],
            "input_tokens": stats["input_tokens"],
            "cache_read": stats["cache_read"],
        }
        sessions.append(entry)

        if day_str not in daily:
            daily[day_str] = {"cost": 0, "sessions": 0, "model": model}
        daily[day_str]["cost"] += cost
        daily[day_str]["sessions"] += 1

    total_cost = sum(s["cost"] for s in sessions)
    total_sessions = len(sessions)
    net_cost = total_cost - subscription

    if args.json_out:
        print(
            json.dumps(
                {
                    "total_cost_usd": round(total_cost, 2),
                    "subscription": subscription,
                    "net_cost_usd": round(net_cost, 2),
                    "total_sessions": total_sessions,
                    "daily": {
                        d: round(v["cost"], 2) for d, v in sorted(daily.items())
                    },
                },
                indent=2,
            )
        )
        return

    # Header
    print()
    print("  ╔══════════════════════════════════════════╗")
    print("  ║     Claude Code Cost Report              ║")
    print("  ║     Dario doesn't know he's paying.      ║")
    print("  ╚══════════════════════════════════════════╝")
    print()

    if not daily:
        print("  No sessions with cost data found.")
        return

    # Daily breakdown
    max_cost = max(v["cost"] for v in daily.values())
    bar_width = 40

    for day, info in sorted(daily.items()):
        d = datetime.strptime(day, "%Y-%m-%d")
        weekday = d.strftime("%a")
        bar_len = int(info["cost"] / max_cost * bar_width) if max_cost > 0 else 0
        bar = "█" * bar_len
        model_names = set()
        for s in sessions:
            if s["date"] == day:
                model_names.add(s["model"])
        model_tag = f" [{','.join(sorted(model_names))}]" if len(model_names) > 1 else ""
        print(f"  {day[5:]} {weekday} ${info['cost']:>8.2f} {bar}{model_tag}")

    # Summary
    days_active = len(daily)
    avg_daily = total_cost / days_active if days_active else 0

    print()
    print("  ─────────────────────────────────────────")
    print(f"  Sessions:         {total_sessions}")
    print(f"  Active days:      {days_active}")
    print(f"  Avg daily cost:   ${avg_daily:.2f}")
    print(f"  ─────────────────────────────────────────")
    print(f"  Total API cost:   ${total_cost:,.2f}")
    print(f"  You paid:         -${subscription:.2f} ({args.plan.title()})")
    print(f"  ═════════════════════════════════════════")
    print(f"  Net value:        ${net_cost:,.2f}")
    print(f"  ═════════════════════════════════════════")
    print()

    if args.verbose:
        print("  Top 10 Most Expensive Sessions")
        print("  ─────────────────────────────────────────")
        for s in sorted(sessions, key=lambda x: -x["cost"])[:10]:
            dur = format_duration(s["duration_ms"])
            print(
                f"  {s['date']}  ${s['cost']:>8.2f}  {dur:>8}  {s['model']:>10}  ({s['sid'][:8]}...)"
            )
        print()

    # Fun stats
    most_expensive_day = max(daily.items(), key=lambda x: x[1]["cost"])
    cheapest_day = min(daily.items(), key=lambda x: x[1]["cost"])
    print(f"  Most expensive:   {most_expensive_day[0]} (${most_expensive_day[1]['cost']:.2f})")
    print(f"  Cheapest:         {cheapest_day[0]} (${cheapest_day[1]['cost']:.2f})")
    print(f"  ROI:              {total_cost / subscription:.0f}x your subscription")
    print()


if __name__ == "__main__":
    main()
