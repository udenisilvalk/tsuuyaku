#!/usr/bin/env python3
"""
Generate 15 essential shipbuilding safety phrases across all 7 supported languages:
  - Writes audio files (.wav, 16 kHz 16-bit mono PCM) to ../android-app/app/src/main/res/raw/
  - Writes phrase metadata to ../android-app/app/src/main/assets/safety_phrases.json

When AZURE_SPEECH_KEY is configured in .env or environment variables, uses Azure Neural TTS.
When AZURE_SPEECH_KEY is empty (or --placeholder is passed), generates valid audible 16 kHz
mono WAV alert tones so the Android app compiles and plays audio immediately out of the box.
"""
from __future__ import annotations

import argparse
import html
import json
import math
import os
import struct
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

import httpx
from dotenv import load_dotenv

load_dotenv()

LOCALE_CONFIG: List[Tuple[str, str, str, str]] = [
    # (short_code, bcp47_locale, tts_voice, ssml_lang)
    ("ja", "ja-JP", "ja-JP-NanamiNeural", "ja-JP"),
    ("zh", "zh-CN", "zh-CN-XiaoxiaoNeural", "zh-CN"),
    ("id", "id-ID", "id-ID-GadisNeural", "id-ID"),
    ("vi", "vi-VN", "vi-VN-HoaiMyNeural", "vi-VN"),
    ("tl", "tl-PH", "fil-PH-BlessicaNeural", "fil-PH"),
    ("si", "si-LK", "si-LK-ThiliniNeural", "si-LK"),
    ("bn", "bn-BD", "bn-BD-NabanitaNeural", "bn-BD"),
]

