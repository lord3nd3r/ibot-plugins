# 🌐 translate — Quick Single-Line Translation

> **Works with [ibot](https://github.com/lord3nd3r/ibot) (recommended) · Sopel-compatible.** Examples use the `$` prefix; ibot's default is `.`. To load these plugins, see the [Quick start](../README.md#-quick-start-with-ibot).

Translate text in one line. The source language is detected automatically unless you give a language pair.

---

## Setup

**No config and no API key needed.** Translation uses Google Translate's public endpoint, with MyMemory as an automatic fallback.

```
~/.sopel/scripts/translate.py
```

Needs `requests` (already used by other plugins). **No data storage.**

---

## Commands

| Command | Description | Example |
|---------|-------------|---------|
| `$tr <lang> <text>` (alias `$translate`) | Translate `<text>` into `<lang>`; the source language is auto-detected | `$tr en Guten Tag, wie geht es dir?` |
| `translate <lang>` can be a code or a name | Language codes are ISO 639-1 (`de`, `ja`, `zh-CN`…), and names like `german` also work | `$translate german hello friend` |
| `de-en` style source-target pairs also work as the language | `$tr de-en Guten Tag` translates from German to English | `$tr de-en Guten Tag` |
| `$<src>-<dst> <text>` | Shorthand pair form | `$de-en Guten Tag`, `$en-es hello`, `$ja-en こんにちは` |
| `$tr langs` | One-line list of common language codes | `$tr langs` |
| `$tr help` | One-line usage note | `$tr help` |

The shorthand only fires when **both** sides are real language codes, so random hyphenated text like `$foo-bar hello` is ignored.

### Example Output

```
<End3r> $de-en Guten Tag, wie geht es dir?
<glitchy> ↳ [de→en]: Good day how are you?
<End3r> $tr ja good morning
<glitchy> ↳ [en→ja]: おはよう
```

---

## Plain-English Triggers

When `ai-multi.py` is loaded and `nl_actions` is enabled (the default), addressing the bot in plain English also runs `$tr`:

- `glitchy translate Guten Tag to English`
- `glitchy translate to German: good morning` / `glitchy translate to german good morning`
- `glitchy translate hello from english to spanish`
- `glitchy can you translate bonjour to english?`

Questions like `glitchy how do you say hello in Japanese?` or `glitchy what does translate mean?` stay with normal AI chat. To turn this routing off while keeping `$tr`, add `translate` to `nl_actions_deny` under `[ai_multi]`.

---

## Details & Limits

- **One line:** replies are always a single line, with newlines collapsed. Very long translations are cut at a UTF-8-safe point (about 380 bytes) and end with `…`.
- **Input limit:** 1000 characters.
- **Cooldown:** 2 seconds per nick.
- **Fallback:** if Google fails, MyMemory is tried; if both fail the bot says the translation service is unavailable.

---

*Using Sopel instead? This plugin should also work there: put it in `~/.sopel/scripts/`. See [Using with Sopel](../README.md#-using-with-sopel).*
