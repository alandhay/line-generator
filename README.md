# line-generator

Turn a JSON script into a multi-voice [ElevenLabs](https://elevenlabs.io) performance,
then play it back with a teleprompter that highlights each line as it's delivered.

```
script.json ──assign──▶ script.voices.json ──generate──▶ audio/*.mp3 ──play──▶ teleprompter
```

Write a scene as structured JSON. The tool works out which voice each character
should have, synthesises every line, and performs it back to you with the script
scrolling in sync — the current line lit up, the ones around it dimmed for context.

The bundled sample is a fragment of *Hamlet*, Act I Scene V: the Ghost tells his
son he was murdered.

```
┌──────────────────── Hamlet — Act I, Scene V (excerpt) ─────────────────────┐
│                                                                           │
│    GHOST OF HAMLET'S FATHER: So art thou to revenge, when thou shalt hear. │
│                                                                           │
│    HAMLET: What?                                                          │
│                                                                           │
│  ▶ GHOST OF HAMLET'S FATHER                                               │
│    I am thy father's spirit, doomed for a certain term to walk the night,  │
│    and for the day confined to fast in fires...                           │
│    (the great revelation)                                                 │
│                                                                           │
│    GHOST OF HAMLET'S FATHER: List, list, O, list!                         │
│                                                                           │
│  ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━         11/18  playing     │
└──────────────────────────── space/ctrl-c to stop ─────────────────────────┘
```

---

## Quick start

```bash
git clone https://github.com/alandhay/line-generator
cd line-generator
pip install -e .

cp .env.example .env        # paste your ElevenLabs API key into it
line-generator run scripts/hamlet_act1_scene5.json
```

`run` does the whole pipeline: assign voices → synthesise → play.

Prefer not to install? Everything works via `PYTHONPATH=src python -m line_generator ...`.

### Commands

| command | what it does |
| --- | --- |
| `validate <script>` | Check the JSON parses and every line references a real character |
| `voices` | List the voices in your ElevenLabs library (`--search` to filter) |
| `assign <script>` | Give each character a distinct voice; writes an editable voice map |
| `generate <script>` | Synthesise every spoken line, skipping anything already cached |
| `play <script>` | Teleprompter playback of the generated audio |
| `export <script>` | Write a web bundle (`performance.json` + audio) for the React autocue |
| `run <script>` | assign (if needed) → generate → play |

Two front-ends consume what the CLI produces: a **React autocue** that scrolls
the script in sync with playback, and an **MCP App** that renders that autocue
inside Claude Desktop. See below.

---

## How it works

### 1. Load

A script is a single JSON file: metadata, a cast list, and an ordered list of
lines. It's validated with pydantic on load, so a typo'd character reference or
a duplicate line id fails immediately with a pointed error rather than halfway
through a paid render.

### 2. Assign

`assign` pulls your ElevenLabs voice library and scores every voice against each
character's `voice_hints`, matching against the voice's name, description and
labels through a small synonym table (`deep` ↔ `resonant` ↔ `husky`, `old` ↔
`mature` ↔ `wise`, and so on). Gender is weighted hardest — close to a hard
constraint — with age, accent and tone contributing progressively less.

Two details make the result better than a naive pass:

- **Distinctness.** Voices are handed out without replacement, so no two
  characters sound alike. (With more characters than voices it falls back to
  reusing the best match rather than failing.)
- **Confidence ordering.** Characters are served in order of how decisively they
  can be matched — measured as the gap between their best and second-best voice.
  A character with sharp hints claims its ideal voice before a vaguely-described
  one takes it by accident.

Delivery settings are derived from the same hints: a `solemn, deep` character
gets high stability and a slower rate; an `intense, urgent` one gets lower
stability, more style, and a touch more speed.

**This is a heuristic, and it is meant to be overridden.** Its whole output is a
plain JSON file you can edit. Swap a `voice_id`, retune the settings, re-run
`generate`. Re-running `assign` is additive — it fills in unassigned characters
and leaves your edits alone. `--reassign` starts from scratch.

### 3. Generate

Each line is synthesised through the ElevenLabs `text_to_speech` API and written
to `audio/<script-id>/<line-id>__<hash>.mp3`.

That hash is the interesting part. It covers the line's text, its voice, its
voice settings, the model and the output format — everything that affects the
resulting audio. So:

- Editing one line re-renders exactly that line.
- Changing a character's voice re-renders only that character.
- Changing nothing costs nothing.
- Stale files from edited lines are pruned automatically.

Iterating on a script therefore costs pennies rather than a full re-render each
time. `--force` re-renders everything regardless.

### 4. Play

Playback decodes each clip and starts it without blocking, so the display can be
driven from the clip's real duration — the progress bar tracks actual audio
position rather than a guess. The teleprompter shows a window around the current
line: speaker name in the character's colour, the line itself in bright text,
the stage direction beneath in italics, and neighbouring lines dimmed. Stage
directions are displayed but never spoken. `pause_after` inserts the beat
between lines that makes it read as a scene rather than a queue.

Audio goes through `sounddevice`, falling back to `ffplay` if that's unavailable
or the file won't decode. Ctrl-C stops cleanly mid-scene.

---

## The script format

One file describes the whole scene. Comments below are illustrative — real JSON
doesn't allow them.

```jsonc
{
  "id": "hamlet-act1-scene5",              // used for the audio cache directory
  "title": "Hamlet — Act I, Scene V (excerpt)",
  "author": "William Shakespeare",

  "characters": [
    {
      "id": "GHOST",                       // what lines reference
      "name": "Ghost of Hamlet's Father",  // shown in the teleprompter
      "description": "The murdered king, returned from purgatory.",
      "voice_hints": {                     // all optional; drive auto-assignment
        "gender": "male",
        "age": "old",
        "accent": "british",
        "tone": "deep, resonant, solemn"
      },
      "color": "cyan"                      // any Rich colour name
    }
  ],

  "lines": [
    {
      "id": "L001",
      "type": "stage",                     // displayed, never spoken
      "text": "Enter GHOST and HAMLET, apart from the others."
    },
    {
      "id": "L002",
      "character": "GHOST",                // required unless type is "stage"
      "text": "Mark me.",
      "direction": "low, absolute",        // shown on screen; not spoken
      "pause_after": 0.8                   // silence before the next line
    }
  ]
}
```

### Field reference

**Top level** — `id` (string, required), `title` (required), `author`
(optional), `characters` (required), `lines` (required).

**Character**

| field | required | notes |
| --- | --- | --- |
| `id` | yes | Unique. Referenced by lines. |
| `name` | yes | Display name; shown uppercased in the teleprompter. |
| `description` | no | Free text. Also fed into voice matching. |
| `voice_hints` | no | `gender`, `age`, `accent`, `tone` — all optional strings. |
| `color` | no | Rich colour name. Defaults to `white`. |

**Line**

| field | required | notes |
| --- | --- | --- |
| `id` | yes | Unique — this keys the audio cache. |
| `type` | no | `speech` (default) or `stage`. |
| `character` | for speech | Must match a character `id`. Ignored for stage lines. |
| `text` | yes | What's spoken, or the stage direction itself. |
| `direction` | no | Acting note. Displayed, not spoken. |
| `pause_after` | no | Seconds of silence after the line. Defaults to `0.4`. |

Line ids must be unique across the script, and every `character` must resolve —
both are enforced at load.

### The voice map

`assign` writes `<script>.voices.json` alongside the script:

```json
{
  "model_id": "eleven_multilingual_v2",
  "output_format": "mp3_44100_128",
  "assignments": {
    "GHOST": {
      "voice_id": "onwK4e9ZLuTAKqWW03F9",
      "voice_name": "Daniel - Steady Broadcaster",
      "settings": {
        "stability": 0.6,
        "similarity_boost": 0.8,
        "style": 0.2,
        "use_speaker_boost": true,
        "speed": 0.92
      }
    }
  }
}
```

It's kept separate from the script on purpose: the script is the creative
artifact and the voice map is a rendering decision. You can hold one fixed and
iterate on the other, or keep several voice maps for the same scene and pass
`--voice-map` to pick a casting.

---

## Architecture

Each module has one job, arranged so the expensive and impure parts stay at the
edges.

| module | role |
| --- | --- |
| `models.py` | Script and voice-map schemas (pydantic), validation, cache-key hashing |
| `voices.py` | ElevenLabs client construction, voice listing, assignment scoring |
| `tts.py` | Synthesis, caching, the manifest, stale-file pruning |
| `export_web.py` | Build the `performance.json` timeline + web bundle from generated audio |
| `player.py` | Non-blocking audio playback with backend fallback |
| `teleprompter.py` | The Rich playback view |
| `cli.py` | Typer commands; the only module that talks to the terminal |

Front-ends: `web/` (React autocue — standalone and the shared `<Autocue>`
component) and `mcp_server/` (Python MCP App server that reuses this pipeline and
serves that component to Claude Desktop).

```
cli.py
 ├── models.py ← the shared vocabulary; depends on nothing
 ├── voices.py ────▶ ElevenLabs API (voice library)
 ├── tts.py ───────▶ ElevenLabs API (synthesis) ──▶ audio/ + manifest.json
 └── teleprompter.py
      └── player.py ─▶ sounddevice │ ffplay
```

The shape worth calling out: **every stage's output is a file you can read and
edit.** The script is JSON, the casting is JSON, the manifest is JSON, the audio
is mp3 on disk. Nothing important lives only in memory, which is what makes each
step independently re-runnable and the cache trustworthy. It also means you can
intervene anywhere — hand-edit a casting, delete one audio file to force its
re-render, or diff two runs.

`models.py` has no I/O and no dependency on the other modules, so validation and
cache-key logic can be exercised without an API key or a sound card.

---

## Web autocue

A React front-end (`web/`) that scrolls the script like a broadcast autocue —
text glides smoothly upward past a fixed reading line, the current line brightest
and its neighbours fading with distance, in exact sync with the audio.

```bash
line-generator generate scripts/hamlet_act1_scene5.json   # if not already voiced
line-generator export   scripts/hamlet_act1_scene5.json   # writes web/public/performances/…
cd web && npm install && npm run dev                       # http://localhost:5173
```

How the sync works: each spoken line is its own clip. The engine plays clips
sequentially through one `<audio>` element and drives the scroll from the
element's real `currentTime`, so it's self-correcting rather than a guessed
timeline. Unvoiced lines (stage directions, or anything not yet generated) are
paced by a wall clock instead, and `pause_after` inserts the beat between lines.

The component is deliberately split so it can be reused:

- **`web/src/autocue/`** — a pure, host-agnostic `<Autocue performance={…}
  resolveAudioUrl={…} />` plus its engine. It knows nothing about where the data
  came from.
- **`web/src/App.tsx`** — the standalone data-source: fetches `performance.json`
  over HTTP. This is the *only* file the MCP App below replaces.

`npm run build` emits a single self-contained `index.html`.

## MCP App (Claude Desktop)

`mcp_server/` is a local **MCP App server** (Python, `FastMCP`) that lets Claude
drive the pipeline through tools and renders the autocue **as an interactive
panel inside Claude Desktop**. It runs on your machine — nothing is published.

```bash
cd web && npm install && npm run build:mcp && cd ..   # build the panel UI
# add mcp_server/server.py to claude_desktop_config.json, restart Claude, then:
#   "perform the Hamlet scene"  →  the autocue renders in the conversation
```

It reuses the CLI pipeline directly (no duplication) and the same `<Autocue>`
component (only the data-source swaps: `web/src/mcp-app.tsx` pulls the
performance from the host instead of fetching it). Audio is delivered to the
sandboxed panel inlined as `data:` URIs, so it needs no network access. Tools:
`list_scenes`, `assign_voices`, `generate_audio` (the only one that spends
credits, and only when called), `perform_scene`, and an app-only
`get_performance`. Full setup and the Claude Desktop config are in
[`mcp_server/README.md`](mcp_server/README.md).

---

## How this was built

This project was scaffolded in a single session with
[Claude Code](https://claude.com/claude-code) (Opus 4.8), using the **ElevenLabs
MCP server** as a live window onto the API while the code was being written.

The MCP server mattered more than as a convenience. Rather than writing voice
handling against a remembered API shape and hoping, the actual voice library was
queried mid-build — real voice ids, real names, real labels — and those informed
both the synonym table the matcher uses and the sample script's `voice_hints`.
Two lines were then rendered through the MCP's `text_to_speech` with the exact
settings the app generates, confirming the parameters produced the intended
performance before a single credit was spent through the app itself.

The build ran roughly:

1. **Clarify before scaffolding.** Four decisions were settled up front — SDK vs.
   MCP-driven synthesis, how casting should work, what playback should look
   like, and which Hamlet fragment to use — because each one changes the
   architecture rather than just the details.
2. **Query the real voice library** over MCP to ground the matching logic.
3. **Write the modules**, schema-first, keeping I/O at the edges.
4. **Verify offline what could be verified offline.** Auto-assignment was tested
   against a stub of the real voice metadata; playback and the teleprompter were
   driven end-to-end with locally synthesised sine tones, so the display/audio
   sync loop was proven without spending credits.
5. **Fix what testing surfaced.** Two real bugs came out of this: `middle-aged`
   had been listed as a synonym for `old`, which quietly made the age hint
   almost meaningless; and the `▶` cursor crashed on legacy cp1252 Windows
   consoles, so the glyphs now degrade to ASCII when the terminal can't take
   them.
6. **Render real audio over MCP** and confirm the app's own decoder handled
   genuine ElevenLabs mp3 output.

Worth being straight about what that leaves: the two live SDK calls
(`voices.get_all` and `text_to_speech.convert`) were verified by signature
inspection against `elevenlabs` 1.59 and exercised through the MCP with matching
parameters, but the packaged app's own network path is first exercised when you
add your key and run it.

---

## Requirements

- Python 3.10+
- An ElevenLabs API key (`ELEVENLABS_API_KEY`, read from `.env`)
- Audio out via `sounddevice`, or `ffplay` on `PATH` as a fallback
- A modern terminal — Windows Terminal, VS Code, iTerm, or similar. The
  teleprompter uses the alternate screen buffer and box-drawing characters; it
  degrades to ASCII on legacy consoles but looks considerably better on a
  capable one.

## Licence

MIT. The *Hamlet* text is public domain.
