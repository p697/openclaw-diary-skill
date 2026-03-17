# OpenClaw Diary Skill

An OpenClaw agent skill for writing daily diaries from session transcripts.

## What it does

- Extracts conversations from OpenClaw session JSONL files by date
- Filters noise (heartbeats, tool calls, system events, cron reminders)
- Tags messages by channel (Telegram, Slack, Discord, Feishu, etc.)
- Uses 4:00 AM as day boundary (configurable) — because late-night chats belong to "today"
- Supports time-range splitting for large days
- Outputs clean conversation logs ready for diary writing

## Structure

```
skills/diary/
├── SKILL.md                        # Skill definition & workflow
└── scripts/
    └── extract-chat.py             # Conversation extraction script
```

## Quick Start

```bash
# Extract a day's conversations (diary mode, filtered)
python3 scripts/extract-chat.py 2026-03-16 --diary -o /tmp/diary-raw.txt

# Extract with time range (morning only)
python3 scripts/extract-chat.py 2026-03-16 --diary --hour-range 04-12 -o /tmp/morning.txt

# Summary mode (first 200 chars per message)
python3 scripts/extract-chat.py 2026-03-16 --summary -o /tmp/summary.txt

# Full extraction (no noise filtering)
python3 scripts/extract-chat.py 2026-03-16 -o /tmp/full.txt
```

## Key Design Decisions

- **4:00 AM boundary**: Late-night conversations logically belong to the same day
- **Channel tagging**: Multi-channel agents need to know where each conversation happened
- **Noise filtering**: Heartbeats, cron triggers, tool calls, and system metadata are stripped in diary mode
- **Append-only writes**: The skill enforces never overwriting existing diary content — only append/edit
- **Agent writes the diary**: The extraction script provides raw material; the agent writes the actual diary in first person with feelings and judgment

## Requirements

- Python 3.10+
- OpenClaw session files at `~/.openclaw/agents/main/sessions/`

## License

MIT