# 15 essential shipbuilding & ship-hull safety phrases across all 7 languages.
# Tailored for personal Android BYOD smartphones paired with close-talking boom headsets.
SAFETY_PHRASES: List[Dict[str, Any]] = [
    {
        "id": 1,
        "code": "safety_01",
        "category": "EMERGENCY",
        "severity": "CRITICAL",
        "en": "STOP IMMEDIATELY! Emergency!",
        "translations": {
            "ja": "直ちに作業を中止！緊急停止！",
            "zh": "立即停止作业！紧急停止！",
            "id": "HENTIKAN SEGERA! Berhenti darurat!",
            "vi": "DỪNG LẠI NGAY! Dừng khẩn cấp!",
            "tl": "ITIGIL AGAD! Emergency stop!",
            "si": "වහාම නවත්වන්න! හදිසි නැවතුම!",
            "bn": "এখনই থামুন! জরুরি বিরতি!",
        },
    },
    {
        "id": 2,
        "code": "safety_02",
        "category": "CRANE",
        "severity": "CRITICAL",
        "en": "Watch out! Crane load overhead!",
        "translations": {
            "ja": "頭上注意！クレーン吊り荷が通ります！",
            "zh": "注意头顶！起重机吊物正在经过！",
            "id": "Awas di atas! Beban derek sedang melintas!",
            "vi": "Coi chừng phía trên! Tải cẩu đang đi qua!",
            "tl": "Mag-ingat sa itaas! May dumadaan na kargada ng crane!",
            "si": "ඉහළ බලන්න! දොඹකර බරක් ගමන් කරයි!",
            "bn": "মাথার উপরে দেখুন! ক্রেনের বোঝা যাচ্ছে!",
        },
    },
    {
        "id": 3,
        "code": "safety_03",
        "category": "EMERGENCY",
        "severity": "CRITICAL",
        "en": "Fire! Evacuate the hull block immediately!",
        "translations": {
            "ja": "火災発生！直ちに船殻ブロックから避難してください！",
            "zh": "发生火灾！请立即撤离船体分段！",
            "id": "Kebakaran! Segera evakuasi dari blok lambung kapal!",
            "vi": "Cháy! Sơ tán khỏi khối thân tàu ngay lập tức!",
            "tl": "Sunog! Lumikas agad mula sa hull block!",
            "si": "ගින්නක්! වහාම නැව් බඳ කොටසින් ඉවත් වන්න!",
            "bn": "আগুন! এখনই জাহাজের হাল ব্লক থেকে সরে যান!",
        },
    },
    {
        "id": 4,
        "code": "safety_04",
        "category": "FALL_HAZARD",
        "severity": "HIGH",
        "en": "Open hatch ahead! Watch your step!",
        "translations": {
            "ja": "前方に開口ハッチあり！足元に注意してください！",
            "zh": "前方舱口打开！请注意脚下！",
            "id": "Palka terbuka di depan! Hati-hati melangkah!",
            "vi": "Cửa hầm mở phía trước! Cẩn thận bước chân!",
            "tl": "Bukas ang hatch sa harap! Mag-ingat sa paghakbang!",
            "si": "ඉදිරියෙන් විවෘත හැච් එකක්! ඔබේ පියවර ගැන සැලකිලිමත් වන්න!",
            "bn": "সামনে খোলা হ্যাচ আছে! পা দেখে হাঁটুন!",
        },
    },
    {
        "id": 5,
        "code": "safety_05",
        "category": "FALL_HAZARD",
        "severity": "HIGH",
        "en": "Clip your safety harness before climbing scaffolding!",
        "translations": {
            "ja": "足場に登る前に安全帯のフックを掛けてください！",
            "zh": "攀爬脚手架前请扣好安全带挂钩！",
            "id": "Kaitkan sabuk pengaman sebelum naik perancah!",
            "vi": "Móc dây đai an toàn trước khi leo giàn giáo!",
            "tl": "Ikabit ang safety harness bago umakyat sa scaffolding!",
            "si": "පලංචියට නැගීමට පෙර ආරක්ෂක පටිය සවි කරන්න!",
            "bn": "ভাড়ায় ওঠার আগে সেফটি হারনেস আটকে নিন!",
        },
    },
    {
        "id": 6,
        "code": "safety_06",
        "category": "HEAT",
        "severity": "HIGH",
        "en": "Danger! Hot steel plate — do not touch!",
        "translations": {
            "ja": "危険！鉄板が高温です。絶対に触らないでください！",
            "zh": "危险！钢板高温，切勿触摸！",
            "id": "Bahaya! Pelat baja panas — jangan disentuh!",
            "vi": "Nguy hiểm! Tấm thép nóng — không được chạm vào!",
            "tl": "Panganib! Mainit ang bakal — huwag hawakan!",
            "si": "අනතුරුයි! වානේ තහඩුව උණුසුම් — ස්පර්ශ නොකරන්න!",
            "bn": "বিপদ! স্টিল প্লেট গরম — স্পর্শ করবেন না!",
        },
    },
    {
        "id": 7,
        "code": "safety_07",
        "category": "ELECTRICAL",
        "severity": "CRITICAL",
        "en": "High voltage cable! Keep clear!",
        "translations": {
            "ja": "高圧ケーブルあり！近づかないでください！",
            "zh": "高压电缆！请保持距离！",
            "id": "Kabel tegangan tinggi! Menjauhlah!",
            "vi": "Cáp điện cao thế! Tránh xa khu vực này!",
            "tl": "High voltage cable! Lumayo rito!",
            "si": "අධි වෝල්ටීයතා රැහැන්! ඈත්ව සිටින්න!",
            "bn": "উচ্চ ভোল্টেজের তার! দূরে থাকুন!",
        },
    },
    {
        "id": 8,
        "code": "safety_08",
        "category": "SLIP",
        "severity": "MEDIUM",
        "en": "Slippery oil on deck — walk carefully!",
        "translations": {
            "ja": "甲板に油漏れあり！滑りやすいので注意！",
            "zh": "甲板有油污湿滑，请小心行走！",
            "id": "Ada oli licin di dek — berjalanlah dengan hati-hati!",
            "vi": "Có dầu trơn trên boong — đi lại cẩn thận!",
            "tl": "Madulas ang langis sa deck — mag-ingat sa paglakad!",
            "si": "තට්ටුවේ තෙල් ලිස්සන සුළුයි — ප්‍රවේශමෙන් ඇවිදින්න!",
            "bn": "ডেকে তেল পড়ে পিচ্ছিল — সাবধানে হাঁটুন!",
        },
    },
    {
        "id": 9,
        "code": "safety_09",
        "category": "VEHICLE",
        "severity": "HIGH",
        "en": "Forklift approaching — step aside!",
        "translations": {
            "ja": "フォークリフト接近中！通路の端に避けてください！",
            "zh": "叉车正在靠近，请让到一旁！",
            "id": "Forklift mendekat — minggirlah!",
            "vi": "Xe nâng đang tới — hãy tránh sang một bên!",
            "tl": "Papalapit ang forklift — tumabi muna!",
            "si": "ෆෝක්ලිෆ්ට් රථය ළඟා වේ — පසෙකට වන්න!",
            "bn": "ফর্কলিফট আসছে — পাশে সরে দাঁড়ান!",
        },
    },
    {
        "id": 10,
        "code": "safety_10",
        "category": "DIMENSION",
        "severity": "MEDIUM",
        "en": "Stop and verify measurement before cutting!",
        "translations": {
            "ja": "切断前に寸法を再確認してください！",
            "zh": "切割前请停止并重新确认尺寸！",
            "id": "Berhenti dan periksa ukuran sebelum memotong!",
            "vi": "Dừng lại và kiểm tra kích thước trước khi cắt!",
            "tl": "Huminto at suriin muna ang sukat bago magputol!",
            "si": "කැපීමට පෙර නවතා මිනුම් නැවත පරීක්ෂා කරන්න!",
            "bn": "কাটার আগে থামুন এবং মাপ যাচাই করুন!",
        },
    },
    {
        "id": 11,
        "code": "safety_11",
        "category": "OPERATION",
        "severity": "MEDIUM",
        "en": "Hold position — wait for supervisor signal.",
        "translations": {
            "ja": "そのまま待機！現場監督の合図を待ってください。",
            "zh": "原地等待，听候主管信号。",
            "id": "Tahan posisi — tunggu aba-aba pengawas.",
            "vi": "Giữ nguyên vị trí — chờ tín hiệu của giám sát.",
            "tl": "Manatili sa posisyon — hintayin ang senyas ng supervisor.",
            "si": "ස්ථානයේ රැඳී සිටින්න — අධීක්ෂකගේ සංඥාව එනතුරු රැඳෙන්න.",
            "bn": "অবস্থানে থাকুন — সুপারভাইজারের সংকেতের জন্য অপেক্ষা করুন।",
        },
    },
    {
        "id": 12,
        "code": "safety_12",
        "category": "QUALITY",
        "severity": "MEDIUM",
        "en": "Check bolt torque and tack weld alignment.",
        "translations": {
            "ja": "ボルトの締め付けトルクと仮付け位置を確認してください。",
            "zh": "请检查螺栓扭矩和点焊定位。",
            "id": "Periksa torsi baut dan posisi las titik.",
            "vi": "Kiểm tra lực siết bu-lông và vị trí hàn đính.",
            "tl": "Suriin ang bolt torque at ang alignment ng tack weld.",
            "si": "බෝල්ට් තද කිරීම සහ ටැක් වෙල්ඩ් පෙළගැස්ම පරීක්ෂා කරන්න.",
            "bn": "বোল্টের টর্ক এবং ট্যাক ওয়েল্ডের অবস্থান পরীক্ষা করুন।",
        },
    },
    {
        "id": 13,
        "code": "safety_13",
        "category": "EMERGENCY",
        "severity": "CRITICAL",
        "en": "Worker injured! Call supervisor and first aid now!",
        "translations": {
            "ja": "負傷者発生！すぐに監督と救護を呼んでください！",
            "zh": "有工人受伤！请立即呼叫主管和急救人员！",
            "id": "Pekerja terluka! Panggil pengawas dan P3K sekarang!",
            "vi": "Có công nhân bị thương! Gọi giám sát và sơ cứu ngay!",
            "tl": "May nasugatang manggagawa! Tumawag agad ng supervisor at first aid!",
            "si": "සේවකයෙකුට තුවාලයි! වහාම අධීක්ෂක සහ ප්‍රථමාධාර කැඳවන්න!",
            "bn": "কর্মী আহত হয়েছেন! এখনই সুপারভাইজার ও প্রাথমিক চিকিৎসা ডাকুন!",
        },
    },
    {
        "id": 14,
        "code": "safety_14",
        "category": "CONFINED_SPACE",
        "severity": "HIGH",
        "en": "Check ballast tank ventilation before entering!",
        "translations": {
            "ja": "バラストタンクに入る前に換気を確認してください！",
            "zh": "进入压载舱前请确认通风正常！",
            "id": "Periksa ventilasi tangki balas sebelum masuk!",
            "vi": "Kiểm tra thông gió két dằn trước khi vào!",
            "tl": "Suriin ang bentilasyon ng ballast tank bago pumasok!",
            "si": "බැලස්ට් ටැංකියට ඇතුළු වීමට පෙර වාතාශ්‍රය පරීක්ෂා කරන්න!",
            "bn": "ব্যালাস্ট ট্যাঙ্কে ঢোকার আগে বায়ু চলাচল পরীক্ষা করুন!",
        },
    },
    {
        "id": 15,
        "code": "safety_15",
        "category": "CONFIRM",
        "severity": "LOW",
        "en": "Understood — area is clear and safe to proceed.",
        "translations": {
            "ja": "了解しました。周囲の安全確認よし、作業を開始します。",
            "zh": "明白，现场安全无异常，可以继续作业。",
            "id": "Dimengerti — area aman dan siap dilanjutkan.",
            "vi": "Đã hiểu — khu vực an toàn, có thể tiếp tục.",
            "tl": "Naintindihan — ligtas ang lugar at maaari nang magpatuloy.",
            "si": "තේරුණා — ප්‍රදේශය ආරක්ෂිතයි, ඉදිරියට යා හැක.",
            "bn": "বুঝেছি — এলাকা নিরাপদ, কাজ চালিয়ে যাওয়া যাবে।",
        },
    },
]


