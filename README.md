# AgentDesk — Hindi/Hinglish Voice AI Agent

> **Bolo. Ho jayega.** A voice-first AI agent that understands Hindi,
> Hinglish and English — spoken or typed — and actually does things:
> opens websites, searches, writes notes, remembers facts, manages todos,
> splits bills, calculates EMIs, and answers free-form questions with an
> NVIDIA LLM brain. Sensitive actions (email, delete, payment) **stop and
> ask for explicit approval** — and are only simulated in this MVP.

Built by **Shaurya Srivastava**. Python standard library only — zero
`pip install`, no API key in code, ever.

## Run it (30 seconds)

```bash
cd agentdesk
python3 server.py
# open http://127.0.0.1:8765 in Chrome or Edge
```

Voice uses the browser Web Speech API (`hi-IN` / `en-IN`); typing always works.

### Brain modes

| Mode | How | Behaviour |
|---|---|---|
| `nvidia-llm+rules` (default here) | NVIDIA connector helper present | Known commands run instantly via local rules; free-form Hindi/Hinglish goes to NVIDIA Nemotron (`nvidia/nemotron-3.5-lightning-30b-a3b`, `max_tokens=1000`) for intent + chat, with memory context |
| `demo-rules` | `AGENTDESK_BRAIN=rules` or no helper | Fully offline, deterministic rules only |
| LLM-first | `AGENTDESK_LLM_FIRST=1` | LLM proposes every intent, rules are the fallback |

The NVIDIA key lives in Muse's Secure Vault and reaches requests through
the connector helper (`~/workspace/custom-connectors/custom.nvidia/bin/chat.py`).
It is never in this repo, env files, or logs. On a plain clone without the
helper, AgentDesk still runs in rules mode; optionally set your own
OpenAI-compatible `LLM_API_KEY` (see `.env.example`).

## Try saying / typing

| Command | What happens |
|---|---|
| `YouTube kholo` / `open github` | Opens the site |
| `python jobs search karo` | Web search |
| `note banao: kal 11 baje interview hai` | Markdown note in `notes/`, indexed in memory |
| `yaad rakho mera interview kal hai` | Fact saved to `memory.json` |
| `todo add karo resume bhejna hai` | Todo saved |
| `mere kaam dikhao` / `todo 1 done karo` | List / complete todos |
| `kya yaad hai tumhe` | Recall facts + todos + notes |
| `bhai remote job kaise milegi` | Free-form answer from NVIDIA brain |
| `2400 ka bill 4 logo mein baanto` | ₹660 per person (10% tip) |
| `2027-02-19 tak kitne din` | Days-until countdown |
| `EMI 500000 par 10% 5 saal` | Monthly EMI + total |
| `email bhejo HR ko` | **Approval card** — nothing sends without your click |
| `help` | All commands |

## Architecture

```
Browser (static/index.html)
  ├─ Web Speech API (hi-IN / en-IN) → transcript, speech-synthesis replies
  ├─ text input fallback, example chips, approval card UI
  │        POST /api/command · /api/approve · GET /api/health /api/tools /api/memory
Python server (server.py, stdlib http.server, 127.0.0.1 only)
Agent core (agent.py)
  ├─ 1. sensitive-action gate (local, always first — LLM cannot bypass)
  ├─ 2. rule parser: instant known commands (Hindi/Hinglish/English)
  ├─ 3. NVIDIA brain: free-form intent JSON + chat, memory context,
  │     model only proposes tool+args; tools execute locally
  ├─ 4. rule fallback if the LLM errors/times out/returns junk
  └─ tools: open_website · search_web · create_note · remember ·
            add_todo · list_todos · complete_todo · recall ·
            split_bill · days_until · emi_calculator · chat ·
            sensitive_action (approval-gated, simulated)
Memory (memory.json, gitignored): facts · todos · note index · last 50 commands
```

Design choices worth talking about in an interview:

- **Safety gate before capability.** Sensitive verbs are detected locally
  *before* any LLM call, so a model can never talk the agent into sending
  or deleting something. Approved sensitive actions are simulated.
- **Rules fast, LLM smart.** Deterministic commands never wait on a model;
  only free-form language pays LLM latency. Either layer failing still
  leaves a working agent.
- **Secret hygiene.** The API key is vault-held and injected by the
  connector helper; the reasoning-model quirk (`content: null`) is handled
  by demanding final-answer-only JSON and never dumping chain-of-thought.
- **Zero-dependency, localhost-only.** Auditable stdlib backend; notes and
  memory stay on your disk.

## 60-second demo script

1. **0–10s** — Start server, open page. Point at the header:
   “NVIDIA brain + rules · memory on.”
2. **10–20s** — Say **“YouTube kholo”** → tab opens, agent speaks back.
3. **20–30s** — Say **“yaad rakho mera interview kal 11 baje hai”**, then
   **“todo add karo resume bhejna hai.”**
4. **30–40s** — Ask free-form: **“bhai remote job ke liye sabse pehle kya
   karun?”** → NVIDIA brain answers in Hinglish.
5. **40–50s** — Say **“kya yaad hai tumhe”** → recalls the interview + todo.
   Memory survived because it is persisted, not chat context.
6. **50–60s** — Type **“email bhejo HR ko”** → approval card. Cancel it:
   “Sensitive kaam bina meri permission ke nahi hota — yahi AgentDesk hai.”

## Tests

```bash
python3 -m unittest discover tests -v
```

15 tests: Hinglish/English parsing, every tool, note files, memory
persistence (remember/recall, todo lifecycle, note indexing), brain
chat/tool routing (mocked), LLM-failure rule fallback, and both approval
outcomes. Live-verified separately against the real NVIDIA endpoint.

## Resume bullets (truthful, pick 2–3)

- Built **AgentDesk**, a Hindi/Hinglish voice AI agent (Python + Web Speech
  API `hi-IN`/`en-IN`) that executes spoken commands — opening sites, web
  search, notes, todos, bill splitting, EMI — and answers free-form
  questions via an NVIDIA Nemotron LLM brain with persistent local memory
  (facts/todos/notes recalled across sessions).
- Designed a hybrid rules + LLM architecture: deterministic local parsing
  for instant known commands, LLM intent classification (final-answer JSON,
  memory context) for free-form language, automatic rule fallback on any
  model failure — zero-dependency stdlib backend, localhost-only.
- Implemented safety-first agent design: sensitive actions (email/delete/
  payment) are gated locally before any model call and require explicit
  human approval, with execution simulated in the MVP; API key held in a
  secure vault, never in code. Covered by 15 unit tests.

## Honest limitations (MVP)

- The LLM brain needs the Muse NVIDIA connector helper on this machine;
  a plain clone runs rules-only unless you supply your own
  OpenAI-compatible key. Free-form answers take a few seconds.
- “Uses your computer” = browser actions + local notes/memory. No desktop
  app clicking yet (Playwright/computer-use is the roadmap plug-in point).
- Email/delete/payment are simulated after approval, by design.
- Voice needs Chrome/Edge (Web Speech API); typing works everywhere.
- Single-user, localhost, no auth or multi-device sync. Memory is a local
  JSON file — back it up yourself.

## Roadmap

- Playwright tool for multi-step browser tasks behind the same approval gate
- MCP server wrapper so Claude/other agents can call AgentDesk tools
- Real email sending behind approval, Whisper fallback for Firefox
- Hindi TTS voice selection + wake word
