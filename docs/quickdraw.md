# 🤠 quickdraw — Fast Reaction Game

> **Works with [ibot](https://github.com/lord3nd3r/ibot) (recommended) · Sopel-compatible.** Examples use the `$` prefix; ibot's default is `.`. To load these plugins, see the [Quick start](../README.md#-quick-start-with-ibot).

A zero-setup reaction game: wait for the signal, then be the first to type the cue word. The winner's reaction time is shown in milliseconds and they earn coins in the shared coin economy.

---

## Setup

**No config needed.**

```
~/.sopel/scripts/quickdraw.py
```

Wins and fastest times are stored per channel in `quickdraw.db` in the ibot home directory (created automatically). Coins go into the same economy used by `mug.py` and `beer.py`; if that economy isn't available the game still runs, just without the coin note.

---

## Commands

| Command | Description |
|---------|-------------|
| `$quickdraw` (aliases `$qd`, `$pinggame`) | Start a round in the channel. |
| `$quickdraw stats [nick]` | Your (or another nick's) wins, fastest draw, and average in this channel. |
| `$quickdraw top` | Top 5 by wins in this channel, plus the channel record. |
| `$quickdraw help` | One-line usage note. |

## How a round works

1. Anyone in a channel runs `$quickdraw`. The bot says `🤠 QUICKDRAW! Wait for the signal... false starts lose!`
2. After a random 2.5–6.5 seconds the bot posts a cue word: `BANG`, `DRAW`, `FIRE`, `ZAP`, `BOOM`, `NOW`, `SHOOT`, or `PEW`. `$pinggame` always uses `PONG`.
3. Typing the cue (or `$pong` in a pinggame) **before** the signal is a false start: that nick is called out and can't win that round.
4. The first non-disqualified person to type the cue after the signal wins: `⚡ End3r drew in 412ms! (+25 coins)`. The cue is matched case-insensitively, with or without a leading `$`.
5. If nobody reacts within 15 seconds: `Nobody drew in time... tumbleweeds.`

### Limits

- One round per channel at a time.
- 15-second cooldown per channel after a round ends.
- The countdown runs in a background thread, so the bot keeps responding meanwhile.
- `shutdown()` cancels running rounds on `$reload` / `$rehash`.

---

## Plain-English Triggers

When `ai-multi.py` is loaded and `nl_actions` is enabled (the default):

- `glitchy quickdraw` / `glitchy start quickdraw` / `glitchy let's play quickdraw`
- `glitchy pinggame` / `glitchy start a ping game`
- `glitchy quickdraw top` / `glitchy quickdraw stats`

`$ping` itself is unchanged. To turn this routing off, add `quickdraw` to `nl_actions_deny` under `[ai_multi]`.

---

*Using Sopel instead? This plugin should also work there: put it in `~/.sopel/scripts/`. See [Using with Sopel](../README.md#-using-with-sopel).*
