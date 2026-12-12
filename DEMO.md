# Three-minute demonstration script

**Before you start (not timed):** in PowerShell, from the project folder, start the server with an open model
(`python demo.py --serve --provider ollama --model qwen3:4b`, or `--provider huggingface` with `HF_TOKEN` set).
With no model, run plain `python demo.py --serve`; the page then says *offline planner*. Open
<http://127.0.0.1:8765/agent> and keep `ACCEPTANCE_REPORT.md` open in a second tab.

| Time | Do | Say |
|---|---|---|
| 0:00–0:20 | Show the agent page and the *Orchestrator* badge. | "This is an agentic application. An open-weight model plans the work and calls tools; I only state what I need. Nothing is deployed until a human approves." |
| 0:20–0:45 | Click **Run agent**. | "The request has no address range. The agent noticed, because the validation tool told it so, and it asks me instead of inventing one. The session is paused and saved." |
| 0:45–1:30 | Reply `Use 10.42.0.0/16`. Scroll the **Agent trace**. | "It resubmitted, read the occupied ranges, designed Finance-NonProd and Finance-Prod accounts, and allocated 10.42.1.0/24 and 10.42.2.0/24, skipping the occupied 10.42.0.0/24. Then it rendered the AFT requests and ran the 11-check independent audit. Every decision and tool result is in this trace." |
| 1:30–1:55 | Point to **Security review** and the guardrail column of the README if asked. | "A second, independent reviewer agent critiques the proposal; it's advisory. The model never writes IP ranges or policies; tested code does. Publishing is refused unless the audit passed." |
| 1:55–2:20 | Enter your name, click **Approve and open pull request**. | "Only a human can approve. With a GitHub token this opens a PR in the AFT repository; merging it is what makes AFT create the accounts. Here it records the exact PR as a dry run." |
| 2:20–2:45 | New run: request `Create Finance dev and prod accounts in ap-south-1 using 10.42.0.0/24`. | "The range is fully occupied. Instead of failing, the agent explains why and offers options. If I reply 'stop' it blocks with a reason and publishes nothing; a bigger range lets it recover." |
| 2:45–3:00 | Switch to `ACCEPTANCE_REPORT.md`. | "41 automated tests, re-run from a clean ZIP, cover the agent loop, guardrails, prompt injection and the browser flow. The next live step is a sandbox AWS organization with AFT, so approved PRs create real accounts." |

**Fallback if the browser fails:**
`python demo.py --agent "Create Finance dev and prod accounts in ap-south-1." --answer 10.42.0.0/16 --approve Anand`
