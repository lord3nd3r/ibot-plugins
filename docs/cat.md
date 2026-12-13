# ᓚᘏᗢ Cat (cat)

> **Works with [ibot](https://github.com/lord3nd3r/ibot) (recommended) · Sopel-compatible.** Examples use the `$` prefix; ibot's default is `.`. To load these plugins, see the [Quick start](../README.md#-quick-start-with-ibot).

Print a random unicode cat.

---

## Setup

**No config needed.**

```
~/.sopel/scripts/cat.py
```

**No data storage.**

---

## Commands

| Command | Description |
|---------|-------------|
| `$cat` | Say one of 15 unicode cats (never the same one twice in a row) |
| `$cat` mid-sentence | Typing `$cat` anywhere in a message (e.g. `need to eat some $cat` or `need to eat some $cat!`) prints a cat too |

---

## Example

```
<User> $cat
<Glitchy> ฅ^•ﻌ•^ฅ
<User> need to eat some $cat
<Glitchy> ᓚᘏᗢ
```

Messages that start with `$` are handled as normal commands, so `$cat` at the start of a line prints exactly one cat.

---

*Using Sopel instead? This plugin should also work there: put it in `~/.sopel/scripts/` and any config section in `~/.sopel/default.cfg`. See [Using with Sopel](../README.md#-using-with-sopel).*
