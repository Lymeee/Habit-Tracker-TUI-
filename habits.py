# 習慣トラッカー - habit tracker
# built for kitty terminal

import json
import os
import sys
import uuid
import re
import select
import tempfile
import shutil
import copy
import csv
import termios
import tty
from datetime import date, timedelta
from pathlib import Path

try:
    from rich.console import Console
    from rich.text import Text
    from rich.style import Style
    from rich.prompt import Prompt, Confirm
except ImportError:
    print("sudo pacman -S python-rich")
    sys.exit(1)


DATA_FILE  = Path.home() / ".habit_tracker.json"
BACKUP_DIR = Path.home() / ".habit_tracker_backups"

# palette
SEP    = "#2e3a52"
DIM    = "#4a5a7a"
MUTED  = "#6b7a99"
ICE    = "#c9d6e3"
STEEL  = "#848db8"
BLUE   = "#7eb8d4"
TEAL   = "#17b29d"  # done
GOLD   = "#c9a96e"  # streaks, time
ROSE   = "#c47a72"  # errors, delete
PINK   = "#b87a9e"
VIOLET = "#a78bfa"
CYAN   = "#22d3ee"
CORAL  = "#f87171"

HABIT_COLORS = [TEAL, CYAN, VIOLET, GOLD, CORAL, ROSE]
WEEKDAYS_JA  = ["月", "火", "水", "木", "金", "土", "日"]

if os.environ.get("NO_COLOR") is not None:
    console = Console(no_color=True, highlight=False)
else:
    console = Console()

_undo_stack = []
MAX_UNDO = 20


def push_undo(data, label=""):
    _undo_stack.append({"snapshot": copy.deepcopy(data), "label": label})
    if len(_undo_stack) > MAX_UNDO:
        _undo_stack.pop(0)


def pop_undo():
    if _undo_stack:
        entry = _undo_stack.pop()
        return entry["snapshot"], entry["label"]
    return None


def habit_color(index):
    return HABIT_COLORS[index % len(HABIT_COLORS)]


def japanese_date(d):
    weekday = WEEKDAYS_JA[d.weekday()]
    return f"{d.year}年{d.month}月{d.day}日（{weekday}）"


def read_key():
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        ch = sys.stdin.read(1)
        if ch == "\x1b":
            buf = ""
            while True:
                ready, _, _ = select.select([fd], [], [], 0.05)
                if ready:
                    buf += sys.stdin.read(1)
                else:
                    break
            if buf.startswith("["):
                return "\x1b" + buf
            return "\x1b"
        return ch
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)


def load_data():
    if DATA_FILE.exists():
        try:
            data = json.loads(DATA_FILE.read_text())
            for day_log in data.get("log", {}).values():
                for habit_id, value in list(day_log.items()):
                    if isinstance(value, bool):
                        day_log[habit_id] = {"done": value, "minutes": 0}
            for habit in data.get("habits", []):
                habit.setdefault("target_minutes", 0)
            return data
        except Exception:
            pass
    return {"habits": [], "log": {}}


def save_data(data):
    # atomic tmp then rename
    fd, tmp = tempfile.mkstemp(
        dir=DATA_FILE.parent, suffix=".tmp", prefix=".habit_tracker_"
    )
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp, DATA_FILE)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise

    # daily backup, keep 7
    BACKUP_DIR.mkdir(exist_ok=True)
    today_backup = BACKUP_DIR / f"habits_{date.today().isoformat()}.json"
    if not today_backup.exists():
        shutil.copy2(DATA_FILE, today_backup)
    backups = sorted(BACKUP_DIR.glob("habits_*.json"))
    for old in backups[:-7]:
        old.unlink(missing_ok=True)


def today():
    return date.today().isoformat()


def last_n_days(n):
    t = date.today()
    return [(t - timedelta(days=i)).isoformat() for i in range(n - 1, -1, -1)]


def last_seven_days():
    return last_n_days(7)


def get_streak(data, habit_id):
    count = 0
    current = date.today()
    while data["log"].get(current.isoformat(), {}).get(habit_id, {}).get("done"):
        count += 1
        current -= timedelta(days=1)
    return count


def get_longest_streak(data, habit_id):
    all_days = sorted(data["log"].keys())
    if not all_days:
        return 0
    best = current = 0
    d   = date.fromisoformat(all_days[0])
    end = date.today()
    while d <= end:
        if data["log"].get(d.isoformat(), {}).get(habit_id, {}).get("done"):
            current += 1
            best = max(best, current)
        else:
            current = 0
        d += timedelta(days=1)
    return best


