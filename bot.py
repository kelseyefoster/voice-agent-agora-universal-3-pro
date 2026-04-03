"""
Agora voice agent with AssemblyAI Universal-3 Pro Streaming.

Architecture:
  Agora channel participant ──► Agora SDK ──► This bot
                                                   │ raw PCM frames (16 kHz mono)
                                                   ▼
                                    AssemblyAI U3 Pro Streaming WebSocket
                                    (wss://streaming.assemblyai.com/v3/ws)
                                                   │ transcript + end_of_turn signal
                                                   ▼
                                             stdout / your handler

Run: python bot.py --channel my-channel
"""

import argparse
import asyncio
import json
import os

import websockets
from dotenv import load_dotenv

load_dotenv()

# ── Configuration ─────────────────────────────────────────────────────────────
AGORA_APP_ID = os.environ["AGORA_APP_ID"]
AGORA_APP_CERT = os.environ["AGORA_APP_CERT"]
AGORA_CHANNEL = os.environ.get("AGORA_CHANNEL", "my-channel")
AGORA_BOT_UID = int(os.environ.get("AGORA_BOT_UID", "9999"))
ASSEMBLYAI_API_KEY = os.environ["ASSEMBLYAI_API_KEY"]

SAMPLE_RATE = 16000   # AssemblyAI Universal-3 Pro prefers 16 kHz
CHANNELS = 1          # mono

AAI_WS_URL = (
    "wss://streaming.assemblyai.com/v3/ws"
    f"?sample_rate={SAMPLE_RATE}"
    "&speech_model=u3-rt-pro"
    "&format_turns=true"
)


# ── Per-participant streaming ──────────────────────────────────────────────────

async def stream_participant(agora_channel, uid: int, api_key: str):
    """Open one AssemblyAI WebSocket per participant and forward their audio."""
    headers = {"Authorization": api_key}
    async with websockets.connect(AAI_WS_URL, additional_headers=headers) as ws:
        # Receive Begin session event
        begin = json.loads(await ws.recv())
        print(f"[uid={uid}] AAI session: {begin['id']}")

        async def send_audio():
            async for frame in agora_channel.get_audio_frames(uid):
                await ws.send(frame.data)   # raw PCM bytes

        async def recv_transcripts():
            async for message in ws:
                event = json.loads(message)
                if event["type"] == "Turn" and event.get("end_of_turn"):
                    print(f"[uid={uid}] {event['transcript']}")

        await asyncio.gather(send_audio(), recv_transcripts())


async def close_stream(ws):
    """Terminate an AssemblyAI session and wait for confirmation."""
    await ws.send(json.dumps({"type": "Terminate"}))
    async for message in ws:
        event = json.loads(message)
        if event["type"] == "Termination":
            print(f"Session closed. Audio processed: {event['audio_duration_seconds']}s")
            break


# ── Token generation (production) ─────────────────────────────────────────────

def generate_bot_token(app_id: str, app_cert: str, channel: str, uid: int) -> str:
    """Generate an Agora RTC token server-side for production use."""
    try:
        from agora_token_builder import RtcTokenBuilder, Role_Subscriber
        import time
        expire = int(time.time()) + 3600
        return RtcTokenBuilder.buildTokenWithUid(
            app_id, app_cert, channel, uid, Role_Subscriber, expire
        )
    except ImportError:
        # Fall back to empty token for testing (works with no-certificate Agora apps)
        return ""


# ── Main ──────────────────────────────────────────────────────────────────────

async def main(channel: str):
    from agora.rtc.agora_service import AgoraService, AgoraServiceConfig
    from agora.rtc.rtc_connection import RTCConnConfig
    from agora.rtc.agora_base import (
        ClientRoleType,
        ChannelProfileType,
        AudioScenarioType,
    )

    cfg = AgoraServiceConfig()
    cfg.appid = AGORA_APP_ID
    cfg.enable_audio_processor = True
    cfg.audio_scenario = AudioScenarioType.AUDIO_SCENARIO_CHORUS

    service = AgoraService()
    service.initialize(cfg)

    conn_cfg = RTCConnConfig(
        client_role_type=ClientRoleType.CLIENT_ROLE_AUDIENCE,
        channel_profile=ChannelProfileType.CHANNEL_PROFILE_LIVE_BROADCASTING,
    )
    connection = service.create_rtc_connection(conn_cfg)

    # Use a generated token in production; empty string works for testing
    token = generate_bot_token(AGORA_APP_ID, AGORA_APP_CERT, channel, AGORA_BOT_UID)
    connection.connect(token, channel, str(AGORA_BOT_UID))

    agora_channel = connection.get_local_user()

    # Set output format BEFORE subscribing — 16 kHz mono, no resampling needed
    agora_channel.set_playback_audio_frame_before_mixing_parameters(CHANNELS, SAMPLE_RATE)
    agora_channel.subscribe_all_audio()

    print(f"Bot joined channel '{channel}' as uid {AGORA_BOT_UID}. Waiting for speakers...")

    active_streams: dict[int, asyncio.Task] = {}

    def on_user_joined(uid: int):
        task = asyncio.create_task(
            stream_participant(agora_channel, uid, ASSEMBLYAI_API_KEY)
        )
        active_streams[uid] = task

    def on_user_left(uid: int, reason: int):
        if uid in active_streams:
            active_streams[uid].cancel()
            del active_streams[uid]

    connection.register_observer_callback("on_user_joined", on_user_joined)
    connection.register_observer_callback("on_user_offline", on_user_left)

    try:
        await asyncio.Event().wait()   # run until Ctrl+C
    finally:
        for task in active_streams.values():
            task.cancel()
        connection.disconnect()
        service.release()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Agora transcription bot using AssemblyAI Universal-3 Pro"
    )
    parser.add_argument(
        "--channel",
        default=AGORA_CHANNEL,
        help="Agora channel name to join (default: from .env)",
    )
    args = parser.parse_args()
    asyncio.run(main(args.channel))
