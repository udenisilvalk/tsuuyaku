from __future__ import annotations

import base64
import html
import json
import logging
import math
import os
import struct
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

load_dotenv()

logging.basicConfig(
    level=getattr(logging, os.getenv("LOG_LEVEL", "INFO").upper(), logging.INFO),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("kasei-factory-relay")

SUPPORTED_ROLES = {"supervisor": "Supervisor", "worker": "Worker"}

SUPPORTED_LANGUAGES: Dict[str, Dict[str, str]] = {
    "ja-JP": {
        "name": "Japanese",
        "translator_code": "ja",
        "tts_voice": "ja-JP-NanamiNeural",
        "ssml_lang": "ja-JP",
        "mock_stt": "鉄板の隙間を15ミリ確認してください。",
        "mock_prefix": "[JA]",
    },
    "zh-CN": {
        "name": "Chinese (Simplified)",
        "translator_code": "zh-Hans",
        "tts_voice": "zh-CN-XiaoxiaoNeural",
        "ssml_lang": "zh-CN",
        "mock_stt": "请确认钢板间隙是否为15毫米。",
        "mock_prefix": "[ZH]",
    },
    "id-ID": {
        "name": "Indonesian",
        "translator_code": "id",
        "tts_voice": "id-ID-GadisNeural",
        "ssml_lang": "id-ID",
        "mock_stt": "Tolong periksa celah pelat baja 15 milimeter.",
        "mock_prefix": "[ID]",
    },
    "vi-VN": {
        "name": "Vietnamese",
        "translator_code": "vi",
        "tts_voice": "vi-VN-HoaiMyNeural",
        "ssml_lang": "vi-VN",
        "mock_stt": "Hãy kiểm tra khe hở tấm thép 15 milimét.",
        "mock_prefix": "[VI]",
    },
    "tl-PH": {
        "name": "Tagalog",
        "translator_code": "fil",
        "tts_voice": "fil-PH-BlessicaNeural",
        "ssml_lang": "fil-PH",
        "mock_stt": "Pakisuri ang puwang ng bakal na 15 milimetro.",
        "mock_prefix": "[TL]",
    },
    "si-LK": {
        "name": "Sinhala",
        "translator_code": "si",
        "tts_voice": "si-LK-ThiliniNeural",
        "ssml_lang": "si-LK",
        "mock_stt": "කරුණාකර මිලිමීටර 15 වානේ පරතරය පරීක්ෂා කරන්න.",
        "mock_prefix": "[SI]",
    },
    "bn-BD": {
        "name": "Bengali",
        "translator_code": "bn",
        "tts_voice": "bn-BD-NabanitaNeural",
        "ssml_lang": "bn-BD",
        "mock_stt": "অনুগ্রহ করে ১৫ মিলিমিটার স্টিল প্লেটের ফাঁক পরীক্ষা করুন।",
        "mock_prefix": "[BN]",
    },
}

# 25-word Japanese/English shipbuilding glossary phrase list for Azure STT boosting
SHIPBUILDING_PHRASE_LIST: List[str] = [
    "溶接",
    "仮付け",
    "船殻",
    "ブロック",
    "隔壁",
    "肋骨",
    "龍骨",
    "亀裂",
    "グラインダー",
    "クレーン",
    "玉掛け",
    "鉄板",
    "開先",
    "ボルト",
    "トルクレンチ",
    "足場",
    "ハッチ",
    "バラストタンク",
    "15ミリ",
    "50ミリ",
    "緊急停止",
    "吊り荷",
    "bulkhead",
    "tack weld",
    "torque wrench",
]

MOCK_TRANSLATIONS: Dict[str, str] = {
    "ja-JP": "鉄板の隙間を15ミリ確認してください。",
    "zh-CN": "请确认钢板间隙是否为15毫米。",
    "id-ID": "Tolong periksa celah pelat baja 15 milimeter.",
    "vi-VN": "Hãy kiểm tra khe hở tấm thép 15 milimét.",
    "tl-PH": "Pakisuri ang puwang ng bakal na 15 milimetro.",
    "si-LK": "කරුණාකර මිලිමීටර 15 වානේ පරතරය පරීක්ෂා කරන්න.",
    "bn-BD": "অনুগ্রহ করে ১৫ মিলিমিটার স্টিল প্লেটের ফাঁক পরীক্ষা করুন।",
}


def wrap_pcm_to_wav(
    pcm_bytes: bytes,
    sample_rate: int = 16000,
    channels: int = 1,
    bits_per_sample: int = 16,
) -> bytes:
    """Wrap raw 16 kHz, 16-bit mono PCM audio with a standard 44-byte RIFF/WAV header."""
    if len(pcm_bytes) >= 12 and pcm_bytes[:4] == b"RIFF" and pcm_bytes[8:12] == b"WAVE":
        return pcm_bytes

    data_size = len(pcm_bytes)
    byte_rate = sample_rate * channels * (bits_per_sample // 8)
    block_align = channels * (bits_per_sample // 8)
    chunk_size = 36 + data_size

    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        chunk_size,
        b"WAVE",
        b"fmt ",
        16,  # Subchunk1Size for PCM
        1,  # AudioFormat = PCM
        channels,
        sample_rate,
        byte_rate,
        block_align,
        bits_per_sample,
        b"data",
        data_size,
    )
    return header + pcm_bytes


def generate_mock_tone_wav(
    frequency_hz: float = 660.0,
    duration_sec: float = 0.35,
    sample_rate: int = 16000,
) -> bytes:
    """Generate a valid 16 kHz 16-bit mono WAV tone for mock/offline testing."""
    num_samples = int(sample_rate * duration_sec)
    samples = bytearray()
    for i in range(num_samples):
        t = i / sample_rate
        envelope = 1.0
        fade_samples = min(400, num_samples // 4)
        if i < fade_samples:
            envelope = i / fade_samples
        elif i > num_samples - fade_samples:
            envelope = (num_samples - i) / fade_samples
        val = int(12000 * envelope * math.sin(2.0 * math.pi * frequency_hz * t))
        samples.extend(struct.pack("<h", max(-32768, min(32767, val))))
    return wrap_pcm_to_wav(bytes(samples), sample_rate=sample_rate, channels=1, bits_per_sample=16)


class AzureAIService:
    """Azure AI Speech (STT + Neural TTS) and Azure AI Translator REST client with mock fallback."""

    def __init__(self) -> None:
        self.speech_key = os.getenv("AZURE_SPEECH_KEY", "").strip()
        self.speech_region = os.getenv("AZURE_SPEECH_REGION", "japaneast").strip() or "japaneast"
        self.translator_key = os.getenv("AZURE_TRANSLATOR_KEY", "").strip()
        self.translator_region = os.getenv("AZURE_TRANSLATOR_REGION", self.speech_region).strip() or self.speech_region
        self.translator_endpoint = (
            os.getenv("AZURE_TRANSLATOR_ENDPOINT", "https://api.cognitive.microsofttranslator.com").strip().rstrip("/")
        )

    @property
    def is_mock_mode(self) -> bool:
        return not bool(self.speech_key)

    async def speech_to_text(self, pcm_bytes: bytes, locale: str) -> str:
        wav_bytes = wrap_pcm_to_wav(pcm_bytes)

        if not self.speech_key:
            logger.info("AZURE_SPEECH_KEY empty — returning mock STT transcript for %s", locale)
            lang_info = SUPPORTED_LANGUAGES.get(locale, SUPPORTED_LANGUAGES["ja-JP"])
            return lang_info["mock_stt"]

        async with httpx.AsyncClient(timeout=20.0) as client:
            # 1) Try Azure Fast Transcription API with 25-word shipbuilding phraseList
            fast_url = (
                f"https://{self.speech_region}.api.cognitive.microsoft.com/"
                "speechtotext/transcriptions:transcribe?api-version=2024-11-15"
            )
            definition = {
                "locales": [locale],
                "phraseList": {
                    "phrases": SHIPBUILDING_PHRASE_LIST,
                },
            }
            try:
                fast_resp = await client.post(
                    fast_url,
                    headers={"Ocp-Apim-Subscription-Key": self.speech_key},
                    files={
                        "audio": ("audio.wav", wav_bytes, "audio/wav"),
                        "definition": (None, json.dumps(definition), "application/json"),
                    },
                )
                if fast_resp.status_code == 200:
                    payload = fast_resp.json()
                    combined = payload.get("combinedPhrases") or []
                    if combined and combined[0].get("text"):
                        return str(combined[0]["text"]).strip()
            except Exception as exc:
                logger.warning("Fast transcription with phraseList failed, falling back to v1 REST STT: %s", exc)

            # 2) Fallback to Azure Speech-to-Text REST API v1 (universally supported on F0)
            v1_url = (
                f"https://{self.speech_region}.stt.speech.microsoft.com/"
                f"speech/recognition/conversation/cognitiveservices/v1"
                f"?language={locale}&format=detailed"
            )
            resp = await client.post(
                v1_url,
                headers={
                    "Ocp-Apim-Subscription-Key": self.speech_key,
                    "Content-Type": "audio/wav; codecs=audio/pcm; samplerate=16000",
                    "Accept": "application/json",
                },
                content=wav_bytes,
            )
            resp.raise_for_status()
            data = resp.json()
            text = (
                data.get("DisplayText")
                or (data.get("NBest", [{}])[0].get("Display") if data.get("NBest") else "")
                or ""
            ).strip()
            return text

    async def translate_text(self, text: str, source_locale: str, target_locale: str) -> str:
        if not text.strip():
            return ""
        if source_locale == target_locale:
            return text

        if not self.translator_key or not self.speech_key:
            logger.info("Azure key empty — returning mock translation %s -> %s", source_locale, target_locale)
            lang_info = SUPPORTED_LANGUAGES.get(target_locale, SUPPORTED_LANGUAGES["ja-JP"])
            if text == SUPPORTED_LANGUAGES.get(source_locale, {}).get("mock_stt"):
                return MOCK_TRANSLATIONS.get(target_locale, text)
            return f"{lang_info['mock_prefix']} {text}"

        src_code = SUPPORTED_LANGUAGES[source_locale]["translator_code"]
        tgt_code = SUPPORTED_LANGUAGES[target_locale]["translator_code"]

        url = f"{self.translator_endpoint}/translate?api-version=3.0&from={src_code}&to={tgt_code}"
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                url,
                headers={
                    "Ocp-Apim-Subscription-Key": self.translator_key,
                    "Ocp-Apim-Subscription-Region": self.translator_region,
                    "Content-Type": "application/json",
                },
                json=[{"text": text}],
            )
            resp.raise_for_status()
            body = resp.json()
            return body[0]["translations"][0]["text"].strip()

    async def text_to_speech(self, text: str, target_locale: str) -> bytes:
        if not self.speech_key:
            logger.info("AZURE_SPEECH_KEY empty — returning mock WAV TTS audio for %s", target_locale)
            freq_map = {
                "ja-JP": 523.25,
                "zh-CN": 587.33,
                "id-ID": 659.25,
                "vi-VN": 698.46,
                "tl-PH": 783.99,
                "si-LK": 880.00,
                "bn-BD": 987.77,
            }
            return generate_mock_tone_wav(frequency_hz=freq_map.get(target_locale, 660.0))

        lang_info = SUPPORTED_LANGUAGES[target_locale]
        voice_name = lang_info["tts_voice"]
        ssml_lang = lang_info["ssml_lang"]
        escaped_text = html.escape(text)

        ssml = (
            f"<speak version='1.0' xml:lang='{ssml_lang}'>"
            f"<voice name='{voice_name}'>{escaped_text}</voice>"
            f"</speak>"
        )

        tts_url = f"https://{self.speech_region}.tts.speech.microsoft.com/cognitiveservices/v1"
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(
                tts_url,
                headers={
                    "Ocp-Apim-Subscription-Key": self.speech_key,
                    "Content-Type": "application/ssml+xml",
                    "X-Microsoft-OutputFormat": "riff-16khz-16bit-mono-pcm",
                    "User-Agent": "kasei-factory-poc-relay",
                },
                content=ssml.encode("utf-8"),
            )
            resp.raise_for_status()
            return resp.content


@dataclass
class PeerConnection:
    role: str
    lang: str
    websocket: WebSocket
    pending_text: Optional[str] = None


@dataclass
class RoomState:
    room_code: str
    peers: Dict[str, PeerConnection] = field(default_factory=dict)
    floor_holder: Optional[str] = None

    def get_partner(self, role: str) -> Optional[PeerConnection]:
        for peer_role, peer in self.peers.items():
            if peer_role != role:
                return peer
        return None


class RoomManager:
    """Stateless in-memory 1-on-1 room coordinator with half-duplex PTT floor lock."""

    def __init__(self) -> None:
        self.rooms: Dict[str, RoomState] = {}

    def get_or_create_room(self, room_code: str) -> RoomState:
        if room_code not in self.rooms:
            self.rooms[room_code] = RoomState(room_code=room_code)
        return self.rooms[room_code]

    async def connect(self, room_code: str, role: str, lang: str, websocket: WebSocket) -> PeerConnection:
        await websocket.accept()
        room = self.get_or_create_room(room_code)

        # Replace existing connection for same role if reconnecting
        existing = room.peers.get(role)
        if existing is not None:
            try:
                await existing.websocket.close(code=1000, reason="Replaced by reconnect")
            except Exception:
                pass

        peer = PeerConnection(role=role, lang=lang, websocket=websocket)
        room.peers[role] = peer

        await self.broadcast(
            room,
            {
                "event": "room_state",
                "room_code": room_code,
                "peers": {r: p.lang for r, p in room.peers.items()},
                "floor_holder": room.floor_holder,
            },
        )
        return peer

    async def disconnect(self, room_code: str, role: str, websocket: WebSocket) -> None:
        room = self.rooms.get(room_code)
        if room is None:
            return

        current = room.peers.get(role)
        if current is not None and current.websocket is websocket:
            del room.peers[role]

        if room.floor_holder == role:
            room.floor_holder = None
            await self.broadcast(room, {"event": "floor_released", "speaker": role})

        if not room.peers:
            del self.rooms[room_code]
        else:
            await self.broadcast(
                room,
                {
                    "event": "room_state",
                    "room_code": room_code,
                    "peers": {r: p.lang for r, p in room.peers.items()},
                    "floor_holder": room.floor_holder,
                },
            )

    async def broadcast(self, room: RoomState, payload: Dict[str, Any]) -> None:
        stale_roles: List[str] = []
        for role, peer in list(room.peers.items()):
            try:
                await peer.websocket.send_json(payload)
            except Exception:
                stale_roles.append(role)
        for role in stale_roles:
            room.peers.pop(role, None)


def create_app(ai_service: Optional[AzureAIService] = None) -> FastAPI:
    application = FastAPI(
        title="Kasei Bussan Factory Translation Relay",
        version="1.0.0",
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    service = ai_service or AzureAIService()
    manager = RoomManager()
    application.state.ai_service = service
    application.state.room_manager = manager

    @application.get("/health")
    async def health() -> Dict[str, Any]:
        return {
            "status": "ok",
            "mock_mode": service.is_mock_mode,
            "active_rooms": len(manager.rooms),
            "supported_languages": list(SUPPORTED_LANGUAGES.keys()),
            "shipbuilding_glossary_terms": len(SHIPBUILDING_PHRASE_LIST),
        }

    async def deliver_translation(room: RoomState, sender: PeerConnection, text: str) -> None:
        cleaned = text.strip()
        if not cleaned:
            await sender.websocket.send_json(
                {"event": "error", "message": "No speech recognized. Please try again."}
            )
            return

        partner = room.get_partner(sender.role)
        if partner is None:
            await sender.websocket.send_json(
                {
                    "event": "partner_offline",
                    "original": cleaned,
                    "message": "Partner is not connected to this room yet.",
                }
            )
            return

        translated = await service.translate_text(cleaned, sender.lang, partner.lang)
        tts_wav = await service.text_to_speech(translated, partner.lang)
        tts_b64 = base64.b64encode(tts_wav).decode("ascii")

        await partner.websocket.send_json(
            {
                "event": "incoming_translation",
                "from": sender.role,
                "original": cleaned,
                "translated": translated,
                "audio_b64": tts_b64,
            }
        )
        await sender.websocket.send_json(
            {
                "event": "translation_sent",
                "to": partner.role,
                "original": cleaned,
                "translated": translated,
            }
        )

    @application.websocket("/ws/{room_code}/{role}/{lang}")
    async def websocket_endpoint(websocket: WebSocket, room_code: str, role: str, lang: str) -> None:
        canonical_role = SUPPORTED_ROLES.get(role.strip().lower())
        if canonical_role is None:
            await websocket.close(code=1008, reason=f"Unsupported role: {role}")
            return

        if lang not in SUPPORTED_LANGUAGES:
            await websocket.close(code=1008, reason=f"Unsupported language: {lang}")
            return

        normalized_room = room_code.strip()
        peer = await manager.connect(normalized_room, canonical_role, lang, websocket)
        room = manager.rooms[normalized_room]

        try:
            while True:
                msg = await websocket.receive_json()
                action = msg.get("action") or msg.get("event")

                if action == "ping":
                    await websocket.send_json({"event": "pong"})

                elif action == "ptt_start":
                    if room.floor_holder is not None and room.floor_holder != canonical_role:
                        await websocket.send_json(
                            {
                                "event": "floor_busy",
                                "speaker": room.floor_holder,
                                "message": f"{room.floor_holder} is speaking...",
                            }
                        )
                    else:
                        room.floor_holder = canonical_role
                        await manager.broadcast(
                            room,
                            {
                                "event": "floor_locked",
                                "speaker": canonical_role,
                                "role": canonical_role,
                                "message": f"{canonical_role} is speaking...",
                            },
                        )

                elif action == "ptt_cancel":
                    if room.floor_holder == canonical_role:
                        room.floor_holder = None
                        await manager.broadcast(
                            room,
                            {"event": "floor_released", "speaker": canonical_role},
                        )

                elif action == "ptt_audio":
                    audio_b64 = msg.get("audio_b64", "")
                    safety_check = bool(msg.get("safety_check", False))

                    try:
                        pcm_bytes = base64.b64decode(audio_b64) if audio_b64 else b""
                        recognized = await service.speech_to_text(pcm_bytes, peer.lang)
                    except Exception as exc:
                        logger.exception("STT failed in room %s", normalized_room)
                        if room.floor_holder == canonical_role:
                            room.floor_holder = None
                            await manager.broadcast(
                                room, {"event": "floor_released", "speaker": canonical_role}
                            )
                        await websocket.send_json(
                            {"event": "error", "message": f"Speech recognition failed: {exc}"}
                        )
                        continue

                    if room.floor_holder == canonical_role:
                        room.floor_holder = None
                        await manager.broadcast(
                            room, {"event": "floor_released", "speaker": canonical_role}
                        )

                    if safety_check:
                        peer.pending_text = recognized
                        await websocket.send_json(
                            {
                                "event": "confirm_text",
                                "text": recognized,
                            }
                        )
                    else:
                        await deliver_translation(room, peer, recognized)

                elif action == "confirm_send":
                    verified_text = (
                        msg.get("verified_text")
                        if msg.get("verified_text") is not None
                        else (msg.get("text") or peer.pending_text or "")
                    )
                    peer.pending_text = None
                    await deliver_translation(room, peer, str(verified_text))

                elif action == "cancel_send":
                    peer.pending_text = None
                    await websocket.send_json({"event": "send_cancelled"})

                else:
                    await websocket.send_json(
                        {"event": "error", "message": f"Unknown action: {action}"}
                    )

        except WebSocketDisconnect:
            await manager.disconnect(normalized_room, canonical_role, websocket)
        except Exception:
            logger.exception("Unexpected error in room %s for %s", normalized_room, canonical_role)
            await manager.disconnect(normalized_room, canonical_role, websocket)

    return application


app = create_app()

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "server:app",
        host=os.getenv("HOST", "0.0.0.0"),
        port=int(os.getenv("PORT", "8000")),
        reload=False,
    )