def total_completions(data):
    return sum(
        1 for day_log in data["log"].values()
        for entry in day_log.values()
        if isinstance(entry, dict) and entry.get("done")
    )


def is_done(data, habit_id, day=None):
    return data["log"].get(day or today(), {}).get(habit_id, {}).get("done", False)


def get_minutes(data, habit_id, day=None):
    return data["log"].get(day or today(), {}).get(habit_id, {}).get("minutes", 0)


def get_total_minutes(data, day=None):
    return sum(
        entry.get("minutes", 0)
        for entry in data["log"].get(day or today(), {}).values()
        if isinstance(entry, dict)
    )


def completion_rate(data, habit_id, days=30):
    count = 0
    for i in range(days):
        d = (date.today() - timedelta(days=i)).isoformat()
        if data["log"].get(d, {}).get(habit_id, {}).get("done"):
            count += 1
    return count / days if days > 0 else 0


def update_entry(data, habit_id, day, done=None, minutes=None):
    data["log"].setdefault(day, {})
    entry = data["log"][day].get(habit_id, {"done": False, "minutes": 0})
    if done is not None:
        entry["done"] = done
    if minutes is not None:
        entry["minutes"] = minutes
        if minutes > 0:
            entry["done"] = True
    # auto-done when target met
    habit = next((h for h in data["habits"] if h["id"] == habit_id), None)
    if habit and habit.get("target_minutes") and entry["minutes"] >= habit["target_minutes"]:
        entry["done"] = True
    data["log"][day][habit_id] = entry


def toggle_done(data, habit_id, day=None):
    day = day or today()
    update_entry(data, habit_id, day, done=not is_done(data, habit_id, day))


def format_minutes(minutes):
    if not minutes:
        return "-"
    hours, mins = divmod(minutes, 60)
    if hours and mins:
        return f"{hours}h {mins}m"
    return f"{hours}h" if hours else f"{mins}m"


def parse_time_input(raw):
    raw = raw.strip().lower().replace(" ", "")
    try:
        return int(raw)
    except ValueError:
        pass
    minutes = 0
    h = re.search(r"(\d+)h", raw)
    m = re.search(r"(\d+)m", raw)
    if h:
        minutes += int(h.group(1)) * 60
    if m:
        minutes += int(m.group(1))
    return minutes


def parse_day_input(raw):
    raw = raw.strip()
    if raw.lstrip("-").isdigit():
        return (date.today() - timedelta(days=abs(int(raw)))).isoformat()
    try:
        date.fromisoformat(raw)
        return raw
    except ValueError:
        return today()


def blank():
    console.print()


def divider():
    console.print(Text("  " + "─" * 58, style=Style(color=SEP)))


def pick_habit(data, prompt_text):
    blank()
    for i, habit in enumerate(data["habits"]):
        target = habit.get("target_minutes", 0)
        suffix = f"  ({format_minutes(target)}/日)" if target else ""
        console.print(Text(f"  {i+1}  {habit['name']}{suffix}", style=Style(color=habit_color(i), bold=True)))
    blank()
    raw = Prompt.ask(f"  [{ICE}]{prompt_text}[/{ICE}]").strip()
    try:
        index = int(raw) - 1
        if 0 <= index < len(data["habits"]):
            return index
    except ValueError:
        pass
    return -1


