import os, json, asyncio, requests, edge_tts
import numpy as np
from scipy.io.wavfile import write as write_wav
from PIL import Image, ImageDraw, ImageFont, ImageEnhance
Image.ANTIALIAS = Image.LANCZOS

from google import genai
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from moviepy.editor import (
    VideoFileClip, ImageClip, AudioFileClip,
    CompositeVideoClip, CompositeAudioClip, concatenate_videoclips
)

GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]
PIXABAY_API_KEY = os.environ["PIXABAY_API_KEY"]
VOICE = "en-US-AndrewNeural"

past_topics = open("history.txt", encoding="utf-8").read() if os.path.exists("history.txt") else ""

client = genai.Client(api_key=GEMINI_API_KEY)
prompt = f"""You write viral, mind-blowing scripts for NeuroVibe, a global Psychology & Human Behavior YouTube channel (US/UK/Canada/Australia audience).
Invent ONE brand-new, high-CTR psychology or human behavior video topic (never repeat: {past_topics[-1500:]}).
Return ONLY valid JSON with these exact keys:
- "title": viral CTR title under 58 characters
- "thumb_text": punchy 3 to 4 word thumbnail hook in ALL CAPS (e.g. "7 DARK PSYCHOLOGY TRICKS")
- "description": SEO-rich English YouTube description with psychological insights and call to action
- "tags": list of 10 global psychology & self-improvement SEO tags
- "keywords": list of 8 simple 2-word stock animation/video search terms (e.g. "brain network", "abstract neon", "chess strategy", "hourglass time", "mind galaxy", "shadow silhouette", "neural connections", "clock gears")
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

# Pull Real HD Animated Motion Clips from Pixabay (Guaranteed Vivid Motion!)
clips, total_vid_time, clip_count = [], 0, 0
base_vid_api = "/".join(["https:/", "pixabay.com", "api", "videos"]) + "/"
search_terms = pkg.get("keywords", []) + ["brain animation", "abstract network", "universe stars", "clock time"]

for kw in search_terms:
    if total_vid_time >= target_duration:
        break
    res = requests.get(base_vid_api, params={"key": PIXABAY_API_KEY, "q": kw, "per_page": 4}).json()
    for v in res.get("hits", []):
        if total_vid_time >= target_duration:
            break
        vids = v.get("videos", {})
        vid_url = vids.get("medium", {}).get("url") or vids.get("small", {}).get("url")
        if not vid_url:
            continue
        fname = f"clip_{clip_count}.mp4"
        with open(fname, "wb") as f:
            f.write(requests.get(vid_url).content)
        clip = VideoFileClip(fname).resize((1280, 720)).without_audio()
        clips.append(clip)
        total_vid_time += clip.duration
        clip_count += 1

print(f"Downloaded {clip_count} HD motion clips ({total_vid_time:.1f}s total)!")
base_video = concatenate_videoclips(clips, method="compose").subclip(0, target_duration)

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
            cap_img = Image.new("RGBA", (1280, 115), (0, 0, 0, 195))
            d = ImageDraw.Draw(cap_img)
            d.text((640, 57), text[:66], fill=(255, 230, 60, 255), font=font_sub, anchor="mm")
            cap_path = f"sub_{idx}.png"
            cap_img.save(cap_path)
            sub_clips.append(ImageClip(cap_path).set_start(start_s).set_duration(end_s - start_s).set_position(("center", 580)))

final_video = CompositeVideoClip(sub_clips).set_audio(final_audio)
final_video.write_videofile("youtube_ready_video.mp4", fps=24, codec="libx264", audio_codec="aac")

# High-Contrast Vibrant Psychology Thumbnail (1280x720)
thumb_bg = Image.new("RGB", (1280, 720), color=(15, 25, 55))
pix_img_api = "/".join(["https:/", "pixabay.com", "api"]) + "/"
for t_kw in ["brain glowing neon", "human mind universe", "chess dark strategy"]:
    img_res = requests.get(
        pix_img_api,
        params={"key": PIXABAY_API_KEY, "q": t_kw, "image_type": "illustration", "orientation": "horizontal"}
    ).json()
    hits = img_res.get("hits", [])
    if hits:
        img_url = next(iter(hits)).get("largeImageURL")
        with open("thumb_raw.jpg", "wb") as f:
            f.write(requests.get(img_url).content)
        thumb_bg = Image.open("thumb_raw.jpg").convert("RGB").resize((1280, 720))
        print("Downloaded vibrant thumbnail art for:", t_kw)
        break

thumb_bg = ImageEnhance.Contrast(thumb_bg).enhance(1.3)
thumb_bg = ImageEnhance.Color(thumb_bg).enhance(1.25)

grad = Image.new("RGBA", (1280, 720), (0, 0, 0, 0))
g_draw = ImageDraw.Draw(grad)
for x in range(1280):
    alpha = int(max(30, 220 - (x / 1280.0) * 190))
    g_draw.line([(x, 0), (x, 720)], fill=(5, 10, 25, alpha))

comp = Image.alpha_composite(thumb_bg.convert("RGBA"), grad).convert("RGB")
draw = ImageDraw.Draw(comp)
draw.rectangle((0, 0, 22, 720), fill=(0, 220, 255))

font_thumb = ImageFont.load_default(size=92)
words = pkg.get("thumb_text", "BRAIN HACKS").upper().split()
lines = [" ".join(words[i:i+2]) for i in range(0, len(words), 2)][:3]
for idx_l, line in enumerate(lines):
    y_line = 165 + idx_l * 155
    if idx_l == len(lines) - 1:
        bbox = draw.textbbox((75, y_line), line, font=font_thumb, anchor="lm")
        draw.rounded_rectangle((bbox - 18, bbox - 14, bbox + 22, bbox + 18), radius=14, fill=(0, 170, 230))
        color = (255, 255, 255)
    else:
        color = (255, 230, 60) if idx_l == 1 else (255, 255, 255)
    draw.text((75, y_line), line, fill=color, font=font_thumb, anchor="lm", stroke_width=4, stroke_fill=(0, 0, 0))

comp.save("thumbnail.jpg", quality=95)

creds = Credentials.from_authorized_user_info(json.loads(os.environ["YOUTUBE_TOKEN"]))
youtube = build("youtube", "v3", credentials=creds)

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
    print("Thumbnail uploaded successfully!")
except Exception as e:
    print("Thumbnail upload error (verify phone at ://youtube.com):", e)

print("PUBLISHED NEUROVIBE VIDEO:", vid_id)
