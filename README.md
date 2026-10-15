# ERP Hero — AI Passport Demo

A locally-runnable Procure-to-Pay web application with real LangChain AI agents, built to show that
ServiceNow AI Control Tower can govern and revoke an AI agent's authority inside third-party
software. See [spec.md](spec.md) for the full specification and
[demo_narrative.md](demo_narrative.md) for the presenter script.

## Setup

```bash
uv venv --python 3.12
source .venv/bin/activate
uv pip install -r requirements.txt
cp .env.example .env         # then add your OpenRouter API key
python -m erphero.seed --build
python app.py
```

Then open http://localhost:5000.

> Status: project scaffold only. `erphero.seed` and the UI are not built yet.

## TODO (completed in Phase 1, step 8)

- What the demo is for
- P2P concepts and vocabulary
- Agent roster
- Resetting demo data
- Switching models
- Swapping the passport provider
- Seed scenario table
- Troubleshooting
