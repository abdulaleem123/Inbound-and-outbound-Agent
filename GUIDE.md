# 🏗️ BuildRight Construction — Voice AI Agent
## Complete Setup Guide

---

## 📌 What This System Does

This is a **production-ready Voice AI agent** built on:
- **LiveKit** — Real-time audio/video infrastructure
- **OpenAI GPT-4o Realtime** — Voice AI (speech-in → speech-out, ultra-low latency)
- **Telnyx SIP** — Phone network connectivity
- **FastAPI** — Outbound call dispatch API

It handles **both** inbound and outbound calls for a construction company:

| Mode | What Happens |
|------|-------------|
| **Inbound** | Customer calls your Telnyx number → routed to LiveKit → AI agent picks up as "Alex the receptionist" |
| **Outbound** | You trigger a call via API → LiveKit dispatches the agent → agent calls a prospect's phone |

---

## 🗂️ Project Structure

```
BuildRight-AI/
├── agent.py            ← Main AI agent (run this always)
├── api.py              ← FastAPI outbound dispatch server
├── knowledge_base.py   ← Construction company info & scripts
├── requirements.txt    ← Python dependencies
├── .env                ← API keys (keep private!)
├── sample_leads.csv    ← Example CSV for batch calling
└── sip_config/
    ├── outbound-trunk.json   ← Telnyx outbound SIP trunk config
    ├── inbound-trunk.json    ← Telnyx inbound SIP trunk config
    └── dispatch-rule.json    ← LiveKit dispatch rule for inbound
```

---

## ⚙️ Step 1: Install Prerequisites

### 1A — Python & Virtual Environment
```bash
# Requires Python 3.11+
python --version

# Create and activate virtual environment
python -m venv venv

# Windows
venv\Scripts\activate

# Mac/Linux
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt
```

### 1B — Install LiveKit CLI (`lk`)

The `lk` CLI is required to create SIP trunks and dispatch calls.

**Windows:**
```powershell
winget install LiveKit.LiveKitCLI
# or download from: https://github.com/livekit/livekit-cli/releases
```

**Mac:**
```bash
brew install livekit-cli
```

**Linux:**
```bash
curl -sSL https://get.livekit.io/cli | bash
```

**Verify installation:**
```bash
lk --version
# Should output: lk version 2.x.x
```

### 1C — Authenticate LiveKit CLI

```bash
lk cloud auth
```
This opens your browser. Log in with your LiveKit Cloud account.
Select your project: `ai-3ocqyikb`

**Or set credentials manually (for CI/scripts):**
```bash
export LIVEKIT_URL=wss://ai-3ocqyikb.livekit.cloud
export LIVEKIT_API_KEY=APInhnyKThUP8Kd
export LIVEKIT_API_SECRET=E1zlDJRdWEtqtX9D4FYGYvV1jqeduvSQ1DYtFEuOb9R
```

---

## 📡 Step 2: Configure Telnyx SIP Trunk

### In Telnyx Portal (https://portal.telnyx.com):

