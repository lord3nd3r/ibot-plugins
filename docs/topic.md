# 📌 topic — Segmented Channel Topic Manager

> **Works with [ibot](https://github.com/lord3nd3r/ibot) (recommended) · Sopel-compatible.** Examples use the `$` prefix; ibot's default is `.`. To load these plugins, see the [Quick start](../README.md#-quick-start-with-ibot).

Treat the channel topic as a list of numbered segments, like Botzilla's `.topic` in `#prowrestling`. Anyone can view the segments; channel halfops/ops, glitchy channel admins, and bot admins can edit them.

---

## Setup

**No config and no API key needed.**

```
~/.sopel/scripts/topic.py
```

The only stored data is an optional per-channel separator saved by `$topic sep` (in the bot database as the channel value `topic_separator`). Channel admins are read from glitchy's existing `grok_channel_admins` list.

---

## Commands

| Command | Who | Description |
|---------|-----|-------------|
| `$topic` / `$topic list` | Anyone | List the topic segments numbered from 0 (`0: ...`, `1: ...`). Says so if the topic is empty |
| `$topic help` | Anyone | One-line usage summary |
| `$topic add <text>` | Ops+ | Append <text> as a new segment |
| `$topic del` | Ops+ | Delete the last segment and announce `Deleting: <segment>` |
| `$topic del <index>` | Ops+ | Delete segment <index> (0-based). Out-of-range indexes are refused; deleting the only segment clears the topic |
| `$topic set <index> <text>` (alias `replace`) | Ops+ | Replace segment <index> with <text> |
| `$topic swap <i> <j>` (alias `move`) | Ops+ | Swap two segments |
| `$topic sep` | Anyone | Show the separator in use (saved, auto-detected, or default) |
| `$topic sep <separator>` | Ops+ | Save the channel's separator, e.g. `|`, `•`, `::`, `//` |
| `$topic sep reset` | Ops+ | Forget the saved separator and auto-detect again |

**Ops+** means channel halfops and up (`+h`, `+o`, `+a`, `+q`), glitchy channel admins, and bot admins/owner.

`$topic` only works in a channel. In a PM it replies that it is channel-only.

### Example Output

```
<Saturn> $topic
<glitchy> 0: Welcome to #prowrestling
<glitchy> 1: Rules: be cool
<glitchy> 2: Card: https://example.com/card
<Saturn> $topic add Tonight 8pm: Raw watch party
<glitchy> Added segment 3: Tonight 8pm: Raw watch party
<Saturn> $topic del 1
<glitchy> Deleting: Rules: be cool
```

---

## Separators

- If a separator was saved with `$topic sep` and appears in the topic, it is used.
- Otherwise the topic is split on the first of ` • `, ` | `, ` :: `, ` // ` found in it (in that order).
- A topic with no separator is one segment (`0: ...`).
- When segments are joined again, the saved separator is used if there is one, otherwise the detected one, otherwise ` | `.

---

## Plain-English Triggers

When `ai-multi.py` is loaded and `nl_actions` is enabled (the default), addressing the bot in plain English runs the same `$topic` code, with the same permission checks:

- `glitchy show the topic` / `glitchy list topic segments` / `glitchy what's the topic?`
- `glitchy add <text> to the topic` / `glitchy append <text> to the topic` / `glitchy put <text> in the topic` / `glitchy add to the topic: <text>`
- `glitchy remove the last topic item` / `glitchy delete the last topic segment`
- `glitchy delete topic <N>` / `glitchy remove segment <N> from the topic`
- `glitchy set topic <N> to <text>` / `glitchy replace topic segment <N> with <text>`
- `glitchy swap topic <i> and <j>`
- `glitchy topic separator` / `glitchy set the topic separator to •`
- `glitchy topic help`

Other topic talk, like `glitchy let's change the topic` or `glitchy what is the topic of this conversation?`, stays with normal AI chat. To turn this routing off while keeping `$topic`, add `topic` to `nl_actions_deny` under `[ai_multi]`.

---

## Details & Limits

- **Length:** edits that would push the topic past the server's `TOPICLEN` (390 bytes if the server doesn't say) are refused with a warning instead of being cut off.
- **One line:** line breaks in added text are collapsed to spaces.
- **Live cache:** after an edit, the bot updates its own copy of the topic right away, so back-to-back edits don't work from a stale topic.
- **Bot without op:** ibot doesn't track `+t`, so the bot can't know whether it needs op to set the topic. If the bot has neither `+h` nor `+o`, it still sends the change and adds a note that it may need `+h`/`+o` if the channel is `+t`.
- **No URL shortening:** there is no link shortener in the other plugins, so URLs are added exactly as typed.

---

*Using Sopel instead? This plugin should also work there: put it in `~/.sopel/scripts/`. See [Using with Sopel](../README.md#-using-with-sopel).*

