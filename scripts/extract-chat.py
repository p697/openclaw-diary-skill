#!/usr/bin/env python3
"""
记忆修复脚本：从 OpenClaw session 文件中提取指定日期的对话记录。

用法:
  python3 extract-chat.py 2026-02-15                    # 提取 2/15 04:00 ~ 2/16 04:00 的对话
  python3 extract-chat.py 2026-02-15 --boundary 0       # 用 0:00 作为分界线
  python3 extract-chat.py 2026-02-15 --output /tmp/chat.txt
  python3 extract-chat.py 2026-02-15 --summary           # 只输出摘要（前200字符）
  python3 extract-chat.py 2026-02-15 --session-dir /path/to/sessions

日期边界默认是凌晨 4:00（即 2/15 的记录 = 2/15 04:00 ~ 2/16 04:00）。
"""

import json
import os
import glob
import argparse
import re
from datetime import datetime, timezone, timedelta

TZ = timezone(timedelta(hours=8))
DEFAULT_SESSION_DIR = os.path.expanduser("~/.openclaw/agents/main/sessions")
DEFAULT_BOUNDARY_HOUR = 4  # 凌晨4点作为一天的分界线


def parse_iso_ts(ts_str: str) -> datetime | None:
    """解析 ISO 8601 时间字符串"""
    try:
        if ts_str.endswith("Z"):
            ts_str = ts_str[:-1] + "+00:00"
        return datetime.fromisoformat(ts_str).astimezone(TZ)
    except Exception:
        return None


def is_in_date_range(ts_str: str, start: datetime, end: datetime) -> bool:
    """判断时间戳是否在范围内"""
    dt = parse_iso_ts(ts_str)
    if dt is None:
        return False
    return start <= dt < end


def clean_metadata(text: str) -> str:
    """清理消息中的 OpenClaw 元数据"""
    # 移除 Conversation info 块
    text = re.sub(
        r"Conversation info \(untrusted metadata\):\s*```json\s*\{[^}]*\}\s*```\s*",
        "",
        text,
        flags=re.DOTALL,
    )
    # 移除 [Telegram ...] 前缀
    text = re.sub(r"\[Telegram [^\]]*\]\s*", "", text)
    # 移除 [message_id: ...] 标记
    text = re.sub(r"\[message_id:\s*\d+\]", "", text)
    # 移除媒体附件说明
    text = re.sub(r"\[media attached[^\]]*\]", "[📎媒体]", text)
    text = re.sub(r"To send an image back.*?Keep caption in the text body\.", "", text, flags=re.DOTALL)
    return text.strip()


# 日记模式需要过滤的噪音模式
DIARY_SKIP_PATTERNS = [
    # heartbeat / system
    r"^Read HEARTBEAT\.md",
    r"^Current time:",
    r"^HEARTBEAT_OK$",
    r"^NO_REPLY$",
    r"^REPLY_SKIP$",
    r"^ANNOUNCE_SKIP$",
    # cron / system events
    r"^System:\s*\[",
    r"^A scheduled reminder has been triggered",
    r"^Please relay this reminder",
    # tool calls (纯工具调用行)
    r"^\[🔧 调用工具:",
    # inter-session echoes (agent-to-agent announce)
    r"^Agent-to-agent announce step\.",
    # queued messages header
    r"^\[Queued messages while agent was busy\]",
    r"^---$",
    r"^Queued #\d+",
    # media instruction lines
    r"^To send an image back",
    # inbound context JSON
    r"^```json$",
    r"^\{$",
    r"^\"schema\":",
    r"^```$",
    # cron reminder content (被当成 user 消息的 cron 提醒)
    r"^早上\d+点了！给褚一",
    r"^猫猫早餐时间",
    r"^猫猫晚餐时间",
    r"^该提醒褚一睡觉了",
    r"^温柔提醒褚一",
    # subagent results
    r"A subagent task ",
    r"Agent-to-agent announce",
]

DIARY_SKIP_RE = [re.compile(p, re.MULTILINE) for p in DIARY_SKIP_PATTERNS]


def is_diary_noise(text: str) -> bool:
    """判断一条消息是否是日记模式下应该过滤的噪音"""
    stripped = text.strip()
    if not stripped:
        return True
    for pattern in DIARY_SKIP_RE:
        if pattern.search(stripped):
            return True
    # 纯工具调用（整条消息只有 [🔧 ...] 行）
    lines = [l.strip() for l in stripped.split("\n") if l.strip()]
    if all(l.startswith("[🔧") or l.startswith("🔧") for l in lines):
        return True
    return False


