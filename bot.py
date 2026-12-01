import os, io, re, time, json, textwrap, asyncio, requests, edge_tts
from gtts import gTTS
import numpy as np
from scipy.io.wavfile import write as write_wav
from PIL import Image, ImageDraw, ImageFont, ImageEnhance
Image.ANTIALIAS = Image.LANCZOS

from google import genai
from google.genai import types
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from moviepy.editor import (
    VideoFileClip, ImageClip, AudioFileClip,
    CompositeVideoClip, CompositeAudioClip, concatenate_videoclips
)

GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]
PIXABAY_API_KEY = os.environ.get("PIXABAY_API_KEY", "")
MODE = os.environ.get("VIDEO_MODE", "long")

is_short = (MODE == "short")
W, H = (720, 1280) if is_short else (1280, 720)
word_target = "130 words (strictly 45 to 55 seconds)" if is_short else "900 words (around 6 minutes)"
extra_tag = " #Shorts" if is_short else ""

FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
if not os.path.exists(FONT_BOLD):
    FONT_BOLD = None

past_topics = open("history.txt", encoding="utf-8").read() if os.path.exists("history.txt") else ""

# 25-second strict HTTP timeout so image generation NEVER hangs a run
client = genai.Client(api_key=GEMINI_API_KEY, http_options=types.HttpOptions(timeout=25000))

prompt = f"""You write viral, high-retention psychology scripts for NeuroVibe (US/UK global audience).
Invent ONE brand-new, fascinating psychology or human behavior video topic (never repeat: {past_topics[-1500:]}).
Return ONLY valid JSON with these exact keys:
- "title": viral CTR title under 55 characters (do NOT include #Shorts)
- "thumb_text": punchy 3 to 4 word thumbnail hook in ALL CAPS (e.g. "7 DARK PSYCHOLOGY TRICKS")
- "description": SEO-rich English YouTube description with psychological insights and call to action
- "tags": list of 10 global psychology & self-improvement SEO tags
- "video_keywords": list of 6 simple 2-word Pixabay motion video queries (e.g. "brain network", "chess strategy", "hourglass time", "abstract neon", "shadow silhouette", "universe stars")
- "ai_prompts": list of 6 vivid 3D stylized symbolic psychology illustration prompts (Pixar/Kurzgesagt style, dramatic lighting, zero text in image)
- "script": captivating {word_target} spoken English voiceover script. Start with a shocking hook! Short, punchy sentences with clear punctuation (. ! ?). NO headings, NO brackets, NO emojis."""

pkg = None
for m in client.models.list():
    if "gemini" in m.name and "flash" in m.name and "image" not in m.name and "audio" not in m.name:
        try:
            raw = client.models.generate_content(model=m.name, contents=prompt).text
            clean_json = raw.strip().removeprefix("```json").removesuffix("```").strip()
            pkg = json.loads(clean_json)
            break
        except Exception:
            continue

if not pkg:
    raise RuntimeError("Gemini busy; will retry next scheduled run.")

with open("history.txt", "a", encoding="utf-8") as h:
    h.write(pkg.get("title", "") + "\n")

async def try_edge_tts(script_text, voice_name):
    communicate = edge_tts.Communicate(script_text, voice_name)
    with open("voice.mp3", "wb") as f:
        async for chunk in communicate.stream():
            if chunk.get("type") == "audio":
                f.write(chunk.get("data"))

script_text = pkg.get("script", "")
audio_ok = False
for v_name in ["en-US-AndrewNeural", "en-US-GuyNeural", "en-US-ChristopherNeural"]:
    for attempt in range(2):
        try:
            asyncio.run(try_edge_tts(script_text, v_name))
            if os.path.exists("voice.mp3") and os.path.getsize("voice.mp3") > 10000:
                print(f"Generated voiceover with {v_name}", flush=True)
                audio_ok = True
                break
        except Exception as e:
            print(f"{v_name} attempt {attempt + 1} note:", e, flush=True)
            time.sleep(3)
    if audio_ok:
        break

if not audio_ok:
    print("Using gTTS backup voice engine...", flush=True)
    gTTS(text=script_text, lang="en", tld="us").save("voice.mp3")

voice_audio = AudioFileClip("voice.mp3")
target_duration = min(voice_audio.duration, 58.0) if is_short else voice_audio.duration
voice_audio = voice_audio.subclip(0, target_duration)

def generate_psych_bgm(duration_sec, filename="psych_bgm.wav"):
    sr = 22050
    t = np.linspace(0, duration_sec, int(sr * duration_sec), endpoint=False)
    prog = [
        [110.0, 130.81, 164.81, 246.94],
        [87.31, 130.81, 164.81, 196.0],
        [98.0, 146.83, 174.61, 220.0],
        [82.41, 123.47, 164.81, 196.0]
    ]
    bar_len = 5.0
    wave = np.zeros_like(t)
    for i, start in enumerate(np.arange(0, duration_sec, bar_len)):
        mask = (t >= start) & (t < start + bar_len)
        local_t = t[mask] - start
        env = np.sin(np.pi * np.minimum(local_t / bar_len, 1.0)) ** 0.7
        chord = prog[i % len(prog)]
        bar_sig = sum(np.sin(2 * np.pi * f * local_t) for f in chord) / len(chord)
        wave[mask] = bar_sig * env
    write_wav(filename, sr, np.int16(wave * 0.10 * 32767))

