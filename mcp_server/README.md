# line-generator MCP App server

Exposes the line-generator pipeline to an MCP host as tools, and serves the
React autocue as an **interactive UI panel that renders inside Claude Desktop**.
Runs entirely on your machine — nothing is published online.

```
Claude Desktop ──stdio──▶ mcp_server/server.py (Python, local subprocess)
                              ├─ list_scenes / assign_voices / generate_audio
                              ├─ perform_scene  ──▶ renders the autocue panel
                              └─ get_performance ──▶ timeline + audio (data URIs)
```

It reuses the exact same Python pipeline as the CLI (`src/line_generator`) — no
logic is duplicated. The server is modelled on the ext-apps `say-server`.

## Tools

| tool | model-visible | spends credits | purpose |
| --- | :--: | :--: | --- |
| `create_scene` | ✓ | | Save a new performable scene from a structured script (the model converts raw text → schema) |
| `list_scenes` | ✓ | | List scenes and how many lines are voiced |
| `assign_voices` | ✓ | | Cast each character to a distinct voice (writes an editable map) |
| `generate_audio` | ✓ | **yes** | Synthesise the scene's lines (auto-casts if unassigned; cached; only called explicitly) |
| `perform_scene` | ✓ | | Open the autocue panel for a scene |
| `get_performance` | app-only | | Timeline + audio (data URIs) the panel pulls; hidden from the model |

### Making a scene from your own text

Paste a script (or describe one) into the chat and ask Claude to perform it.
Claude converts your text into the scene schema, calls `create_scene` to save
it, then `generate_audio` (this is the credit-spending step — it auto-casts
voices first if you haven't run `assign_voices`) and `perform_scene`. The whole
"send a script → hear it performed" loop is those three tools.

Audio reaches the sandboxed panel inlined as `data:` URIs, so the UI needs no
network access (the host CSP allows `media-src data:`).

## One-time setup

```bash
# 1. Build the UI the server serves (from the repo root)
cd web && npm install && npm run build:mcp && cd ..

# 2. Make sure your ElevenLabs key is in .env at the repo root
#    (server.py loads it regardless of where the host launches it)
#    ELEVENLABS_API_KEY=sk_...
```

Python deps: `pip install -e .` plus `pip install "mcp>=1.26"` (the server also
uses `uvicorn`/`starlette` only for the optional HTTP mode).

## Register with Claude Desktop

Edit `claude_desktop_config.json`
(Windows: `%APPDATA%\Claude\claude_desktop_config.json`,
macOS: `~/Library/Application Support/Claude/claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "line-generator": {
      "command": "python",
      "args": ["C:\\Users\\aland\\OneDrive\\My Documents\\Engineering\\11labs\\line-generator\\mcp_server\\server.py"]
    }
  }
}
```

Use the absolute path to `server.py`. The key comes from the repo `.env`; if you
prefer, put it in an `"env": { "ELEVENLABS_API_KEY": "sk_..." }` block instead.
Restart Claude Desktop, then ask it to *"perform the Hamlet scene"* — it calls
`perform_scene` and the autocue appears in the conversation.

## Claude Code (this CLI)

Claude Code can call the **tools** (it won't render the panel — inline UI is a
Desktop/claude.ai feature):

```bash
claude mcp add line-generator -- python "<repo>/mcp_server/server.py"
```

## Testing over HTTP

For a browser MCP host (e.g. the ext-apps `basic-host`) run it with CORS:

```bash
python mcp_server/server.py --http     # http://127.0.0.1:3001/mcp
```

## How the UI is wired

The panel is our standalone `<Autocue>` component, unchanged. Only the
data-source differs: `web/src/mcp-app.tsx` obtains the performance from the host
(via `perform_scene` → `get_performance`) instead of fetching a file. That's the
seam we designed for from the start — `<Autocue>` never knew where its data came
from.
