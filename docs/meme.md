# 🖼️ meme — Caption Memes

> **Works with [ibot](https://github.com/lord3nd3r/ibot) (recommended) · Sopel-compatible.** Examples use the `$` prefix; ibot's default is `.`. To load these plugins, see the [Quick start](../README.md#-quick-start-with-ibot).

Make classic caption memes (Impact-style top/bottom text) from popular templates.

---

## Setup

**No config and no API key needed.** Images are rendered by [memegen.link](https://memegen.link) and re-uploaded to [sharey.org](https://sharey.org) so the bot posts a short link like `$img`. If the sharey upload fails, the direct memegen.link URL is posted instead.

```
~/.sopel/scripts/meme.py
```

Needs `requests`. **No data storage.**

---

## Commands

| Command | Description | Example |
|---------|-------------|---------|
| `$meme <template> <top text> \| <bottom text>` | Make a meme. Without a `\|`, all the text goes on the bottom. Templates with more panels can take more `\|`-separated parts (up to 4). | `$meme drake bad memes \| good memes` |
| `$meme list` | One-line list of popular template shortcuts | `$meme list` |
| `$meme help` | One-line usage example | `$meme help` |

Popular shortcuts include `drake`, `distracted`, `doge`, `fry`, `buzz`, `success`, `fine`, `sponge`, `change`, `two-buttons`, `brain`, `stonks`, `disaster`, `aliens`, `one-does-not`, `gru`, `harold`, and `wonka`. Any memegen.link template id (about 200) also works.

### Example Output

```
<End3r> $meme drake bad memes | good memes
<glitchy> https://sharey.org/dtcEpq.png
```

Cooldown: 5 seconds per nick.

---

## Plain-English Triggers

When `ai-multi.py` is loaded and `nl_actions` is enabled (the default):

- `glitchy meme drake bad memes | good memes`
- `glitchy make a drake meme: bad memes | good memes`
- `glitchy make me a distracted meme with irc | discord | slack`

To turn this routing off, add `meme` to `nl_actions_deny` under `[ai_multi]`.

---

*Using Sopel instead? This plugin should also work there: put it in `~/.sopel/scripts/`. See [Using with Sopel](../README.md#-using-with-sopel).*
