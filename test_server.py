from __future__ import annotations

import base64
import struct
from fastapi.testclient import TestClient

from server import (
    SHIPBUILDING_PHRASE_LIST,
    SUPPORTED_LANGUAGES,
    AzureAIService,
    create_app,
    wrap_pcm_to_wav,
)


def make_test_client() -> TestClient:
    service = AzureAIService()
    service.speech_key = ""
    service.translator_key = ""
    return TestClient(create_app(ai_service=service))


def test_health_endpoint() -> None:
    client = make_test_client()
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["mock_mode"] is True
    assert len(body["supported_languages"]) == 7
    assert body["shipbuilding_glossary_terms"] == 25
    assert len(SHIPBUILDING_PHRASE_LIST) == 25
    assert set(SUPPORTED_LANGUAGES.keys()) == {
        "ja-JP",
        "zh-CN",
        "id-ID",
        "vi-VN",
        "tl-PH",
        "si-LK",
        "bn-BD",
    }


def test_wrap_pcm_to_wav_produces_valid_44_byte_header() -> None:
    raw_pcm = b"\x00\x01" * 1600  # 0.1s of 16 kHz 16-bit mono PCM
    wav = wrap_pcm_to_wav(raw_pcm)
    assert len(wav) == 44 + len(raw_pcm)
    assert wav[:4] == b"RIFF"
    assert wav[8:12] == b"WAVE"
    assert wav[12:16] == b"fmt "
    assert wav[36:40] == b"data"

    chunk_size = struct.unpack("<I", wav[4:8])[0]
    audio_fmt, channels, sample_rate, byte_rate, block_align, bits = struct.unpack(
        "<HHIIHH", wav[20:36]
    )
    data_size = struct.unpack("<I", wav[40:44])[0]

    assert chunk_size == 36 + len(raw_pcm)
    assert audio_fmt == 1
    assert channels == 1
    assert sample_rate == 16000
    assert byte_rate == 32000
    assert block_align == 2
    assert bits == 16
    assert data_size == len(raw_pcm)


def test_two_peer_ptt_floor_lock_and_translation_flow() -> None:
    client = make_test_client()
    pcm_b64 = base64.b64encode(b"\x00\x00" * 1600).decode("ascii")

    with client.websocket_connect("/ws/4821/Supervisor/ja-JP") as sup_ws:
        sup_state_1 = sup_ws.receive_json()
        assert sup_state_1["event"] == "room_state"
        assert "Supervisor" in sup_state_1["peers"]

        with client.websocket_connect("/ws/4821/Worker/vi-VN") as wrk_ws:
            sup_state_2 = sup_ws.receive_json()
            wrk_state = wrk_ws.receive_json()
            assert sup_state_2["event"] == "room_state"
            assert wrk_state["event"] == "room_state"
            assert set(wrk_state["peers"].keys()) == {"Supervisor", "Worker"}

            # Supervisor starts PTT -> floor locked broadcast to both peers
            sup_ws.send_json({"action": "ptt_start"})
            sup_lock = sup_ws.receive_json()
            wrk_lock = wrk_ws.receive_json()
            assert sup_lock["event"] == "floor_locked"
            assert wrk_lock["event"] == "floor_locked"
            assert wrk_lock["message"] == "Supervisor is speaking..."

            # Worker tries to interrupt while Supervisor holds floor -> floor_busy
            wrk_ws.send_json({"action": "ptt_start"})
            wrk_busy = wrk_ws.receive_json()
            assert wrk_busy["event"] == "floor_busy"
            assert wrk_busy["speaker"] == "Supervisor"

            # Supervisor sends audio without safety_check -> immediate translate & TTS
            sup_ws.send_json(
                {"action": "ptt_audio", "audio_b64": pcm_b64, "safety_check": False}
            )
            sup_rel = sup_ws.receive_json()
            wrk_rel = wrk_ws.receive_json()
            assert sup_rel["event"] == "floor_released"
            assert wrk_rel["event"] == "floor_released"

            incoming = wrk_ws.receive_json()
            sent_ack = sup_ws.receive_json()
            assert incoming["event"] == "incoming_translation"
            assert incoming["from"] == "Supervisor"
            assert "15" in incoming["original"]
            assert "15" in incoming["translated"]
            decoded_wav = base64.b64decode(incoming["audio_b64"])
            assert decoded_wav[:4] == b"RIFF"
            assert decoded_wav[8:12] == b"WAVE"
            assert sent_ack["event"] == "translation_sent"


def test_safety_check_confirm_text_only_to_speaker_then_confirm_send() -> None:
    client = make_test_client()
    pcm_b64 = base64.b64encode(b"\x01\x02" * 800).decode("ascii")

    with client.websocket_connect("/ws/9012/Supervisor/ja-JP") as sup_ws:
        _ = sup_ws.receive_json()  # initial room_state
        with client.websocket_connect("/ws/9012/Worker/id-ID") as wrk_ws:
            _ = sup_ws.receive_json()
            _ = wrk_ws.receive_json()

            sup_ws.send_json({"action": "ptt_start"})
            assert sup_ws.receive_json()["event"] == "floor_locked"
            assert wrk_ws.receive_json()["event"] == "floor_locked"

            # Speaker sends audio with safety_check=True
            sup_ws.send_json(
                {"action": "ptt_audio", "audio_b64": pcm_b64, "safety_check": True}
            )
            assert sup_ws.receive_json()["event"] == "floor_released"
            assert wrk_ws.receive_json()["event"] == "floor_released"

            confirm_msg = sup_ws.receive_json()
            assert confirm_msg["event"] == "confirm_text"
            assert confirm_msg["text"]

            # Speaker edits critical number 15mm -> 50mm and confirms send
            sup_ws.send_json(
                {
                    "action": "confirm_send",
                    "verified_text": "鉄板の隙間を50ミリに変更してください。",
                }
            )

            incoming = wrk_ws.receive_json()
            assert incoming["event"] == "incoming_translation"
            assert incoming["from"] == "Supervisor"
            assert "50ミリ" in incoming["original"]
            assert "50ミリ" in incoming["translated"]
            assert incoming["audio_b64"]

            ack = sup_ws.receive_json()
            assert ack["event"] == "translation_sent"


def test_all_seven_locales_accepted() -> None:
    client = make_test_client()
    for idx, locale in enumerate(SUPPORTED_LANGUAGES.keys()):
        with client.websocket_connect(f"/ws/700{idx}/Worker/{locale}") as ws:
            state = ws.receive_json()
            assert state["event"] == "room_state"
            assert state["peers"]["Worker"] == locale
