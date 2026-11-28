import os, io, json, asyncio, requests, edge_tts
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
    ImageClip, AudioFileClip, CompositeVideoClip,
    CompositeAudioClip, concatenate_videoclips
)

GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]
PIXABAY_API_KEY = os.environ.get("PIXABAY_API_KEY", "")
VOICE = "en-US-AndrewNeural"

FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
if not os.path.exists(FONT_BOLD):
    FONT_BOLD = None

past_topics = open("history.txt", encoding="utf-8").read() if os.path.exists("history.txt") else ""

client = genai.Client(api_key=GEMINI_API_KEY)
prompt = f"""You write viral, high-retention scripts for NeuroVibe, a global 3D Animated Psychology & Human Behavior YouTube channel.
Invent ONE brand-new, fascinating psychology or human behavior video topic (never repeat: {past_topics[-1500:]}).
Return ONLY valid JSON with these exact keys:
- "title": viral CTR title under 58 characters
- "thumb_text": punchy 3 to 4 word thumbnail hook in ALL CAPS (e.g. "7 DARK PSYCHOLOGY TRICKS")
- "description": SEO-rich English YouTube description with psychological insights and call to action
- "tags": list of 10 global psychology & self-improvement SEO tags
- "scenes": list of 12 objects, each with "prompt" (vivid 3D stylized symbolic psychology illustration prompt, no text) and "fallback_kw" (simple 2-word Pixabay search query like "human brain", "chess piece", "maze puzzle", "hourglass sand", "neural network", "shadow silhouette", "mountain peak", "clock gears", "unlocking door", "lightbulb idea", "compass direction", "galaxy mind")
- "script": captivating 900-word spoken English voiceover script (around 6 minutes). ONLY spoken words, no headings, no brackets, no emojis."""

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

async def make_audio_and_subs():
    communicate = edge_tts.Communicate(pkg.get("script"), VOICE)
    submaker = edge_tts.SubMaker()
    with open("voice.mp3", "wb") as f:
        async for chunk in communicate.stream():
            if chunk.get("type") == "audio":
                f.write(chunk.get("data"))
            elif chunk.get("type") == "WordBoundary":
                submaker.feed(chunk)
    with open("captions.srt", "w", encoding="utf-8") as srt:
        srt.write(submaker.get_srt())

asyncio.run(make_audio_and_subs())
voice_audio = AudioFileClip("voice.mp3")
target_duration = voice_audio.duration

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

# Find any available Gemini native image model on your free key
image_models = [m.name for m in client.models.list() if "image" in m.name and "gemini" in m.name]
print("Available Gemini image models:", image_models)

def generate_scene_image(scene_obj, out_file, idx):
    scene_text = scene_obj.get("prompt", str(scene_obj)) if isinstance(scene_obj, dict) else str(scene_obj)
    fallback_kw = scene_obj.get("fallback_kw", "human brain neural") if isinstance(scene_obj, dict) else "human brain neural"

    # 1. Try Gemini Native Free Image Generation first
    for im_model in image_models:
        try:
            full_prompt = f"Generate a vibrant 3D stylized Pixar and Kurzgesagt inspired illustration for: {scene_text}. Dramatic lighting, rich colors, 16:9 widescreen, zero text, no words."
            resp = client.models.generate_content(
                model=im_model,
                contents=full_prompt,
                config=types.GenerateContentConfig(response_modalities=["IMAGE"])
            )
            for cand in resp.candidates:
                for part in cand.content.parts:
                    if getattr(part, "inline_data", None) and part.inline_data.data:
                        Image.open(io.BytesIO(part.inline_data.data)).convert("RGB").resize((1280, 720)).save(out_file)
                        print(f"Scene {idx + 1}: Generated custom Gemini AI art!")
                        return True
        except Exception as e:
            print(f"Scene {idx + 1} Gemini image note:", e)

    # 2. Guaranteed Vivid Visual Fallback via Pixabay (Searches specific scene keyword across all image types)
    if PIXABAY_API_KEY:
        pix_api = "/".join(["https:/", "pixabay.com", "api"]) + "/"
        for q_try in [fallback_kw, "brain mind", "abstract neon", "universe galaxy"]:
            try:
                r = requests.get(pix_api, params=dict(key=PIXABAY_API_KEY, q=q_try, orientation="horizontal", per_page=15), timeout=15).json()
                hits = r.get("hits", [])
                if hits:
                    chosen_hit = hits[idx % len(hits)]
                    img_bytes = requests.get(chosen_hit.get("largeImageURL"), timeout=15).content
                    img = Image.open(io.BytesIO(img_bytes)).convert("RGB").resize((1280, 720))
                    img = ImageEnhance.Color(img).enhance(1.25)
                    img.save(out_file)
                    print(f"Scene {idx + 1}: Loaded vivid Pixabay art for '{q_try}'!")
                    return True
            except Exception:
                continue
    return False