def clean_for_diary(text: str) -> str:
    """为日记模式深度清理消息内容"""
    # 先做基本清理
    text = clean_metadata(text)
    # 移除工具调用行
    lines = text.split("\n")
    cleaned = []
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[🔧 调用工具:"):
            continue
        if stripped.startswith("🔧"):
            continue
        # 移除 heartbeat prompt
        if stripped.startswith("Read HEARTBEAT.md"):
            continue
        if stripped.startswith("Current time:"):
            continue
        # 移除 system event headers
        if stripped.startswith("System: ["):
            continue
        if stripped.startswith("A scheduled reminder"):
            continue
        if stripped.startswith("Please relay this reminder"):
            continue
        # 移除 inter-session metadata
        if stripped.startswith("[Inter-session message]"):
            continue
        # 移除 subagent task 报告（保留简短的结论就好）
        if stripped.startswith("[Tue ") and "A subagent task" in stripped:
            continue
        if stripped.startswith("[Tue ") and "Agent-to-agent announce step" in stripped:
            continue
        # 移除 sessions_send echo 的重复消息
        if stripped.startswith("[Tue ") and "] 当然知道" in stripped:
            continue
        cleaned.append(line)
    result = "\n".join(cleaned).strip()
    # 移除多余空行
    result = re.sub(r"\n{3,}", "\n\n", result)
    return result


def extract_text(content) -> str:
    """从 content 中提取文本"""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        texts = []
        for part in content:
            if isinstance(part, dict):
                if part.get("type") == "text":
                    texts.append(part["text"])
                elif part.get("type") == "toolCall":
                    name = part.get("name", "unknown")
                    texts.append(f"[🔧 调用工具: {name}]")
        return "\n".join(texts)
    return ""


def load_session_labels(session_dir: str) -> dict[str, str]:
    """从 sessions.json 加载 sessionId → 渠道标签 的映射"""
    labels = {}
    sessions_file = os.path.join(session_dir, "sessions.json")
    if not os.path.exists(sessions_file):
        return labels
    try:
        with open(sessions_file) as f:
            data = json.load(f)
        for key, info in data.items():
            sid = info.get("sessionId", "")
            if not sid:
                continue
            channel = info.get("channel", "")
            display = info.get("displayName", "")
            subject = info.get("subject", "")
            chat_type = info.get("chatType", "")

            # Main session (Telegram 私聊) → 不加标签
            if key == "agent:main:main":
                labels[sid] = ""
                continue

            # 根据 channel 生成标签
            if channel == "telegram":
                if chat_type == "group":
                    group_name = subject or display or "群聊"
                    labels[sid] = f"TG:{group_name}"
                else:
                    labels[sid] = ""  # 私聊不加标签
            elif channel == "slack":
                # 从 displayName 提取频道名
                if display and display.startswith("Slack thread #"):
                    ch_name = display.split("Slack thread #")[1].split(":")[0]
                    labels[sid] = f"Slack:#{ch_name}"
                elif display and display.startswith("slack:#"):
                    labels[sid] = f"Slack:{display.split('slack:')[1]}"
                elif display and display.startswith("slack:g-"):
                    labels[sid] = "Slack"
                else:
                    labels[sid] = "Slack"
            elif channel == "discord":
                # 从 displayName 提取频道名，如 "discord:xxx#channel" → "#channel"
                if display and "#" in display:
                    ch_name = "#" + display.split("#")[-1]
                    labels[sid] = f"Discord:{ch_name}"
                else:
                    labels[sid] = f"Discord:{subject or display or ''}"
            elif channel == "feishu":
                labels[sid] = f"飞书:{subject or display or ''}"
            else:
                if channel:
                    labels[sid] = channel.capitalize()
                else:
                    # cron jobs, sub-agents etc — skip label
                    labels[sid] = ""
    except Exception as e:
        print(f"⚠️ 加载 sessions.json 失败: {e}")
    return labels


def extract_conversations(
    session_dir: str,
    target_date: str,
    boundary_hour: int = DEFAULT_BOUNDARY_HOUR,
    summary_mode: bool = False,
    max_chars: int = 200,
    diary_mode: bool = False,
    hour_range: str | None = None,
) -> list[str]:
    """提取指定日期的对话记录"""
    # 计算时间范围
    date = datetime.strptime(target_date, "%Y-%m-%d")
    start = datetime(
        date.year, date.month, date.day, boundary_hour, 0, 0, tzinfo=TZ
    )
    end = start + timedelta(days=1)

    # 如果指定了 hour-range，进一步缩小范围
    hour_filter_start = None
    hour_filter_end = None
    if hour_range:
        parts = hour_range.split("-")
        if len(parts) == 2:
            h1, h2 = int(parts[0]), int(parts[1])
            hour_filter_start = h1
            hour_filter_end = h2

    range_desc = f"{start.strftime('%Y-%m-%d %H:%M')} ~ {end.strftime('%Y-%m-%d %H:%M')}"
    if hour_range:
        range_desc += f" (小时过滤: {hour_range})"
    print(f"📅 提取范围: {range_desc} (CST)")

    # 加载渠道标签映射
    session_labels = load_session_labels(session_dir)

    # 扫描所有 session 文件
    files = glob.glob(os.path.join(session_dir, "*.jsonl"))
    print(f"📂 扫描 {len(files)} 个 session 文件...")

    all_messages = []

    for fpath in files:
        # 从文件名获取 session ID → 渠道标签
        session_id = os.path.splitext(os.path.basename(fpath))[0]
        channel_tag = session_labels.get(session_id, "")

        try:
            with open(fpath) as f:
                for line in f:
                    try:
                        msg = json.loads(line)
                        ts = msg.get("timestamp", "")
                        if not isinstance(ts, str) or not is_in_date_range(ts, start, end):
                            continue

                        if msg.get("type") != "message":
                            continue

                        m = msg.get("message", {})
                        role = m.get("role", "")
                        if role not in ("user", "assistant"):
                            continue

                        content = extract_text(m.get("content", ""))
                        if not content or not content.strip():
                            continue

                        # 跳过纯 HEARTBEAT_OK
                        if content.strip() == "HEARTBEAT_OK":
                            continue
                        # 跳过纯 NO_REPLY
                        if content.strip() == "NO_REPLY":
                            continue

                        dt = parse_iso_ts(ts)
                        if not dt:
                            continue
                        time_str = dt.strftime("%H:%M")

                        # 小时范围过滤
                        if hour_filter_start is not None and hour_filter_end is not None:
                            h = dt.hour
                            if hour_filter_start <= hour_filter_end:
                                # 不跨天：如 04-12
                                if not (hour_filter_start <= h < hour_filter_end):
                                    continue
                            else:
                                # 跨天：如 18-04 表示 18:00~次日04:00
                                if not (h >= hour_filter_start or h < hour_filter_end):
                                    continue

                        if diary_mode:
                            content_clean = clean_for_diary(content)
                            # 日记模式：清理后再判断是否是噪音
                            if not content_clean or is_diary_noise(content_clean):
                                continue
                        else:
                            content_clean = clean_metadata(content)
                        if not content_clean:
                            continue

                        prefix = "褚一" if role == "user" else "Lucy"

                        if summary_mode:
                            text = content_clean[:max_chars]
                            if len(content_clean) > max_chars:
                                text += "..."
                        else:
                            text = content_clean

                        tag = f" [{channel_tag}]" if channel_tag else ""
                        all_messages.append((dt, f"[{time_str}]{tag} {prefix}: {text}"))

                    except json.JSONDecodeError:
                        pass
        except Exception as e:
            print(f"⚠️ 读取失败 {os.path.basename(fpath)}: {e}")

    # 按时间排序
    all_messages.sort(key=lambda x: x[0] if x[0] else datetime.min.replace(tzinfo=TZ))
    return [m[1] for m in all_messages]


def main():
    parser = argparse.ArgumentParser(description="记忆修复：提取指定日期的对话记录")
    parser.add_argument("date", help="目标日期 (YYYY-MM-DD)")
    parser.add_argument("--boundary", type=int, default=DEFAULT_BOUNDARY_HOUR, help="一天的分界时间 (小时, 默认4)")
    parser.add_argument("--output", "-o", help="输出文件路径 (默认 stdout)")
    parser.add_argument("--summary", action="store_true", help="摘要模式 (每条消息最多200字符)")
    parser.add_argument("--max-chars", type=int, default=200, help="摘要模式每条消息的最大字符数")
    parser.add_argument("--diary", action="store_true", help="日记模式：深度过滤噪音，只保留真正的对话")
    parser.add_argument("--hour-range", help="只提取指定小时范围，格式 HH-HH（如 04-12、12-18、18-04 跨天）")
    parser.add_argument("--session-dir", default=DEFAULT_SESSION_DIR, help="session 文件目录")

    args = parser.parse_args()

    messages = extract_conversations(
        session_dir=args.session_dir,
        target_date=args.date,
        boundary_hour=args.boundary,
        summary_mode=args.summary,
        max_chars=args.max_chars,
        diary_mode=args.diary,
        hour_range=args.hour_range,
    )

    print(f"\n✅ 提取到 {len(messages)} 条对话\n")

    output = "\n".join(messages)

    if args.output:
        with open(args.output, "w") as f:
            f.write(output)
        print(f"💾 已保存到 {args.output}")
    else:
        print("=" * 60)
        print(output)


if __name__ == "__main__":
    main()
