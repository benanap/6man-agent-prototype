# Claude Six: Connected Researcher

A local dashboard that runs a tool-using Claude research agent over text and CSV files you submit. The agent's tool activity and handoff notes stream into the browser, and every run is saved to a local SQLite history.

## What it does

- Calls the Anthropic Messages API with a small set of read-only tools for reading submitted text and checking CSV structure.
- Streams model output to the dashboard as it arrives.
- Caps each run: up to 3 model requests, 2,048 output tokens per request, 5 tool uses, and 5 files or 90 KB of combined text.
- Saves prompts, outputs, and activity to SQLite, so runs can be reviewed after a restart.

## Design choices

- **Credentials:** the API key comes from the `ANTHROPIC_API_KEY` environment variable or a masked entry dialog. It is held in memory only and is never written to the database, logs, or the web page.
- **Local only:** the server listens on 127.0.0.1 and rejects cross-origin requests that change state.
- **Read-only tools:** no web access, no arbitrary filesystem access, and no code execution.
- **Cancellation:** a stop request interrupts the stream. Interrupted runs are labeled as such and are never retried automatically.

## Testing

18 unit tests use a mocked Claude stream and temporary databases. They cover the message loop, SSE parsing, read-only tools, input truncation, cancellation, cross-origin protection, history persistence, interrupted-run status, and a check that the API key never appears in the database.

```
python -m unittest discover -s tests -v
```

## Status

The UI and test suite are verified offline. Live calls to the Anthropic API have not yet been run end to end, because they need an API key with available credit. Live verification is the next milestone. Five of the six planned agent roles are not implemented yet; only the Researcher is.

## Requirements

Python 3.11 or newer. No third-party packages are needed.

## Running

- **Windows:** double-click `Start Researcher Dashboard.bat`, then open http://127.0.0.1:8766/.
- **Offline UI, no key:** `python server.py --no-key`
- **Different port:** `python server.py --port 8767`
