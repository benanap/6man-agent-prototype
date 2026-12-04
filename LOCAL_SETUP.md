# 6man local research - start here

1. Keep Ollama running. The downloaded model must be `qwen3:8b`.
2. Double-click **Start 6man.bat**. No API key dialog appears.
3. Leave the server window open. The launcher uses http://127.0.0.1:8766/ when available, reopens an existing owned dashboard, or chooses a nearby free loopback port. The server prints the actual address.
4. Check for **Local Ollama ready - qwen3:8b**.
5. Click **Use sample input**, then **Preview checks** to inspect CSV structure and headline timing without AI calls or saving a review. **Start review** then runs the actual local models and records their tool activity.
6. The default **Six-role research briefing** runs all six roles in order. The sample contains one eligible synthetic headline and one later headline that must be excluded. You can also select the two-role or Researcher-only workflow.
7. Compare **Recorded checks** with the model's prose. The role tabs separate the handoffs. A final Boss research briefing appears only when all six complete; it is not a trading or approval decision.
8. Use **Export handoffs** for text or **Export review JSON** for handoffs, recorded evidence and supplied news (raw CSV contents omitted). Use **Use these inputs** to edit a saved submission for a new review; the original stays saved.
9. Search and filter **Saved reviews**, or load older pages. Use **Check local connection** after starting Ollama or restarting the server; typed instructions and selected files stay intact.

The normal **Start Researcher Dashboard.bat** launcher also defaults to Ollama now. Existing Claude-only ZIP downloads are older versions; use this updated folder or the Local Researcher ZIP.

## Limits
- No API key or paid AI requests. Backend traffic is restricted to fixed loopback Ollama URLs; proxy/redirect use is disabled for this transport. Model identity is fixed to the downloaded qwen3:8b, and cloud-backed metadata is rejected. No fallback to Anthropic.
- Thinking is disabled in the local request. Any thinking field returned by Ollama is ignored, not saved or displayed.
- Start with small samples: up to five text files, 8 KB combined with your prompt and headlines. A second serialized-request context guard rejects oversized conversations instead of silently truncating them.
- Up to three Researcher model requests and five read-only tool calls, then one structured model request for each selected later role (up to eight model requests for the full workflow). All use the same local qwen3:8b sequentially. News receives the full Researcher handoff and eligible supplied headlines, without file access. The four later roles receive selected written handoffs, explicit prior-summary fields and recorded audit facts; they have no tools.
- Set the decision cutoff in your computer's local time zone. Each supplied publication time needs its own time zone. Headlines after the cutoff or without usable timestamps/source links are excluded before the News model call. With no eligible headlines, News reports missing input without calling the model.
- Data inspection is not data verification. Local models can be wrong. The CSV validator provides deterministic structural checks; the model summarizes evidence and missing information.
- Every submitted CSV must have an actual audit tool result before Researcher can complete. If the model skips the audit, the run is marked incomplete and News is blocked; streamed claims are unvalidated. Compare model prose with the recorded tool result.
- Physical file rows include blank lines and quoted multiline records. Duplicate headers, extra/missing fields and empty data are reported explicitly. Malformed CSV that prevents a full scan, or an unsupported column schema, produces a code-generated correction request and stops later roles before another model summary. Never interpret unchecked records as absent data.
- Strategist asks research questions; Coder writes a proposed validation checklist; Risk Manager records evidence risks; Boss synthesizes a final research briefing. These role names do not grant execution or approval rights. Their structured outputs and evidence references are validated before a completed handoff is published.
- Missing news, invalid output, cancellation or a connection error blocks later roles. Completed earlier handoffs remain in history. Reusing saved inputs preserves the exact original cutoff instant, including seconds and ambiguous daylight-saving times, unless you edit it.
- Inputs and responses are saved locally in runtime/runs.sqlite3. Historical approval files and simulator gates are not touched. No code execution, browsing, backtests or orders.
- Recorded evidence includes SHA-256 fingerprints of submitted UTF-8 text and the application source version. These identify what was reviewed; they do not verify a vendor or market-data source.
- Stop requests take effect when the current network read returns (up to 180 seconds). Close the server window when finished.
- A stopping review stays visibly pending until processing actually ends. The Stop control targets its selected review, so an old tab cannot accidentally stop a newer one. If the response to a start request is lost, check the connection; an unchanged retry in the same open tab uses the same request ID and finds the original record.

## Troubleshooting
The launchers probe `python`, then `py -3`, for a usable Python 3.11+. An installed
py launcher with no registered interpreters no longer prevents a working PATH-based
Python from starting 6man. If neither works, install Python 3.11 or newer and enable
its PATH option; nothing is downloaded automatically.

Run `python doctor.py` from this folder for a read-only readiness check. It reports
the Python version, local qwen3:8b availability, owned dashboard address, active/idle
state and whether the running backend matches current source files. It does not
read saved history contents, print tokens/prompts, start a review, install anything,
stop a process or change approvals. `--json` prints metadata; `--no-network` avoids
all local HTTP checks. A stale backend requires an intentional idle server restart;
running the launcher again only reopens the existing owned server.

If the model is unavailable, open Ollama and run `ollama run qwen3:8b` in PowerShell. Reload the dashboard after it is ready. Do not choose a model ending in `:cloud`.

If this workspace already has a running dashboard, launching again reopens its address without changing history or stopping a review. A workspace lock prevents two owned servers from using the same runtime database. The Windows launchers use `--auto-port` to try nearby ports when another workspace owns the preferred one. An explicitly supplied `--port` without `--auto-port` stays fixed. The current standalone copy uses port 8767; the older server on 8766 remains untouched.

Explicit paid Claude access remains optional with `python server.py --provider anthropic`. That mode uses the masked key dialog and can incur charges. It is never selected automatically.

Run tests: `python -m unittest discover -s tests`. Tests use mocked model responses and temporary databases. Official Ollama references: https://docs.ollama.com/api/chat and https://docs.ollama.com/capabilities/thinking .

## Updating this folder
Finish or cancel the owned dashboard's active review before stopping its server
window with Ctrl+C. Replace source files while preserving the existing runtime/
folder, then use Start 6man.bat again. A duplicate launcher reuses the running
server; it does not hot-reload changed Python source. Do not stop another workspace
or alter simulator/source/approval files as part of an update.
