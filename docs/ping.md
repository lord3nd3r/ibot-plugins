# 🏓 CTCP Latency Meter (ping)

> **Works with [ibot](https://github.com/lord3nd3r/ibot) (recommended) · Sopel-compatible.** Examples use the `$` prefix; ibot's default is `.`. To load these plugins, see the [Quick start](../README.md#-quick-start-with-ibot).

Measures real IRC CTCP `PING` round-trip latency to you or another user and displays a single-line, color-coded 10-segment Unicode meter bar with an emoji speed badge. Works in channels and PMs.

---

## Setup

**No config needed.**

```
~/.sopel/scripts/ping.py
```

**No data storage.**

---

## Commands

| Command | Description |
|---------|-------------|
| `$ping` | Send a CTCP `PING` to yourself and print your round-trip latency meter. |
| `$ping <nick>` | Send a CTCP `PING` to `<nick>` and print their round-trip latency meter. Pinging the bot itself returns an instant `0.000s` loopback reply. |

### Latency Tiers

| Round-Trip | Bar | Color | Badge |
|------------|-----|-------|-------|
| `< 0.100s` | `▰▰▰▰▰▰▰▰▰▰` | Cyan → bright green | `GODSPEED ⚡` |
| `0.100s – 0.249s` | `▰▰▰▰▰▰▰▰▰▱` | Bright green | `CRISPY 🚀` |
| `0.250s – 0.499s` | `▰▰▰▰▰▰▰▱▱▱` | Green | `SOLID 💨` |
| `0.500s – 0.999s` | `▰▰▰▰▰▱▱▱▱▱` | Yellow | `WARM 📡` |
| `1.000s – 1.999s` | `▰▰▰▱▱▱▱▱▱▱` | Orange | `SLUDGE 🐢` |
| `>= 2.000s` | `▰▱▱▱▱▱▱▱▱▱` | Red | `DIAL-UP 🔥` |
| `> 8s` (no reply) | `▱▱▱▱▱▱▱▱▱▱` | Red | `GHOSTED 💀` |

### Example Output

```
<End3r> $ping
<glitchy> 🏓 PING [End3r] ▰▰▰▰▰▰▰▰▰▱ 0.227s (227ms) CRISPY 🚀
<End3r> $ping glitchy
<glitchy> 🏓 PING [glitchy] ▰▰▰▰▰▰▰▰▰▰ 0.000s (0ms) LOOPBACK ⚡ — I'm already right here 😎
```

---

## Plain-English Triggers

When `ai-multi.py` is loaded and `nl_actions` is enabled (the default), addressing the bot in plain English also runs `$ping`:

- `glitchy ping me` / `glitchy check my ping` / `glitchy what's my ping?`
- `glitchy ping Golden1` / `glitchy check Golden1's ping`
- `glitchy ping yourself`

General questions like `glitchy why is my ping high in cs2?` or `glitchy ping google.com` are left for normal AI chat. To turn off plain-English ping routing while keeping `$ping`, add `ping` to `nl_actions_deny` under `[ai_multi]`.

---

## Details & Limits

- **How it measures:** sends `PRIVMSG <nick> :\x01PING <token>\x01` and matches the incoming `NOTICE` CTCP `PING` reply on both nick (case-insensitive) and unique token using `time.monotonic()`.
- **Timeout:** 8 seconds. Clients or bouncers that block CTCP `PING` (or offline nicks) time out cleanly as `GHOSTED 💀`.
- **Cooldown:** 5 seconds per requester (sent via private notice so it doesn't clutter the channel).
- **Reload-safe:** `shutdown()` cancels any in-flight timeout timers cleanly on `$rehash` / `$reload`.