def render(data, day, flash_message=None):
    console.clear()

    habits   = data["habits"]
    is_today = day == today()
    day_obj  = date.fromisoformat(day)

    done_count  = sum(1 for h in habits if is_done(data, h["id"], day))
    best_streak = max((get_streak(data, h["id"]) for h in habits), default=0)
    completions = total_completions(data)
    total_mins  = get_total_minutes(data, day)

    blank()
    header = Text()
    header.append("  習慣トラッカー ", style=Style(color=ICE, bold=True))
    header.append("·", style=Style(color=SEP))
    header.append(f"  {japanese_date(day_obj)}", style=Style(color=MUTED))
    if not is_today:
        delta = (date.today() - day_obj).days
        header.append(f"  (-{delta}d)", style=Style(color=ROSE, bold=True))
    console.print(header)
    blank()

    stats = [
        (f"{done_count}/{len(habits)}", "今日",  CYAN,   True),
        (f"{best_streak}d",             "連続",  VIOLET, best_streak > 0),
        (f"{completions}",              "記録",  TEAL,   True),
        (format_minutes(total_mins),    "時間",  GOLD,   total_mins > 0),
    ]
    stats_row = Text("  ")
    for value, label, color, active in stats:
        c = color if active else DIM
        stats_row.append(f"{value} ", style=Style(color=c, bold=True))
        stats_row.append(f"{label}   ", style=Style(color=c if active else SEP))
    console.print(stats_row)
    blank()
    divider()
    blank()

    if not habits:
        console.print(Text("  習慣なし · no habits yet  press a to add one", style=Style(color=MUTED)))
    else:
        day_labels = "月 火 水 木 金 土 日"

        for i, habit in enumerate(habits):
            color       = habit_color(i)
            done        = is_done(data, habit["id"], day)
            streak      = get_streak(data, habit["id"])
            logged_mins = get_minutes(data, habit["id"], day)
            target      = habit.get("target_minutes", 0)

            row = Text()
            row.append(f"  {i+1} ", style=Style(color=color, bold=True))
            row.append("▌", style=Style(color=color))
            row.append(f" {habit['name']:<22}", style=Style(color=color, bold=done))

            if streak > 0:
                row.append(f" {streak}d ", style=Style(color=GOLD, bold=True))
            else:
                row.append("    ", style=Style(color=DIM))

            if target and logged_mins:
                pct = min(100, int(logged_mins / target * 100))
                row.append(f"{format_minutes(logged_mins)}/{format_minutes(target)} ", style=Style(color=PINK))
                row.append(f"({pct}%)", style=Style(color=TEAL if pct >= 100 else PINK))
            elif logged_mins:
                row.append(f"{format_minutes(logged_mins):<7}", style=Style(color=PINK))
            else:
                row.append(f"{'-':<7}", style=Style(color=DIM))

            if done:
                row.append("  done", style=Style(color=TEAL, bold=True))
            else:
                row.append(" ·", style=Style(color=DIM))

            console.print(row)

            week_row = Text("       ")
            for past_day in last_seven_days():
                filled = is_done(data, habit["id"], past_day)
                is_viewing = past_day == day
                ch = "▓" if filled else "░"
                if is_viewing:
                    week_row.append(ch, style=Style(color=color if filled else STEEL, bold=True, underline=True))
                else:
                    week_row.append(ch, style=Style(color=color if filled else SEP))
                week_row.append(" ")
            week_row.append(" ")
            week_row.append(day_labels, style=Style(color=DIM))
            console.print(week_row)

            if i < len(habits) - 1:
                blank()

    divider()
    footer = Text("  ")
    for key, label in [
        ("1-9", "完了"), ("t", "時間"), ("a", "追加"),
        ("←→", "日"),   ("s", "統計"), ("q", "終了"),
        ("?", "help"),
    ]:
        footer.append(key, style=Style(color=ICE, bold=True))
        footer.append(f" {label}  ", style=Style(color=DIM))
    console.print(footer)

    if flash_message:
        blank()
        console.print(Text(f"  {flash_message}", style=Style(color=TEAL, bold=True)))

    blank()


def render_help():
    console.clear()
    blank()
    console.print(Text("  キー · keybinds", style=Style(color=ICE, bold=True)))
    blank()
    divider()
    blank()
    for key, label in [
        ("1-9", "完了 · toggle done"),
        ("t",   "時間 · log time"),
        ("e",   "編集 · edit past entry"),
        ("h/←", "前日 · prev day"),
        ("l/→", "翌日 · next day"),
        ("0",   "今日 · back to today"),
        ("j",   "移動 · jump to date"),
        ("a",   "追加 · add habit"),
        ("r",   "名前 · rename habit"),
        ("m",   "順番 · reorder habits"),
        ("g",   "目標 · set daily goal"),
        ("s",   "統計 · stats view"),
        ("x",   "出力 · export csv/md"),
        ("u",   "戻す · undo"),
        ("d",   "削除 · delete habit"),
        ("q",   "終了 · quit"),
    ]:
        row = Text("    ")
        row.append(f"{key:<5}", style=Style(color=ICE, bold=True))
        row.append(label, style=Style(color=MUTED))
        console.print(row)
    blank()
    divider()
    blank()
    console.print(Text("  any key to return", style=Style(color=DIM)))
    read_key()


