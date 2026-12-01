"""
token_server.py
Browser test server for SLIC FAQ voice agent.
Run: python token_server.py
Then open: http://localhost:3000

Also run in another terminal: python agent.py start
"""

import json
import os
import uuid
from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from livekit import api
from livekit.protocol.agent_dispatch import CreateAgentDispatchRequest

load_dotenv()

app = FastAPI()
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_headers=["*"], allow_methods=["*"])

LIVEKIT_URL = os.getenv("LIVEKIT_URL", "")
API_KEY = os.getenv("LIVEKIT_API_KEY")
API_SECRET = os.getenv("LIVEKIT_API_SECRET")
AGENT_NAME = os.getenv("AGENT_NAME", "slic-faq-agent")


@app.get("/token")
async def get_token():
    room_name = f"slic-test-{uuid.uuid4().hex[:8]}"
    identity = f"user-{uuid.uuid4().hex[:6]}"

    token = (
        api.AccessToken(API_KEY, API_SECRET)
        .with_identity(identity)
        .with_name("Test User")
        .with_grants(api.VideoGrants(
            room_join=True,
            room=room_name,
            can_publish=True,
            can_subscribe=True,
        ))
        .to_jwt()
    )

    # Dispatch agent into the room (needed when running agent.py start)
    try:
        lk_api = api.LiveKitAPI(LIVEKIT_URL, API_KEY, API_SECRET)
        await lk_api.agent_dispatch.create_dispatch(
            CreateAgentDispatchRequest(
                agent_name=AGENT_NAME,
                room=room_name,
                metadata=json.dumps({"direction": "inbound"}),
            )
        )
        await lk_api.aclose()
    except Exception as e:
        return JSONResponse(
            status_code=500,
            content={"error": f"Failed to dispatch agent: {e}"},
        )

    return JSONResponse({
        "token": token,
        "room": room_name,
        "url": LIVEKIT_URL,
        "identity": identity,
    })


