Realizing a TUI app isn't motivating enough at all since you never look at it will be looking into a widget lol


# 習慣トラッカー

Terminal habit tracker. Ayanami Rei inspired color palette(didn't really work well), built for kitty but works in any truecolor terminal.(didn't test)

Python 3.10+, needs [rich](https://github.com/Textualize/rich).

```
./habits.py
```

## Keybinds

```
1-9     完了 · toggle done
t       時間 · log time
e       編集 · edit past entry
h / ←   前日 · prev day
l / →   翌日 · next day
0       今日 · back to today
j       移動 · jump to date
a       追加 · add habit
r       名前 · rename habit
m       順番 · reorder habits
g       目標 · set daily goal
s       統計 · stats view
x       出力 · export csv/md
u       戻す · undo
d       削除 · delete habit
q       終了 · quit
?       help
```

## Overview

Toggle habits done, log time (`45`, `1h`, `1h30m`), set daily goals that auto-complete when hit. Browse past days with `h`/`l` and jump to any date with `j`. Stats view (`s`) has 30-day heatmaps, completion rates, and streak history. Export (`x`) dumps csv and markdown to `~/habit_exports/`.

Atomic saves, daily backup rotation (7 days in `~/.habit_tracker_backups/`), 20-level undo. Respects `NO_COLOR`.

## Data

`~/.habit_tracker.json`

```json
{
  "habits": [
    {"id": "a1b2c3d4", "name": "プログラミング学習", "target_minutes": 60}
  ],
  "log": {
    "2025-04-07": {
      "a1b2c3d4": {"done": true, "minutes": 45}
    }
  }
}
```****