def render_stats(data):
    console.clear()
    habits = data["habits"]

    blank()
    console.print(Text("  統計 · stats", style=Style(color=ICE, bold=True)))
    blank()
    divider()

    if not habits:
        blank()
        console.print(Text("  データなし · no data yet", style=Style(color=MUTED)))
        blank()
        divider()
        blank()
        console.print(Text("  any key to return", style=Style(color=DIM)))
        read_key()
        return

    for i, habit in enumerate(habits):
        hid    = habit["id"]
        color  = habit_color(i)
        streak  = get_streak(data, hid)
        longest = get_longest_streak(data, hid)
        rate_7  = completion_rate(data, hid, 7)
        rate_30 = completion_rate(data, hid, 30)
        total_mins = sum(
            data["log"].get(d, {}).get(hid, {}).get("minutes", 0)
            for d in data["log"]
        )
        total_done = sum(
            1 for d in data["log"]
            if data["log"][d].get(hid, {}).get("done")
        )

        blank()
        console.print(Text(f"  ▌ {habit['name']}", style=Style(color=color, bold=True)))

        row = Text("    ")
        row.append(f"streak {streak}d  ", style=Style(color=GOLD, bold=streak > 0))
        row.append(f"best {longest}d  ", style=Style(color=VIOLET, bold=longest > 0))
        row.append(f"7d {int(rate_7*100)}%  ", style=Style(color=CYAN))
        row.append(f"30d {int(rate_30*100)}%  ", style=Style(color=TEAL))
        row.append(f"total {total_done}  ", style=Style(color=ICE))
        if total_mins:
            row.append(f"time {format_minutes(total_mins)}", style=Style(color=PINK))
        console.print(row)

        heatmap = Text("    ")
        for d in last_n_days(30):
            filled = data["log"].get(d, {}).get(hid, {}).get("done", False)
            heatmap.append("▓" if filled else "░", style=Style(color=color if filled else SEP))
        heatmap.append("  30日", style=Style(color=DIM))
        console.print(heatmap)

    blank()
    divider()

    blank()
    all_days = sorted(data["log"].keys())
    if all_days:
        first = all_days[0]
        span  = (date.today() - date.fromisoformat(first)).days + 1
        total = total_completions(data)
        total_time = sum(
            entry.get("minutes", 0)
            for day_log in data["log"].values()
            for entry in day_log.values()
            if isinstance(entry, dict)
        )
        summary = Text("  ")
        summary.append(f"{first}から  ", style=Style(color=MUTED))
        summary.append(f"({span}日)  ", style=Style(color=DIM))
        summary.append(f"{total}回完了  ", style=Style(color=TEAL))
        summary.append(f"{format_minutes(total_time)} 記録", style=Style(color=GOLD))
        console.print(summary)

    blank()
    console.print(Text("  any key to return", style=Style(color=DIM)))
    read_key()


def log_time(data, day):
    if not data["habits"]:
        return "no habits yet"
    index = pick_habit(data, "番号 · number")
    if index < 0:
        return "cancelled"
    push_undo(data, "log time")
    habit   = data["habits"][index]
    current = get_minutes(data, habit["id"], day)
    hint    = f" (currently {format_minutes(current)})" if current else ""
    console.print(Text("  e.g. 45  1h  1h30m  0=clear", style=Style(color=MUTED)))
    raw  = Prompt.ask(f"  [{GOLD}]{habit['name']}{hint}[/{GOLD}]")
    mins = parse_time_input(raw)
    update_entry(data, habit["id"], day, minutes=mins)
    save_data(data)
    return f"{format_minutes(mins)} logged  {habit['name']}" if mins else f"cleared  {habit['name']}"


def edit_entry(data):
    if not data["habits"]:
        return "no habits yet"
    index = pick_habit(data, "番号 · number")
    if index < 0:
        return "cancelled"
    push_undo(data, "edit")
    habit = data["habits"][index]
    console.print(Text("  e.g. 2025-04-01  or  -1  -2 for days ago", style=Style(color=MUTED)))
    edit_day = parse_day_input(Prompt.ask(f"  [{ICE}]日付 · date[/{ICE}]"))
    cur_done = is_done(data, habit["id"], edit_day)
    cur_mins = get_minutes(data, habit["id"], edit_day)
    console.print(Text(
        f"  {habit['name']}  {edit_day}  done: {'yes' if cur_done else 'no'}  time: {format_minutes(cur_mins)}",
        style=Style(color=STEEL)
    ))
    console.print(Text("  done · time · clear", style=Style(color=MUTED)))
    what = Prompt.ask(f"  [{ICE}]編集 · edit what?[/{ICE}]").strip().lower()
    if what == "done":
        update_entry(data, habit["id"], edit_day, done=not cur_done)
        save_data(data)
        status = "done" if not cur_done else "undone"
        return f"{status}  {habit['name']} {edit_day}"
    elif what == "time":
        mins = parse_time_input(Prompt.ask(f"  [{GOLD}]時間 · new time[/{GOLD}]"))
        update_entry(data, habit["id"], edit_day, minutes=mins)
        save_data(data)
        return f"{format_minutes(mins)} logged  {habit['name']} {edit_day}"
    elif what == "clear":
        data["log"].get(edit_day, {}).pop(habit["id"], None)
        save_data(data)
        return f"cleared  {habit['name']} {edit_day}"
    return "cancelled"