generate_psych_bgm(target_duration)
final_audio = CompositeAudioClip([voice_audio, AudioFileClip("psych_bgm.wav")])

# Download Real HD Motion Clips (Pixabay)
video_pool = []
if PIXABAY_API_KEY:
    vid_api = "/".join(["https:/", "pixabay.com", "api", "videos"]) + "/"
    for kw in pkg.get("video_keywords", ["brain network", "chess strategy", "abstract neon", "hourglass time"]):
        if len(video_pool) >= 6:
            break
        try:
            res = requests.get(vid_api, params=dict(key=PIXABAY_API_KEY, q=kw, per_page=3), timeout=15).json()
            for v in res.get("hits", []):
                vids = v.get("videos", {})
                v_url = vids.get("medium", {}).get("url") or vids.get("small", {}).get("url")
                if v_url:
                    v_file = f"raw_vid_{len(video_pool)}.mp4"
                    with open(v_file, "wb") as f:
                        f.write(requests.get(v_url, timeout=20).content)
                    video_pool.append(v_file)
                    if len(video_pool) >= 6:
                        break
        except Exception:
            pass
print(f"Loaded {len(video_pool)} HD video clips", flush=True)

# Generate Custom AI Images (with 25s strict timeout) + Pixabay Illustration Fallback
image_models = [m.name for m in client.models.list() if "image" in m.name and "gemini" in m.name][:1]
image_pool = []
for idx, ai_p in enumerate(pkg.get("ai_prompts", ["3d glowing human brain neural network"] * 4)[:4]):
    img_file = f"ai_scene_{idx}.jpg"
    saved = False
    for im_model in image_models:
        try:
            resp = client.models.generate_content(
                model=im_model,
                contents=f"Vibrant 3D stylized Pixar/Kurzgesagt illustration: {ai_p}. Dramatic lighting, rich colors, zero text.",
                config=types.GenerateContentConfig(response_modalities=["IMAGE"])
            )
            for cand in resp.candidates:
                for part in cand.content.parts:
                    if getattr(part, "inline_data", None) and part.inline_data.data:
                        Image.open(io.BytesIO(part.inline_data.data)).convert("RGB").resize((W, H)).save(img_file)
                        saved = True
                        print(f"Generated custom AI image {idx + 1}", flush=True)
                        break
        except Exception as e:
            print(f"AI image {idx + 1} skipped ({e}), using Pixabay art...", flush=True)
    if not saved and PIXABAY_API_KEY:
        try:
            pix_api = "/".join(["https:/", "pixabay.com", "api"]) + "/"
            r = requests.get(pix_api, params=dict(key=PIXABAY_API_KEY, q="brain psychology neon", orientation="vertical" if is_short else "horizontal", per_page=10), timeout=15).json()
            hits = r.get("hits", [])
            if hits:
                hit = hits[idx % len(hits)]
                img_bytes = requests.get(hit.get("largeImageURL"), timeout=15).content
                ImageEnhance.Color(Image.open(io.BytesIO(img_bytes)).convert("RGB").resize((W, H))).enhance(1.25).save(img_file)
                saved = True
        except Exception:
            pass
    if saved:
        image_pool.append(img_file)
print(f"Loaded {len(image_pool)} custom images", flush=True)

timeline_clips = []
cur_time = 0.0
step = 0
seg_len = 4.5 if is_short else 7.0

while cur_time < target_duration:
    use_len = min(seg_len, target_duration - cur_time)
    if use_len <= 0.2:
        break
    if step % 2 == 0 and video_pool:
        v_path = video_pool[(step // 2) % len(video_pool)]
        rc = VideoFileClip(v_path).without_audio()
        rc = rc.subclip(0, min(rc.duration, use_len))
        if is_short:
            rc = rc.resize(height=H).crop(x_center=rc.w / 2, width=W, height=H)
        else:
            rc = rc.resize((W, H))
        timeline_clips.append(rc)
        cur_time += rc.duration
    elif image_pool:
        i_path = image_pool[(step // 2) % len(image_pool)]
        ic = (
            ImageClip(i_path)
            .set_duration(use_len)
            .resize(lambda t: 1.0 + 0.07 * (t / max(use_len, 0.1)))
            .set_position(("center", "center"))
        )
        timeline_clips.append(ic)
        cur_time += use_len
    else:
        bg_fallback = f"fallback_{step}.jpg"
        Image.new("RGB", (W, H), (22, 38, 82)).save(bg_fallback)
        timeline_clips.append(ImageClip(bg_fallback).set_duration(use_len))
        cur_time += use_len
    step += 1

base_video = concatenate_videoclips(timeline_clips, method="compose").subclip(0, target_duration)

def fmt_srt(sec):
    h, m, s = int(sec // 3600), int((sec % 3600) // 60), int(sec % 60)
    ms = int((sec - int(sec)) * 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

raw_phrases = [p.strip() for p in re.split(r'(?<=[.!?,;])\s+', script_text) if p.strip()]
