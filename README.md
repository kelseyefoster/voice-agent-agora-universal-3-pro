# Agora voice agent with AssemblyAI-STT-3.7-Realtime-Agent

Real-time transcription bot that joins an **Agora** channel, captures participant audio as PCM frames, and streams it to **AssemblyAI-STT-3.7-Realtime-Agent** (`assemblyai-stt-3-7-realtime-agent`), AssemblyAI's streaming model for voice agents, with support for 32 languages.

## Architecture

```
Agora channel participant
        │ WebRTC audio
        ▼
  Agora SDK (agora-python-server-sdk)
        │ PcmAudioFrame — 16 kHz mono, 16-bit LE
        ▼
  This bot (per-participant WebSocket)
        │ raw PCM bytes
        ▼
  AssemblyAI-STT-3.7-Realtime-Agent
  (wss://streaming.assemblyai.com/v3/ws)
        │ Turn event (end_of_turn=true)
        ▼
  stdout / your LLM / your database
```

One AssemblyAI WebSocket is opened per participant — each speaker gets an independent, speaker-labeled transcript.

## Prerequisites

- Python 3.9+
- [Agora account](https://console.agora.io) — App ID and App Certificate
- [AssemblyAI API key](https://app.assemblyai.com)

## Quick start

```bash
git clone https://github.com/kelsey-aai/voice-agent-agora-universal-3-pro
cd voice-agent-agora-universal-3-pro

pip install -r requirements.txt
cp .env.example .env
# Fill in AGORA_APP_ID, AGORA_APP_CERT, ASSEMBLYAI_API_KEY

python bot.py --channel my-channel
```

The bot joins the channel, streams audio from every participant to AssemblyAI, and prints completed turn transcripts to stdout. Press **Ctrl+C** to stop.

## Environment variables

| Variable | Required | Description |
|---|---|---|
| `AGORA_APP_ID` | ✅ | Agora project App ID |
| `AGORA_APP_CERT` | ✅ | Agora project App Certificate |
| `ASSEMBLYAI_API_KEY` | ✅ | AssemblyAI API key |
| `AGORA_CHANNEL` | optional | Default channel name (default: `my-channel`) |
| `AGORA_BOT_UID` | optional | UID for the bot (default: `9999`) |

## How it works

### Audio format

Agora delivers audio as `PcmAudioFrame` objects. The bot configures the output to **16 kHz mono** before subscribing — the format the streaming API expects — so no resampling is needed:

```python
agora_channel.set_playback_audio_frame_before_mixing_parameters(
    num_of_channels=1,
    sample_rate=16000,
)
agora_channel.subscribe_all_audio()
```

Each frame contains 160 samples (10ms) of 16-bit little-endian PCM.

### Transcript events

AssemblyAI v3 WebSocket emits three event types:

```json
{ "type": "Begin", "id": "session_abc123" }
{ "type": "Turn", "transcript": "hello there", "end_of_turn": false }
{ "type": "Turn", "transcript": "hello there, how are you?", "end_of_turn": true }
```

The bot acts on `end_of_turn=true` — a complete, formatted utterance ready to send to an LLM or store in a database.

### Per-participant sessions

When a user joins the channel, the bot opens a dedicated AssemblyAI WebSocket for that UID and streams only their audio. When they leave, the session is cancelled:

```python
def on_user_joined(uid: int):
    task = asyncio.create_task(stream_participant(agora_channel, uid, api_key))
    active_streams[uid] = task

def on_user_left(uid: int, reason: int):
    if uid in active_streams:
        active_streams[uid].cancel()
        del active_streams[uid]
```

### Production token generation

For production channels that require authentication:

```python
pip install agora-token-builder
```

```python
from agora_token_builder import RtcTokenBuilder, Role_Subscriber
import time

def generate_bot_token(app_id, app_cert, channel, uid):
    expire = int(time.time()) + 3600
    return RtcTokenBuilder.buildTokenWithUid(
        app_id, app_cert, channel, uid, Role_Subscriber, expire
    )
```

## Why AssemblyAI-STT-3.7-Realtime-Agent?

| Metric | AssemblyAI-STT-3.7-Realtime-Agent | Deepgram Nova-3 |
|---|---|---|
| Word error rate | **4.53%** | 8.64% |
| Entity error rate | **13.2%** | 25.1% |

On AssemblyAI's English voice-agent benchmark (12,460 calls), AssemblyAI-STT-3.7-Realtime-Agent has the lowest word error rate and entity error rate of the 26 streaming models measured. It returns the final transcript 86 ms after the caller stops speaking. Source: the [AssemblyAI-STT-3.7-Realtime-Agent research post](https://www.assemblyai.com/blog/assemblyai-stt-3-7-realtime-agent-research).

## Resources

- [AssemblyAI streaming docs: select the speech model](https://www.assemblyai.com/docs/streaming/select-the-speech-model)
- [Streaming API reference](https://www.assemblyai.com/docs/api-reference/streaming)
- [Agora Python Server SDK](https://docs.agora.io/en/server-gateway/get-started/build-server-python)
- [Tutorial: Agora voice agent with AssemblyAI](https://www.assemblyai.com/blog/agora-voice-agent-with-assemblyai-universal-3-pro-streaming)