1. Go to **Real-Time Communications → Voice → SIP Trunking**
2. Create a new SIP Trunk
3. Under **Inbound Settings**, set the FQDN/endpoint to:
   ```
   sip.livekit.cloud
   ```
   (This is LiveKit's global SIP ingress endpoint)
4. Set **Destination Number Format** to `+E.164`
5. Under **Authentication**, set:
   - Username: `livekituser123`
   - Password: `secret123!`
6. Assign your Telnyx phone number `+15153495568` to this trunk

---

## 🔧 Step 3: Create LiveKit SIP Trunks

### 3A — Create OUTBOUND Trunk

The outbound trunk lets LiveKit make calls through Telnyx:

```bash
lk sip outbound create sip_config/outbound-trunk.json
```

**Expected output:**
```
SIPTrunkID: ST_xxxxxxxxxxxx
```

✅ **Copy this ID and update your `.env` file:**
```env
OUTBOUND_TRUNK_ID=ST_xxxxxxxxxxxx
```

**Verify it was created:**
```bash
lk sip outbound list
```

---

### 3B — Create INBOUND Trunk

The inbound trunk accepts calls from Telnyx:

```bash
lk sip inbound create sip_config/inbound-trunk.json
```

**Expected output:**
```
SIPTrunkID: ST_yyyyyyyyyyyy
```

✅ **Copy this ID and update `.env`:**
```env
INBOUND_TRUNK_ID=ST_yyyyyyyyyyyy
```

Also update `sip_config/dispatch-rule.json` — replace `YOUR_INBOUND_TRUNK_ID_HERE` with the actual ID.

---

### 3C — Create Dispatch Rule (for Inbound)

This tells LiveKit which agent to use when someone calls your number:

```bash
lk sip dispatch create sip_config/dispatch-rule.json
```

**Verify:**
```bash
lk sip dispatch list
```

---

## 🚀 Step 4: Run the Agent

Open **two separate terminal windows**:

### Terminal 1 — Start the AI Agent Worker
```bash
# Activate venv if not already
source venv/bin/activate   # Mac/Linux
# or: venv\Scripts\activate   # Windows

python agent.py start
```

You should see:
```
============================================================
  🏗️  BuildRight Construction — Voice AI Agent
  Building Tomorrow, Today.
============================================================
  Agent Name : buildright-voice-agent
  LiveKit URL: wss://ai-3ocqyikb.livekit.cloud
============================================================
INFO  Starting worker...
INFO  Connected to LiveKit Cloud
INFO  Waiting for jobs...
```

### Terminal 2 — Start the Dispatch API (for outbound calls)
```bash
python api.py
# or: uvicorn api:app --host 0.0.0.0 --port 8000 --reload
```

API will be available at: `http://localhost:8000`
API docs: `http://localhost:8000/docs`

---

## 📞 Step 5: Test Your Agent

### Test Inbound Call
Simply call your Telnyx number: **+1 (515) 349-5568**
The AI agent should answer as "Alex from BuildRight Construction."

### Test Outbound Call (API)
```bash
curl -X POST http://localhost:8000/call/outbound \
  -H "Content-Type: application/json" \
  -d '{
    "lead": {
      "phone_number": "+19725550101",
      "contact_name": "John Smith",
      "company_name": "Smith Properties",
      "call_type": "commercial"
    }
  }'
```

### Test Batch CSV Upload
```bash
curl -X POST http://localhost:8000/call/batch \
  -F "file=@sample_leads.csv" \
  -F "delay_seconds=60" \
  -F "auto_call=true"
```

### Health Check
```bash
curl http://localhost:8000/health
```

---

## 🗣️ Testing Without a Phone (Browser)

You can test the agent in the browser using LiveKit's Agents Playground:

1. Go to: https://agents-playground.livekit.io
2. Set server URL: `wss://ai-3ocqyikb.livekit.cloud`
3. Set API key & secret
4. Connect — the agent will join and greet you

---

## 🔁 Inbound vs Outbound — How It Works

```
INBOUND FLOW:
Customer calls +15153495568
      ↓
Telnyx receives call
      ↓
Telnyx SIP → LiveKit SIP endpoint (sip.livekit.cloud)
      ↓
LiveKit matches to inbound trunk → applies dispatch rule
      ↓
Dispatch rule routes to agent "buildright-voice-agent"
      ↓
Agent joins room → greets caller as Alex (receptionist)

OUTBOUND FLOW:
POST /call/outbound { phone, name, company }
      ↓
API dispatches: lk dispatch create --agent-name buildright-voice-agent
      ↓
Agent worker picks up job
      ↓
Agent dials phone via LiveKit SIP → Telnyx → PSTN
      ↓
Prospect's phone rings → Agent introduces as Alex (sales)
```

---

## 🤝 Should Inbound & Outbound Be Separate?

**Decision: SAME agent, different behavior via metadata** (what we built).

| Approach | Pros | Cons |
|---------|------|------|
| **Combined (our approach)** | One codebase, one worker, metadata decides behavior | Slightly more complex logic |
| **Separate agents** | Cleaner separation, easier to debug | Two workers to manage, two agent names |

For a business demo, combined is cleaner and scales better. If you want to split later, just change `agent_name` in the dispatch configs.

---

## 📋 API Reference

| Method | Endpoint | Description |
|--------|---------|-------------|
| GET | `/health` | Status check |
| POST | `/call/outbound` | Make a single outbound call |
| POST | `/call/batch` | Upload CSV and call all leads |
| POST | `/call/lead/{index}` | Call a specific lead by index |
| GET | `/leads` | List all loaded leads |
| GET | `/leads/{index}` | Get a specific lead |

Full interactive docs: `http://localhost:8000/docs`

---

## 🌐 Domain Name Ideas

### For Your Voice AI Agency Brand:

**Primary (Voice AI Agency):**
- `voxbuilder.ai` — clean, memorable
- `callcraft.ai` — crafted calls
- `voicelab.io` — lab = innovation
- `helio.ai` — helios (Greek: sun / clarity)
- `speakly.ai` — speaks, clearly
- `agentvoice.io` — direct, descriptive
- `pulsecall.ai` — dynamic, modern

**For Your "Data/ML Use Cases" Brand:**
- `propensiq.ai` — propensity + IQ
- `churnsight.io` — churn detection focus
- `signaliq.ai` — signals intelligence
- `casewise.ai` — case-level insights
- `prediqt.io` — predict + IQ

---

## 💡 Business Strategy Advice

You're asking the right question. Here's my honest take:

**Voice AI agents is the right niche.** Here's why:
1. **High demand** — Every business with a phone needs this (clinics, real estate, construction, law firms, restaurants).
2. **Low technical competition** — Most agencies sell Vapi/Synthflow white-labels. Custom LiveKit agents = genuine edge.
3. **Recurring revenue** — Monthly retainers per client ($300–$3,000/month).
4. **Clear ROI** — Clients see immediate value (24/7 coverage, no missed calls).

**Go-to-Market:**
- Start with **one industry** (construction is great — high ticket, relationship-driven).
- Build 2–3 polished demos (inbound receptionist, outbound follow-up, appointment setter).
- Target **local SMBs** first — easier to close, faster trust.
- Use LinkedIn + cold email showing a demo video of the agent.

**Expansion playbook:**
1. Nail one vertical → collect testimonials → case studies
2. Clone the agent for a second vertical (healthcare, legal, etc.)
3. Launch second brand for "data/AI analytics" use cases later

---

## 🛑 Common Issues & Fixes

**Agent not connecting:**
→ Check `LIVEKIT_URL` starts with `wss://` not `https://`
→ Run `lk cloud auth` to re-authenticate

**SIP calls not routing:**
→ Verify Telnyx trunk FQDN is `sip.livekit.cloud`
→ Check inbound trunk ID in dispatch rule matches

**No audio / one-way audio:**
→ Ensure noise cancellation plugin is installed: `pip install livekit-plugins-noise-cancellation`
→ Telnyx: make sure SRTP/encryption settings match LiveKit

**Dispatch command fails:**
→ Make sure `lk` CLI is authenticated: `lk cloud auth`
→ Verify agent name matches exactly: `buildright-voice-agent`

**OpenAI realtime errors:**
→ Ensure your OpenAI account has access to `gpt-4o-realtime-preview`
→ Check API key in `.env`

---

## 📦 Version Reference

| Tool | Version |
|------|---------|
| Python | 3.11+ |
| livekit-agents | ~1.4 |
| fastapi | >=0.111.0 |
| uvicorn | >=0.29.0 |
| LiveKit CLI (`lk`) | 2.15.0+ |
| OpenAI model | gpt-4o-realtime-preview-2024-12-17 |

---

*Built for BuildRight Construction — Voice AI Demo*
*Framework: LiveKit Agents 1.4 + OpenAI Realtime + Telnyx SIP*
