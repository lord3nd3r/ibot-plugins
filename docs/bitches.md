# 💅 Bitches (bitches)

> **Works with [ibot](https://github.com/lord3nd3r/ibot) (recommended) · Sopel-compatible.** Examples use the `$` prefix; ibot's default is `.`. To load these plugins, see the [Quick start](../README.md#-quick-start-with-ibot).

Rounds up some bitches for you or another nick, Gone in 60 Seconds style, in honor of Great-Great-Grandaddy End3r Bobbert Sr.'s final wish.

---

## Setup

**No config needed.**

```
~/.sopel/scripts/bitches.py
```

**No data storage.**

---

## Commands

| Command | Aliases | Description |
|---------|---------|-------------|
| `$bitches [nick]` | `$bitch` | Deliver a random bitches bit to yourself, or to `[nick]` if given. Replies are a mix of `/me` actions and normal lines: heist-style deliveries, bitch radar scans, bitch audits, "No bitches?" checks, VIP limo drops, and the race for Grandaddy Bobbert Sr.'s fortune. Counts range from 0 to a million. |

Only the first word after the command is used as the nickname. There is a 10-second cooldown per user per channel; requests during the cooldown are silently ignored, and the same reply is never used twice in a row in a channel.

Plain-English requests addressed to the bot ("glitchy get me some bitches", "glitchy give Syndus some bitches", "glitchy send some bitches to Syndus", "glitchy send Syndus some bitches") run `$bitches` too.

---

## Examples

```
<Syndus> $bitches
<Glitchy> 📡 Bitch radar scan for Syndus: 1,337 bitches detected. Certified bitch magnet. 🧲

<Syndus> $bitches End3r
* Glitchy revs up the Mustang, hits the docks at midnight and delivers 42 bitches to End3r, Gone in 60 Seconds style 🏎️💨
```

---

*Using Sopel instead? This plugin should also work there: put it in `~/.sopel/scripts/` and any config section in `~/.sopel/default.cfg`. See [Using with Sopel](../README.md#-using-with-sopel).*