@app.get("/", response_class=HTMLResponse)
async def index():
    return """
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>SLIC FAQ — Voice Test</title>
<script src="https://cdn.jsdelivr.net/npm/livekit-client/dist/livekit-client.umd.min.js"></script>
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body {
    font-family: 'Segoe UI', sans-serif;
    background: #0a1628;
    color: #fff;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    min-height: 100vh;
    gap: 24px;
    padding: 20px;
  }
  .card {
    background: #122240;
    border: 1px solid #1e3a5f;
    border-radius: 16px;
    padding: 40px;
    max-width: 520px;
    width: 100%;
    text-align: center;
  }
  h1 { font-size: 22px; margin-bottom: 4px; color: #7dd3fc; }
  .urdu { font-size: 16px; color: #94a3b8; margin-bottom: 8px; direction: rtl; }
  .subtitle { color: #64748b; margin-bottom: 28px; font-size: 13px; }
  .status {
    padding: 12px 20px;
    border-radius: 8px;
    margin-bottom: 24px;
    font-size: 14px;
    background: #1e3a5f;
    color: #94a3b8;
  }
  .status.connected { background: #14532d; color: #4ade80; }
  .status.error { background: #450a0a; color: #f87171; }
  button {
    width: 100%;
    padding: 16px;
    border-radius: 12px;
    border: none;
    font-size: 16px;
    font-weight: 600;
    cursor: pointer;
    transition: all 0.2s;
    margin-bottom: 12px;
  }
  #connectBtn { background: #0369a1; color: #fff; }
  #connectBtn:hover { background: #0284c7; }
  #connectBtn:disabled { background: #334155; cursor: not-allowed; }
  #disconnectBtn { background: #1e3a5f; color: #f87171; display: none; }
  .orb {
    width: 80px; height: 80px;
    border-radius: 50%;
    background: radial-gradient(circle, #0ea5e9, #0369a1);
    margin: 0 auto 24px;
    display: flex; align-items: center; justify-content: center;
    font-size: 32px;
    box-shadow: 0 0 0 0 rgba(14,165,233,0.4);
  }
  .orb.speaking { animation: pulse 1s infinite; }
  @keyframes pulse {
    0% { box-shadow: 0 0 0 0 rgba(14,165,233,0.4); }
    70% { box-shadow: 0 0 0 20px rgba(14,165,233,0); }
    100% { box-shadow: 0 0 0 0 rgba(14,165,233,0); }
  }
  .log {
    background: #0a1628;
    border-radius: 8px;
    padding: 12px;
    text-align: left;
    font-size: 12px;
    color: #64748b;
    max-height: 150px;
    overflow-y: auto;
    margin-top: 16px;
    font-family: monospace;
  }
  .hint {
    font-size: 12px;
    color: #475569;
    margin-top: 12px;
    line-height: 1.5;
  }
</style>
</head>
<body>
<div class="card">
  <div class="orb" id="orb">🏛️</div>
  <h1>State Life Insurance</h1>
  <p class="urdu">اسٹیٹ لائف انشورنس — FAQ وائس اسسٹنٹ</p>
  <p class="subtitle">English + Urdu | 10 FAQs | Agent: Sana</p>

  <div class="status" id="status">Not connected — click Connect to start</div>

  <button id="connectBtn" onclick="connect()">🎙️ Connect & Talk to Sana</button>
  <button id="disconnectBtn" onclick="disconnect()">Disconnect</button>

  <p class="hint">Make sure <code>python agent.py start</code> is running in another terminal first, then click Connect.</p>

  <div class="log" id="log">Ready...</div>
</div>

<script>
let room = null;

function log(msg) {
  const el = document.getElementById('log');
  el.innerHTML += `<div>${new Date().toLocaleTimeString()} — ${msg}</div>`;
  el.scrollTop = el.scrollHeight;
}

function setStatus(msg, cls) {
  const el = document.getElementById('status');
  el.textContent = msg;
  el.className = 'status ' + (cls || '');
}

async function connect() {
  document.getElementById('connectBtn').disabled = true;
  setStatus('Fetching token...');
  log('Requesting token from server...');

  try {
    const res = await fetch('/token');
    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.error || 'Failed to get LiveKit token');
    }
    log(`Room: ${data.room} | Identity: ${data.identity}`);
    setStatus('Connecting to LiveKit...');

    room = new LivekitClient.Room({
      adaptiveStream: true,
      dynacast: true,
    });

    room.on(LivekitClient.RoomEvent.Connected, () => {
      setStatus('Connected! Sana will greet you shortly...', 'connected');
      log('Connected to room!');
      document.getElementById('connectBtn').style.display = 'none';
      document.getElementById('disconnectBtn').style.display = 'block';
    });

    room.on(LivekitClient.RoomEvent.Disconnected, () => {
      setStatus('Disconnected', '');
      log('Disconnected.');
      document.getElementById('connectBtn').style.display = 'block';
      document.getElementById('connectBtn').disabled = false;
      document.getElementById('disconnectBtn').style.display = 'none';
      document.getElementById('orb').className = 'orb';
    });

    room.on(LivekitClient.RoomEvent.ParticipantConnected, (p) => {
      log(`Agent joined: ${p.identity}`);
      setStatus('Sana is here — ask in English or Urdu!', 'connected');
      document.getElementById('orb').className = 'orb speaking';
    });

    room.on(LivekitClient.RoomEvent.TrackSubscribed, (track, pub, participant) => {
      if (track.kind === 'audio') {
        const audioEl = track.attach();
        audioEl.autoplay = true;
        audioEl.volume = 1.0;
        document.body.appendChild(audioEl);
        log(`Audio playing from ${participant.identity}`);
      }
    });

    room.on(LivekitClient.RoomEvent.ActiveSpeakersChanged, (speakers) => {
      const agentSpeaking = speakers.some(s => s.identity !== data.identity);
      document.getElementById('orb').className = agentSpeaking ? 'orb speaking' : 'orb';
    });

    await room.connect(data.url, data.token);
    await room.localParticipant.setMicrophoneEnabled(true);
    log('Microphone enabled');

  } catch (err) {
    setStatus('Error: ' + err.message, 'error');
    log('Error: ' + err.message);
    document.getElementById('connectBtn').disabled = false;
  }
}

async function disconnect() {
  if (room) {
    await room.disconnect();
    room = null;
  }
}
</script>
</body>
</html>
"""


if __name__ == "__main__":
    import uvicorn
    print("=" * 50)
    print("  SLIC FAQ — Browser Test Server")
    print("  Open: http://localhost:3000")
    print("  Also run: python agent.py start")
    print("=" * 50)
    uvicorn.run(app, host="0.0.0.0", port=3000)
