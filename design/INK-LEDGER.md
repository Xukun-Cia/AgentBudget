# Graphite glass

AgentBudget 2.5 is one sheet of frosted glass with a ring per tracked provider. The layout follows [GlassUsage](https://github.com/bubb4rd/GlassUsage), a macOS menu bar app: ring gauge on the left, a large countdown beside it, the exact reset time below. The footer capsule follows [AI Usage](https://github.com/burakgon/ai-usage-menubar). Everything is drawn in Cairo here; no code or artwork was copied.

**Reading order.** The ring and its figure show the remaining percent, under the title 剩余额度. The countdown is the largest text. Provider name, reset time, and used percent are quiet.

**Color.** Only the rings carry color: green, amber at the warning threshold, orange-red at the critical one. The track is the same hue at low opacity. Thresholds judge the used percent.

**Glass.** `backdrop.py` stacks the wallpaper and the windows below ours, so the card never photographs itself. `glass.py` shrinks, blurs, and tone-maps that picture: dark glass pulls bright areas down and light glass pulls dark areas up, which keeps text readable on any desktop. The blur is redone only when the picture changes. Without X11 the panel is a denser plain sheet.

**Size.** 360 wide. The height follows the number of tracked providers, and every size setting scales the whole canvas.

**Mark.** The app icon is the card's own ring on a graphite glass tile. The top bar uses the bare ring, whose color follows the most severe tracked provider.

The top bar label is ` C 56%  ·  A 12%  ·  G 4%` (fictional values), limited to tracked providers. A width guide keeps it from shifting. A cached value keeps a tilde.

The preview uses fixed fictional values from `scripts/render_card_preview.py`.

![Dark and light](agentbudget-v2.5-preview.png)