def add_habit(data):
    blank()
    name = Prompt.ask(f"  [{ICE}]習慣名 · habit name[/{ICE}]").strip()
    if not name:
        return "cancelled"
    push_undo(data, "add")
    habit_id = uuid.uuid4().hex[:8]
    console.print(Text("  daily target?  e.g. 30  1h  (enter to skip)", style=Style(color=MUTED)))
    raw_target = Prompt.ask(f"  [{GOLD}]目標 · target[/{GOLD}]", default="").strip()
    target = parse_time_input(raw_target) if raw_target else 0
    data["habits"].append({"id": habit_id, "name": name, "target_minutes": target})
    save_data(data)
    suffix = f"  target: {format_minutes(target)}" if target else ""
    return f"added  {name}{suffix}"


def rename_habit(data):
    if not data["habits"]:
        return "no habits yet"
    index = pick_habit(data, "番号 · number")
    if index < 0:
        return "cancelled"
    push_undo(data, "rename")
    habit    = data["habits"][index]
    new_name = Prompt.ask(f"  [{ICE}]新しい名前 · new name[/{ICE}]").strip()
    if not new_name:
        return "cancelled"
    data["habits"][index]["name"] = new_name
    save_data(data)
    return f"renamed  {new_name}"


def delete_habit(data):
    if not data["habits"]:
        return "no habits yet"
    index = pick_habit(data, "番号 · number")
    if index < 0:
        return "cancelled"
    habit = data["habits"][index]
    if not Confirm.ask(f"  [{ROSE}]delete {habit['name']}?[/{ROSE}]"):
        return "cancelled"
    push_undo(data, f"delete {habit['name']}")
    data["habits"].pop(index)
    for day_log in data["log"].values():
        day_log.pop(habit["id"], None)
    save_data(data)
    return f"deleted  {habit['name']}"


def move_habit(data):
    if len(data["habits"]) < 2:
        return "need 2+ habits"
    index = pick_habit(data, "番号 · which to move")
    if index < 0:
        return "cancelled"
    push_undo(data, "move")
    console.print(Text(f"  moving: {data['habits'][index]['name']}", style=Style(color=BLUE, bold=True)))
    raw = Prompt.ask(f"  [{ICE}]新しい位置 · new position (1-{len(data['habits'])})[/{ICE}]").strip()
    try:
        new_pos = int(raw) - 1
        if 0 <= new_pos < len(data["habits"]):
            habit = data["habits"].pop(index)
            data["habits"].insert(new_pos, habit)
            save_data(data)
            return f"moved  {habit['name']} → #{new_pos + 1}"
    except ValueError:
        pass
    return "cancelled"


def set_goal(data):
    if not data["habits"]:
        return "no habits yet"
    index = pick_habit(data, "番号 · number")
    if index < 0:
        return "cancelled"
    push_undo(data, "goal")
    habit   = data["habits"][index]
    current = habit.get("target_minutes", 0)
    hint    = f" (currently {format_minutes(current)})" if current else ""
    console.print(Text("  e.g. 30  1h  2h30m  0=clear", style=Style(color=MUTED)))
    raw    = Prompt.ask(f"  [{GOLD}]{habit['name']}{hint}  目標 · target[/{GOLD}]")
    target = parse_time_input(raw)
    data["habits"][index]["target_minutes"] = target
    save_data(data)
    if target:
        return f"goal set  {habit['name']} → {format_minutes(target)}/日"
    return f"goal cleared  {habit['name']}"


