# 6man

Local six-role research dashboard using downloaded Qwen3 8B through Ollama. Researcher, News Analyst, Strategist, Coder, Risk Manager and Boss run sequentially with visible handoffs. Their output is research for human review; no role can trade, execute code, run historical tests or grant approval.

## Start
1. Keep Ollama running with qwen3:8b installed.
2. Double-click Start 6man.bat.
3. The dashboard opens at http://127.0.0.1:8766/ or a nearby free port. An existing owned dashboard is reused without interrupting reviews.
4. Choose **Use sample input**, optionally **Preview checks** (no AI calls), then **Start review**. The default workflow runs all six research roles. The example prices and headlines are synthetic, and a later headline is excluded by the cutoff.
5. Read **Recorded checks** for code-generated audit facts. Use the role tabs to read each handoff and **Read Boss briefing** after all six complete.
6. Export the handoffs or a review JSON file. **Use these inputs** loads a saved review into a new editable submission without modifying the original.

Saved reviews support instruction search, status/workflow filters and older pages.
**Check local connection** reconnects without clearing your selected inputs. Stop
requests target the current review; later roles do not start after cancellation.
Unchanged retries in an open tab reuse their request ID rather than creating a
duplicate review. A new explicit review still gets a new ID.

For a read-only readiness check, run `python doctor.py`. It checks the downloaded
local model and whether this folder's running server matches its source files.
It leaves active reviews running and does not read saved prompts or evidence.
Use `--json` for metadata output, or `--no-network` to skip all connection probes.

No API key is needed in default local mode. No paid fallback is used. Thinking output is disabled. Use small evidence samples: 8 KB combined prompt, file text and headlines. News Analyst only receives supplied headlines with source links and timezone-aware publication times at or before the decision cutoff. Links are not opened. Missing eligible news produces needs_input without a News model call. Read LOCAL_SETUP.md for limits and troubleshooting.

Strategist frames research questions. Coder proposes validation checks without executing them. Risk Manager runs the guide's 15 checks and returns REJECT, REVISE or APPROVE FOR SIMULATION ONLY: the model proposes, code fills in every check it can decide and keeps the stricter result. Boss writes the guide's nine-part report; its final status (REJECT, INCOMPLETE or APPROVE FOR SIMULATION ONLY) is set by code from the Risk decision and required inputs, and the Boss cannot override REJECT. Every result is labelled MANUAL REVIEW ONLY — NOT BACKTESTED, because no code is ever executed. Missing, invalid or cancelled upstream handoffs stop later roles; every six-role run still saves a final status and a 17-column trade-log row.

Optional **Strategy rules and risk limits** (six-role only) are your own text: market, timeframe, data source, setup, entry, stop, exit, position size, fees and slippage, max loss per trade, max daily loss and liquidity. Empty fields are reported as MISSING. Export one review's trade-log row from the status banner, or all matching six-role reviews from Saved reviews.

Saved reviews stay in runtime/runs.sqlite3. Uploaded files are treated as evidence, not executable instructions. No simulator or historical approval files are modified. Local model output still needs human review; tool results are authoritative for structural CSV issues.

Run tests: python -m unittest discover -s tests

Optional JavaScript helper tests: `node --test tests/test_inputs.cjs`. Node is for development tests only; running the dashboard requires Python and Ollama.

Build the local distribution: `python package_local.py`. The ZIP excludes runtime history, private evidence, simulator references and approval files.
`six-role-preview.png` shows the completed synthetic briefing and its unresolved
evidence notice. The older two-role screenshot records an earlier checkpoint.

After building, `python tests/cold_package_smoke.py --start-server --node PATH_TO_NODE`
checks tests and first launch from a fresh extracted copy, without a model review.
Live and deliberately injected-failure test metadata are in
VERIFICATION_SUMMARY.json and FAULT_ISOLATION_SUMMARY.json. Full inputs and outputs
stay private in runtime/. See DEVELOPMENT.md for test distinctions and maintenance.

Explicit optional paid provider: python server.py --provider anthropic. It is never selected automatically.
