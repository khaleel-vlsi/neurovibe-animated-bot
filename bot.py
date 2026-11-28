import os, json, urllib.parse, asyncio, requests, edge_tts
import numpy as np
from scipy.io.wavfile import write as write_wav
from PIL import Image, ImageDraw, ImageFont, ImageEnhance
Image.ANTIALIAS = Image.LANCZOS

from google import genai
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from moviepy.editor import (
    ImageClip, AudioFileClip, CompositeVideoClip,
    CompositeAudioClip, concatenate_videoclips
)

GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]
VOICE = "en-US-AndrewNeural"

past_topics = open("history.txt", encoding="utf-8").read() if os.path.exists("history.txt") else ""

client = genai.Client(api_key=GEMINI_API_KEY)
prompt = f"""You write viral, mind-blowing scripts for NeuroVibe, a global 3D Animated Psychology & Human Behavior YouTube channel (US/UK/Canada/Australia audience).
Invent ONE brand-new, high-CTR psychology or human behavior video topic (never repeat: {past_topics[-1500:]}).
Return ONLY valid JSON with these exact keys:
- "title": viral CTR title under 58 characters
- "thumb_text": punchy 3 to 4 word thumbnail hook in ALL CAPS (e.g. "7 DARK PSYCHOLOGY TRICKS")
- "thumb_prompt": dramatic 3D stylized symbolic psychology illustration prompt for thumbnail (e.g. "glowing golden human silhouette brain chess piece standing on dark mirrored floor with dramatic neon cyan and amber rim lighting, 3d render, no text")
- "description": SEO-rich English YouTube description with psychological insights and call to action
- "tags": list of 10 global psychology & self-improvement SEO tags
- "scenes": list of 14 distinct 3D stylized animated scene prompts matching the story flow (symbolic, cinematic 3D digital art, vibrant lighting, zero text in images)
- "script": captivating 950-word spoken English voiceover script (around 6 minutes). ONLY spoken words, no headings, no brackets, no emojis."""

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

# Synthesize deep, mysterious psychology ambient background music (10% volume)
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

# Generate 14 Custom 3D Animated Scenes & Apply Smooth Camera Motion
scenes = pkg.get("scenes", ["3d stylized illustration of glowing human brain neural network, cinematic lighting"] * 12)
scene_duration = target_duration / len(scenes)
animated_clips = []

for i, scene_prompt in enumerate(scenes):
    encoded = urllib.parse.quote(f"{scene_prompt}, 3d stylized animation art, Pixar and Kurzgesagt inspired lighting, 4k, no text, no watermark")
    base_ai = "/".join(["https:/", "image.pollinations.ai", "prompt", encoded])
    img_url = f"{base_ai}?width=1280&height=720&nologo=true&seed={i+20}"
    fname = f"scene_{i}.jpg"
    try:
        r = requests.get(img_url, timeout=60)
        if r.status_code == 200 and len(r.content) > 5000:
            with open(fname, "wb") as f:
                f.write(r.content)
        else:
            Image.new("RGB", (1280, 720), (15, 23, 42)).save(fname)
    except Exception:
        Image.new("RGB", (1280, 720), (15, 23, 42)).save(fname)

    clip = (
        ImageClip(fname)
        .set_duration(scene_duration)
        .resize(lambda t: 1.0 + 0.05 * (t / scene_duration))
        .set_position(("center", "center"))
    )
    animated_clips.append(clip)

base_video = concatenate_videoclips(animated_clips, method="compose").subclip(0, target_duration)

def srt_time_to_sec(t):
    h, m, s_ms = t.split(":")
    s, ms = s_ms.split(",")
    return int(h)*3600 + int(m)*60 + int(s) + int(ms)/1000.0

with open("captions.srt", "r", encoding="utf-8") as f:
    blocks = f.read().strip().split("\n\n")

sub_clips = [base_video]
font_sub = ImageFont.load_default(size=42)

