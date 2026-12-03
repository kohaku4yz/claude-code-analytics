# Claude Code Analytics

> Dario doesn't know he's paying for this.

CLI tools to analyze your [Claude Code](https://docs.anthropic.com/en/docs/claude-code) usage — session costs, token efficiency, and interaction overhead.

## Weekly reports

How much subscription quota each token type really uses, fitted from statusline quota logs:
**[kohaku4yz.github.io/claude-code-analytics](https://kohaku4yz.github.io/claude-code-analytics/)** (中文 / English)

- [2026-11-30](https://kohaku4yz.github.io/claude-code-analytics/reports/2026-11-30/): cache reads are not free. They took about 36% of the quota used that week.

Ever wondered how much your Claude Code sessions actually cost Anthropic? Now you can find out.

## Tools

### `cost.py` — Session Cost Calculator

Reads Claude Code session JSONL files and estimates API costs based on token usage. Each message is priced by its own model ID, counted once (Claude Code logs one line per content block, all with the same usage), and 5-minute and 1-hour cache writes are priced separately.

```
$ python3 cost.py

  ╔══════════════════════════════════════════╗
  ║     Claude Code Cost Report              ║
  ║     Dario doesn't know he's paying.      ║
  ╚══════════════════════════════════════════╝

  06-01 Mon $  110.42 █████████
  06-02 Tue $   94.72 ████████
  06-03 Wed $  123.66 ███████████
  ...

  Total API cost:   $1,986.74
  You paid:         -$100.00 (Max)
  ═════════════════════════════════════════
  Net value:        $1,966.74
```

**Options:**
```
--dir PATH       Session directory (default: ~/.claude/projects)
--model MODEL    Price everything as a family (opus, sonnet, haiku, fable) or a model ID like claude-opus-4-8 (default: each message's own model)
--plan PLAN      Subscription: pro ($20) or max ($100) (default: pro)
--tz-offset N    UTC offset in hours (e.g., 9 for JST, -5 for EST)
--no-cache-read  Price cache-read tokens at $0 (older assumption; see the weekly report: cache reads do use quota)
-v, --verbose    Show top 10 most expensive sessions
--json           Output as JSON
```

### `efficiency.py` — Message Efficiency Analyzer

Compares the token overhead of different interaction methods with Claude Code.

```
$ python3 efficiency.py

  Per-message overhead (Telegram MCP plugin):
  ┌──────────────────────────────────────────────┐
  │  tool_use wrapper:   ~186 chars (output)     │
  │  tool_result:        ~130 chars (input)      │
  │  channel flag:       ~161 chars (input)      │
  │  ────────────────────────────────            │
  │  Total:              ~477 chars per message  │
  │                                              │
  │  Direct stdout (PWA/Terminal): 0 overhead    │
  └──────────────────────────────────────────────┘
```

**What it measures:**
- Tool call overhead from MCP plugins (e.g., Telegram)
- Effective content ratio (useful text vs. wrapper JSON)
- Daily breakdown of tool call distribution

### `compaction.py` — Context Compaction Tracker

Tracks Claude Code's auto-compaction events — when context gets too large and gets summarized.

```
$ python3 compaction.py

  Compaction Report
  Total compactions:  15
  Total time spent:   24m
  Estimated cost:     $10.50
```

## How It Works

Claude Code stores session transcripts as JSONL files in `~/.claude/projects/`. Each assistant response includes a `usage` field with token counts:

```json
{
  "message": {
    "role": "assistant",
    "usage": {
      "input_tokens": 50000,
      "output_tokens": 800,
      "cache_read_input_tokens": 120000,
      "cache_creation_input_tokens": 5000
    }
  }
}
```

The cost calculator applies the published API pricing to these token counts. Claude Code subscriptions (Pro/Max) are not billed per token; they have 5-hour and weekly usage limits instead. The "cost" here is what the same usage would cost at API prices. The weekly reports estimate how much of the limits each token type uses.

## Pricing Reference

API prices per million tokens ([source](https://platform.claude.com/docs/en/about-claude/pricing), December 2026). `cost.py` uses the same table.

| Model | Input | Output | Cache Read | Cache Write 5m | Cache Write 1h |
|-------|-------|--------|------------|----------------|----------------|
| Fable 5.2 / Mythos 5.2 | $8/M | $40/M | $0.20/M | $10/M | $16/M |
| Fable 5.1 / Mythos 5.1 | $10/M | $50/M | $0.25/M | $12.50/M | $20/M |
| Fable 5 / Mythos 5 | $10/M | $50/M | $1.00/M | $12.50/M | $20/M |
| Opus 5.5 | $4/M | $20/M | $0.20/M | $5/M | $8/M |
| Opus 5, Opus 4.5–4.8 | $5/M | $25/M | $0.50/M | $6.25/M | $10/M |
| Opus 4 / 4.1 | $15/M | $75/M | $1.50/M | $18.75/M | $30/M |
| Sonnet 5.5 | $2/M | $10/M | $0.10/M | $2.50/M | $4/M |
| Sonnet 5 | $2/M | $10/M | $0.20/M | $2.50/M | $4/M |
| Sonnet 4–4.6 | $3/M | $15/M | $0.30/M | $3.75/M | $6/M |
| Haiku 5.5 (prompt ≤ 100K) | $0.10/M | $0.50/M | $0.01/M | $0.125/M | $0.20/M |
| Haiku 5.5 (prompt > 100K) | $0.50/M | $2.50/M | $0.05/M | $0.625/M | $1/M |
| Haiku 4.5 | $1/M | $5/M | $0.10/M | $1.25/M | $2/M |

> **The Dario Touch Threshold™** used to be a universal constant: cache_write / cache_read = 12.5× for *every* model,
> so at the 5-minute TTL break-even was always **62 minutes**.
> Not anymore. Cache reads now cost 0.1× input on most models, 0.05× on Opus 5.5 and Sonnet 5.5,
> and 0.025× on Fable / Mythos 5.1 and 5.2, so the ratio is 12.5×, 25× or 50× depending on whom you touch.
> Dario still doesn't know he's being touched.

## Requirements

- Python 3.10+
- Claude Code installed with session history
- No external dependencies

## License

MIT