def wrap_pcm_to_wav(pcm_bytes: bytes, sample_rate: int = 16000) -> bytes:
    data_size = len(pcm_bytes)
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        36 + data_size,
        b"WAVE",
        b"fmt ",
        16,
        1,
        1,
        sample_rate,
        sample_rate * 2,
        2,
        16,
        b"data",
        data_size,
    )
    return header + pcm_bytes


def build_placeholder_wav(phrase_id: int, severity: str, lang_idx: int) -> bytes:
    """Create a short, clean, audible 16 kHz mono WAV cue tailored to severity."""
    sample_rate = 16000
    base_freq = 440.0 + (phrase_id % 6) * 55.0 + lang_idx * 18.0
    if severity == "CRITICAL":
        # Urgent two-pulse alert beep
        notes = [(880.0, 0.12), (0.0, 0.05), (987.77, 0.14)]
    elif severity == "HIGH":
        notes = [(659.25, 0.14), (0.0, 0.04), (783.99, 0.14)]
    else:
        notes = [(base_freq, 0.18)]

    pcm = bytearray()
    for freq, dur in notes:
        n_samples = int(sample_rate * dur)
        fade = max(1, min(160, n_samples // 5))
        for i in range(n_samples):
            if freq <= 0.0:
                val = 0
            else:
                env = 1.0
                if i < fade:
                    env = i / fade
                elif i > n_samples - fade:
                    env = (n_samples - i) / fade
                val = int(11000 * env * math.sin(2.0 * math.pi * freq * (i / sample_rate)))
            pcm.extend(struct.pack("<h", max(-32768, min(32767, val))))

    return wrap_pcm_to_wav(bytes(pcm), sample_rate=sample_rate)


def synthesize_azure_tts(
    client: httpx.Client,
    speech_key: str,
    speech_region: str,
    text: str,
    voice_name: str,
    ssml_lang: str,
) -> bytes:
    ssml = (
        f"<speak version='1.0' xml:lang='{ssml_lang}'>"
        f"<voice name='{voice_name}'>{html.escape(text)}</voice>"
        f"</speak>"
    )
    url = f"https://{speech_region}.tts.speech.microsoft.com/cognitiveservices/v1"
    resp = client.post(
        url,
        headers={
            "Ocp-Apim-Subscription-Key": speech_key,
            "Content-Type": "application/ssml+xml",
            "X-Microsoft-OutputFormat": "riff-16khz-16bit-mono-pcm",
            "User-Agent": "kasei-factory-poc-offline-generator",
        },
        content=ssml.encode("utf-8"),
    )
    resp.raise_for_status()
    return resp.content


def generate_assets(use_placeholder: bool = False) -> Tuple[int, Path]:
    script_dir = Path(__file__).resolve().parent
    raw_dir = (script_dir / "../android-app/app/src/main/res/raw").resolve()
    assets_dir = (script_dir / "../android-app/app/src/main/assets").resolve()
    raw_dir.mkdir(parents=True, exist_ok=True)
    assets_dir.mkdir(parents=True, exist_ok=True)

    speech_key = os.getenv("AZURE_SPEECH_KEY", "").strip()
    speech_region = os.getenv("AZURE_SPEECH_REGION", "japaneast").strip() or "japaneast"

    placeholder_mode = use_placeholder or not bool(speech_key)
    mode_label = "PLACEHOLDER WAV" if placeholder_mode else f"AZURE NEURAL TTS ({speech_region})"
    print(f"[generate_offline_audio] Mode: {mode_label}")
    print(f"[generate_offline_audio] Output raw dir: {raw_dir}")

    json_records: List[Dict[str, Any]] = []
    generated_count = 0

    with httpx.Client(timeout=20.0) as client:
        for phrase in SAFETY_PHRASES:
            phrase_id = phrase["id"]
            code = phrase["code"]
            audio_res_map: Dict[str, str] = {}

            for lang_idx, (short_code, bcp47, voice, ssml_lang) in enumerate(LOCALE_CONFIG):
                res_name = f"{code}_{short_code}"
                wav_path = raw_dir / f"{res_name}.wav"
                text = phrase["translations"][short_code]

                if placeholder_mode:
                    wav_bytes = build_placeholder_wav(phrase_id, phrase["severity"], lang_idx)
                else:
                    wav_bytes = synthesize_azure_tts(
                        client=client,
                        speech_key=speech_key,
                        speech_region=speech_region,
                        text=text,
                        voice_name=voice,
                        ssml_lang=ssml_lang,
                    )

                wav_path.write_bytes(wav_bytes)
                audio_res_map[short_code.upper()] = res_name
                generated_count += 1

            json_records.append(
                {
                    "id": phrase_id,
                    "code": code,
                    "category": phrase["category"],
                    "severity": phrase["severity"],
                    "en": phrase["en"],
                    "ja": phrase["translations"]["ja"],
                    "zh": phrase["translations"]["zh"],
                    "idText": phrase["translations"]["id"],
                    "vi": phrase["translations"]["vi"],
                    "tl": phrase["translations"]["tl"],
                    "si": phrase["translations"]["si"],
                    "bn": phrase["translations"]["bn"],
                    "audioResources": audio_res_map,
                }
            )

    json_path = assets_dir / "safety_phrases.json"
    json_path.write_text(json.dumps(json_records, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[generate_offline_audio] Wrote {generated_count} WAV files and {json_path}")
    return generated_count, json_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate offline shipbuilding safety audio & JSON assets.")
    parser.add_argument(
        "--placeholder",
        action="store_true",
        help="Force placeholder 16 kHz mono WAV generation even if AZURE_SPEECH_KEY is set.",
    )
    args = parser.parse_args()
    generate_assets(use_placeholder=args.placeholder)
    return 0


if __name__ == "__main__":
    sys.exit(main())