def export_data(data):
    if not data["habits"]:
        return "no habits yet"

    export_dir = Path.home() / "habit_exports"
    export_dir.mkdir(exist_ok=True)
    stamp = date.today().isoformat()

    csv_path = export_dir / f"habits_{stamp}.csv"
    all_days = sorted(data["log"].keys())
    with open(csv_path, "w", newline="") as f:
        writer = csv.writer(f)
        header = ["date"] + [h["name"] + " (done)" for h in data["habits"]] + \
                 [h["name"] + " (min)" for h in data["habits"]]
        writer.writerow(header)
        for d in all_days:
            row = [d]
            for h in data["habits"]:
                entry = data["log"].get(d, {}).get(h["id"], {})
                row.append("yes" if entry.get("done") else "no")
            for h in data["habits"]:
                entry = data["log"].get(d, {}).get(h["id"], {})
                row.append(entry.get("minutes", 0))
            writer.writerow(row)

    md_path = export_dir / f"habits_{stamp}.md"
    lines = [f"# 習慣トラッカー · {stamp}\n"]
    for habit in data["habits"]:
        hid     = habit["id"]
        streak  = get_streak(data, hid)
        longest = get_longest_streak(data, hid)
        rate_30 = completion_rate(data, hid, 30)
        total_done = sum(1 for d in data["log"] if data["log"][d].get(hid, {}).get("done"))
        total_mins = sum(data["log"].get(d, {}).get(hid, {}).get("minutes", 0) for d in data["log"])
        lines.append(f"## {habit['name']}")
        lines.append(f"- streak: {streak}d  best: {longest}d")
        lines.append(f"- 30d: {int(rate_30*100)}%  total: {total_done}")
        if total_mins:
            lines.append(f"- time: {format_minutes(total_mins)}")
        lines.append("")
    md_path.write_text("\n".join(lines))

    return f"exported  ~/habit_exports/"


def undo_action(data):
    result = pop_undo()
    if result is None:
        return "nothing to undo"
    restored, label = result
    data.clear()
    data.update(restored)
    save_data(data)
    return f"undid  {label}" if label else "undone"


def jump_to_day():
    blank()
    console.print(Text("  e.g. 2025-04-01  or  -1  -2 for days ago", style=Style(color=MUTED)))
    return parse_day_input(Prompt.ask(f"  [{ICE}]日付 · date[/{ICE}]"))


def main():
    data = load_data()

    current_day = today()
    message     = None

    commands = {
        "t": ("時間を記録 · log time",  GOLD,   lambda: log_time(data, current_day)),
        "e": ("編集 · edit entry",      STEEL,  lambda: edit_entry(data)),
        "a": ("追加 · add habit",       TEAL,   lambda: add_habit(data)),
        "r": ("名前変更 · rename",      BLUE,   lambda: rename_habit(data)),
        "d": ("削除 · delete",          ROSE,   lambda: delete_habit(data)),
        "m": ("順番変更 · reorder",     BLUE,   lambda: move_habit(data)),
        "g": ("目標設定 · set goal",    GOLD,   lambda: set_goal(data)),
        "x": ("出力 · export",          STEEL,  lambda: export_data(data)),
        "u": ("戻す · undo",            VIOLET, lambda: undo_action(data)),
    }

    while True:
        render(data, current_day, message)
        message = None

        console.print(Text("  > ", style=Style(color=STEEL)), end="")
        key = read_key()

        if key == "q":
            console.print(Text("\n\n  さようなら\n", style=Style(color=STEEL)))
            break

        elif key == "0":
            current_day = today()

        elif key.isdigit():
            index = int(key) - 1
            if 0 <= index < len(data["habits"]):
                push_undo(data, "toggle")
                habit = data["habits"][index]
                toggle_done(data, habit["id"], current_day)
                save_data(data)
                done    = is_done(data, habit["id"], current_day)
                message = f"{'done' if done else 'undone'}  {habit['name']}"

        elif key == "j":
            render(data, current_day)
            current_day = jump_to_day()

        elif key in ("h", "\x1b[D"):  # left, prev day
            current_day = (date.fromisoformat(current_day) - timedelta(days=1)).isoformat()

        elif key in ("l", "\x1b[C"):  # right, next day
            nxt = (date.fromisoformat(current_day) + timedelta(days=1)).isoformat()
            if nxt <= today():
                current_day = nxt

        elif key == "s":
            render_stats(data)

        elif key == "?":
            render_help()

        elif key in commands:
            label, color, action = commands[key]
            render(data, current_day)
            console.print(Text(f"  {label}", style=Style(color=color, bold=True)))
            message = action()


if __name__ == "__main__":
    main()