raw_scenes = pkg.get("scenes", [])
if not raw_scenes:
    raw_scenes = [dict(prompt="3d glowing human brain", fallback_kw=kw) for kw in ["human brain", "chess strategy", "maze puzzle", "hourglass time", "neural network", "mountain summit", "clock gears", "galaxy universe", "lightbulb idea", "compass path", "key lock", "sunrise horizon"]]

scene_duration = target_duration / len(raw_scenes)
animated_clips = []

for i, sc in enumerate(raw_scenes):
    fname = f"scene_{i}.jpg"
    ok = generate_scene_image(sc, fname, i)
    if not ok:
        Image.new("RGB", (1280, 720), (25, 45, 95)).save(fname)

    clip = (
        ImageClip(fname)
        .set_duration(scene_duration)
        .resize(lambda t: 1.0 + 0.07 * (t / scene_duration))
        .set_position(("center", "center"))
    )
    animated_clips.append(clip)

base_video = concatenate_videoclips(animated_clips, method="compose").subclip(0, target_duration)

# Burn Bold Yellow Subtitles Directly Onto Every Frame (Handles \r\n line endings cleanly!)
def srt_time_to_sec(t):
    h, m, s_ms = t.split(":")
    s, ms = s_ms.split(",")
    return int(h)*3600 + int(m)*60 + int(s) + int(ms)/1000.0

srt_text = open("captions.srt", "r", encoding="utf-8").read().replace("\r\n", "\n")
blocks = srt_text.strip().split("\n\n")

sub_clips = [base_video]
font_sub = ImageFont.truetype(FONT_BOLD, 44) if FONT_BOLD else ImageFont.load_default(size=44)

for idx, b in enumerate(blocks):
    lines = [l.strip() for l in b.split("\n") if l.strip()]
    if len(lines) >= 3:
        it = iter(lines)
        next(it)
        timestamp_line = next(it)
        text = " ".join(it).strip()
        if "-->" in timestamp_line and text:
            start_str, end_str = timestamp_line.split("-->")
            start_s = srt_time_to_sec(start_str.strip())
            end_s = min(srt_time_to_sec(end_str.strip()), target_duration)
            if end_s <= start_s:
                continue
            cap_img = Image.new("RGBA", (1280, 130), (0, 0, 0, 210))
            d = ImageDraw.Draw(cap_img)
            d.text(
                (640, 65),
                text.upper()[:54],
                fill=(255, 230, 50, 255),
                font=font_sub,
                anchor="mm",
                stroke_width=3,
                stroke_fill=(0, 0, 0, 255)
            )
            cap_path = f"sub_{idx}.png"
            cap_img.save(cap_path)
            sub_clips.append(ImageClip(cap_path).set_start(start_s).set_duration(end_s - start_s).set_position(("center", 565)))

print(f"Burned {len(sub_clips) - 1} bold yellow on-screen subtitle overlays onto video!")
final_video = CompositeVideoClip(sub_clips).set_audio(final_audio)
final_video.write_videofile("youtube_ready_video.mp4", fps=24, codec="libx264", audio_codec="aac")

# Studio-Grade Thumbnail
thumb_bg = Image.open("scene_0.jpg").convert("RGB").resize((1280, 720))
thumb_bg = ImageEnhance.Contrast(thumb_bg).enhance(1.3)
thumb_bg = ImageEnhance.Color(thumb_bg).enhance(1.25)

grad = Image.new("RGBA", (1280, 720), (0, 0, 0, 0))
g_draw = ImageDraw.Draw(grad)
