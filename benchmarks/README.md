# Trident shortcut benchmark suite

The suite measures the live shortcut path:

```text
ydotool key injection -> Hyprland bind -> fabric-cli -> Trident handler -> GTK state and animation
```

It discovers the active Hyprland binds, identifies exact key collisions, and refuses to inject shortcuts with side effects or conflicting dispatchers.

## Metrics

Each trial records:

- Key injection to Trident handler-entry latency.
- Key injection to target-state latency.
- Key injection to animation-complete latency.
- GTK frame-clock intervals and jank counts.
- Trident CPU and resident-memory peaks.
- Baseline versus CPU-stressed results.

The focused monitor's live refresh rate supplies the frame budget. Jank is an interval above 1.5 times the budget; severe jank is above 2.5 times.

## Commands

Run with Trident's virtual environment:

```bash
# Inventory every live Trident shortcut and show safety/conflict status.
.venv/bin/python benchmarks/trident_bench.py --list

# Generate reports without injecting keys.
.venv/bin/python benchmarks/trident_bench.py --dry-run

# One idle and one stressed trial for every safe shortcut.
.venv/bin/python benchmarks/trident_bench.py --quick

# Three idle and three stressed trials for every safe shortcut.
.venv/bin/python benchmarks/trident_bench.py

# Focused optimization run.
.venv/bin/python benchmarks/trident_bench.py \
  --only dashboard --only launcher --repeats 5

# Explicit stress shape.
.venv/bin/python benchmarks/trident_bench.py \
  --workers 20 --cpu-load 95 --cpu-method matrixprod
```

Outputs are written under `benchmark-results/<timestamp>/`:

- `report.md`: human-readable comparison and shortcut inventory.
- `results.json`: raw probe events, frame timestamps, metadata, and aggregates.
- `trials.csv`: one row per trial.
- `aggregate.csv`: per-shortcut phase aggregates.
- `checkpoint.jsonl`: compact result appended after each trial, retained if interrupted.
- `stress-ng.log`: load-generator output.

## Safety

Default automation includes only reversible Trident UI actions and CSS reload. It skips:

- Restart commands.
- Wallpaper and theme mutation.
- Caffeine/idle-inhibitor mutation.
- Settings and UI-debug windows.
- Noisy test notifications.
- Any live key combination that also runs another Hyprland dispatcher.

This matters because multiple Hyprland binds on one key execute in order. The inventory must be reviewed before expanding automation.

## Improvement loop

1. Run a complete idle/stress comparison.
2. Rank by stressed handler latency, animation latency, frame p95, severe jank, and Trident CPU peak.
3. Inspect only the worst path.
4. Make one targeted change.
5. Rerun the same shortcut subset with identical workers, load, refresh rate, power profile, and repetition count.
6. Retain the change only when repeated measurements improve and no other safe shortcut regresses.
7. Finish with a full safe-shortcut pass.

`stress-ng` is only a repeatable load generator here. Its bogo-operation count is not used as a Trident performance score.

## Requirements

A running Hyprland and Trident session plus:

- `fabric-cli`
- `hyprctl`
- `ydotool` and `ydotoold`
- `stress-ng`

The default ydotool socket is `$XDG_RUNTIME_DIR/.ydotool_socket`.

## Reference documentation

- Hyprland binds: https://wiki.hypr.land/Configuring/Basics/Binds/
- Hyprland `hyprctl`: https://wiki.hypr.land/Configuring/Advanced-and-Cool/Using-hyprctl/
- GTK 3 frame-clock update: https://docs.gtk.org/gdk3/signal.FrameClock.update.html
- GTK 3 tick callbacks: https://docs.gtk.org/gtk3/method.Widget.add_tick_callback.html
- stress-ng upstream: https://github.com/ColinIanKing/stress-ng