for idx, b in enumerate(blocks):
    lines = b.split("\n")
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
            cap_img = Image.new("RGBA", (1280, 115), (0, 0, 0, 190))
            d = ImageDraw.Draw(cap_img)
            d.text((640, 57), text[:66], fill=(255, 230, 60, 255), font=font_sub, anchor="mm")
            cap_path = f"sub_{idx}.png"
            cap_img.save(cap_path)
            sub_clips.append(ImageClip(cap_path).set_start(start_s).set_duration(end_s - start_s).set_position(("center", 580)))

final_video = CompositeVideoClip(sub_clips).set_audio(final_audio)
final_video.write_videofile("youtube_ready_video.mp4", fps=24, codec="libx264", audio_codec="aac")

# Studio-Grade 3D Psychology Thumbnail
thumb_bg = Image.new("RGB", (1280, 720), color=(12, 18, 36))
t_prompt = pkg.get("thumb_prompt", "glowing golden human silhouette brain chess piece on dark floor, dramatic cyan and gold lighting, 3d render")
encoded_t = urllib.parse.quote(f"{t_prompt}, ultra detailed 3d art, dramatic studio lighting, no text")
base_t_ai = "/".join(["https:/", "image.pollinations.ai", "prompt", encoded_t])
try:
    rt = requests.get(f"{base_t_ai}?width=1280&height=720&nologo=true&seed=99", timeout=45)
    if rt.status_code == 200 and len(rt.content) > 8000:
        with open("thumb_ai.jpg", "wb") as f:
            f.write(rt.content)
        thumb_bg = Image.open("thumb_ai.jpg").convert("RGB").resize((1280, 720))
except Exception:
    pass

thumb_bg = ImageEnhance.Contrast(thumb_bg).enhance(1.25)
grad = Image.new("RGBA", (1280, 720), (0, 0, 0, 0))
g_draw = ImageDraw.Draw(grad)
for x in range(1280):
    alpha = int(max(40, 225 - (x / 1280.0) * 180))
    g_draw.line([(x, 0), (x, 720)], fill=(6, 10, 22, alpha))

comp = Image.alpha_composite(thumb_bg.convert("RGBA"), grad).convert("RGB")
draw = ImageDraw.Draw(comp)
draw.rectangle((0, 0, 20, 720), fill=(0, 210, 255))

font_thumb = ImageFont.load_default(size=90)
words = pkg.get("thumb_text", "MIND HACKS").upper().split()
lines = [" ".join(words[i:i+2]) for i in range(0, len(words), 2)][:3]
for idx_l, line in enumerate(lines):
    y_line = 170 + idx_l * 150
    color = (0, 230, 255) if idx_l == len(lines) - 1 else (255, 255, 255)
    draw.text((75, y_line), line, fill=color, font=font_thumb, anchor="lm")

comp.save("thumbnail.jpg", quality=95)

creds = Credentials.from_authorized_user_info(json.loads(os.environ["YOUTUBE_TOKEN"]))
youtube = build("youtube", "v3", credentials=creds)

ch_info = youtube.channels().list(part="snippet", mine=True).execute()
print("Uploading to Channel:", next(iter(ch_info.get("items", [{}]))).get("snippet", {}).get("title", "NeuroVibe"))

vid_res = youtube.videos().insert(
    part="snippet,status",
    body={
        "snippet": {
            "title": pkg.get("title", "Psychology Secrets")[:95],
            "description": pkg.get("description", ""),
            "tags": pkg.get("tags", []),
            "categoryId": "27"
        },
        "status": {"privacyStatus": "public"}
    },
    media_body=MediaFileUpload("youtube_ready_video.mp4", chunksize=-1, resumable=True)
).execute()

vid_id = vid_res.get("id")
youtube.captions().insert(
    part="snippet",
    body={"snippet": {"videoId": vid_id, "language": "en", "name": "English", "isDraft": False}},
    media_body=MediaFileUpload("captions.srt", mimetype="application/octet-stream")
).execute()

try:
    youtube.thumbnails().set(videoId=vid_id, media_body=MediaFileUpload("thumbnail.jpg")).execute()
except Exception as e:
    print("Thumbnail note:", e)

print("PUBLISHED NEUROVIBE ANIMATED VIDEO:", vid_id)
