# Inbound-and-outbound-Agent

LiveKit + OpenAI Realtime + Telnyx voice agent with CRM (orders, reservations, transcripts, Hot/Warm/Cold, campaigns, multi-industry KB).

## Quick start

```bash
python -m venv venv
# Windows
.\venv\Scripts\activate
pip install -r requirements.txt

copy .env.example .env
# fill in LiveKit, OpenAI, Telnyx, SMTP values

python api.py
# other terminal
python agent.py start
```

- CRM: http://localhost:8000/
- Ops dial UI: http://localhost:8000/ops
- API docs: http://localhost:8000/docs

## Secrets

- Copy `.env.example` → `.env` (never commit `.env`)
- Copy `*.example.json` trunk/dispatch files → real names and fill IDs/credentials

## Main pieces

| Path | Role |
|------|------|
| `agent.py` | Voice agent (inbound + outbound) |
| `api.py` | FastAPI + CRM + queue + campaign |
| `knowledge_base.py` | Default KFC seed FAQ/menu |
| `services/` | CRM, industries, mail, booking, campaign |
| `frontend/` | CRM + restaurant ops UI |
