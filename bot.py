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

past_topics = open("history.txt", encoding="utf-8").read() if os.path.exists("history.txt") else ""

client = genai.Client(api_key=GEMINI_API_KEY)
prompt = f"""You write viral, high-retention scripts for NeuroVibe, a global 3D Animated Psychology & Human Behavior YouTube channel.
Invent ONE brand-new, fascinating psychology or human behavior video topic (never repeat: {past_topics[-1500:]}).
Return ONLY valid JSON with these exact keys:
- "title": viral CTR title under 58 characters
- "thumb_text": punchy 3 to 4 word thumbnail hook in ALL CAPS (e.g. "7 DARK PSYCHOLOGY TRICKS")
- "description": SEO-rich English YouTube description with psychological insights and call to action
- "tags": list of 10 global psychology & self-improvement SEO tags
- "scenes": list of 12 vivid, specific 3D stylized illustration prompts matching each part of the script in exact chronological order (each prompt must describe a rich symbolic scene in 3D Pixar/Kurzgesagt style with dramatic lighting, zero text in the image)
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

# Generate Custom AI Scene Illustrations via Google Imagen 3 (Using GEMINI_API_KEY)
def generate_scene_image(scene_text, out_file, idx):
    full_prompt = f"{scene_text}, 3d stylized animation art, Pixar and Kurzgesagt inspired lighting, rich colors, cinematic 16:9 composition, no text, no letters, no watermark"
    try:
        res = client.models.generate_images(
            model="imagen-3.0-generate-002",
            prompt=full_prompt,
            config=types.GenerateImagesConfig(number_of_images=1, aspect_ratio="16:9")
        )
        img_bytes = next(iter(res.generated_images)).image.image_bytes
        Image.open(io.BytesIO(img_bytes)).convert("RGB").resize((1280, 720)).save(out_file)
        print(f"Generated custom AI art for scene {idx + 1}")
        return True
    except Exception as e:
        print(f"Imagen note on scene {idx + 1}:", e)
        return False

scenes = pkg.get("scenes", ["glowing 3d human brain neural network in dark space"] * 12)
scene_duration = target_duration / len(scenes)
animated_clips = []

for i, scene_prompt in enumerate(scenes):
    fname = f"scene_{i}.jpg"
    ok = generate_scene_image(scene_prompt, fname, i)
    if not ok and PIXABAY_API_KEY:
        try:
            pix_api = "/".join(["https:/", "pixabay.com", "api"]) + "/"
            r = requests.get(pix_api, params=dict(key=PIXABAY_API_KEY, q="brain psychology abstract", image_type="illustration", orientation="horizontal", per_page=15)).json()
            hits = r.get("hits", [])
            if hits:
                chosen_hit = hits[i % len(hits)]
                with open(fname, "wb") as f:
                    f.write(requests.get(chosen_hit.get("largeImageURL")).content)
                Image.open(fname).convert("RGB").resize((1280, 720)).save(fname)
                ok = True
        except Exception:
            pass
    if not ok:
        Image.new("RGB", (1280, 720), (18, 28, 58)).save(fname)

    # Smooth Ken Burns Zoom-In Animation on Every Custom AI Scene
    clip = (
        ImageClip(fname)
        .set_duration(scene_duration)
        .resize(lambda t: 1.0 + 0.06 * (t / scene_duration))
        .set_position(("center", "center"))
    )
    animated_clips.append(clip)

base_video = concatenate_videoclips(animated_clips, method="compose").subclip(0, target_duration)

# Burn High-Contrast, Bold Yellow Subtitles Directly Onto Every Frame
def srt_time_to_sec(t):
    h, m, s_ms = t.split(":")
    s, ms = s_ms.split(",")
    return int(h)*3600 + int(m)*60 + int(s) + int(ms)/1000.0

with open("captions.srt", "r", encoding="utf-8") as f:
    blocks = f.read().strip().split("\n\n")

sub_clips = [base_video]
font_sub = ImageFont.load_default(size=46)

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
            cap_img = Image.new("RGBA", (1280, 125), (0, 0, 0, 210))
            d = ImageDraw.Draw(cap_img)
            d.text(
                (640, 62),
                text.upper()[:58],
                fill=(255, 230, 50, 255),
                font=font_sub,
                anchor="mm",
                stroke_width=3,
                stroke_fill=(0, 0, 0, 255)
            )
            cap_path = f"sub_{idx}.png"
            cap_img.save(cap_path)
            sub_clips.append(ImageClip(cap_path).set_start(start_s).set_duration(end_s - start_s).set_position(("center", 570)))

final_video = CompositeVideoClip(sub_clips).set_audio(final_audio)
final_video.write_videofile("youtube_ready_video.mp4", fps=24, codec="libx264", audio_codec="aac")

# Create Custom Thumbnail Using Scene 1's Bespoke AI Art
thumb_bg = Image.open("scene_0.jpg").convert("RGB").resize((1280, 720))
thumb_bg = ImageEnhance.Contrast(thumb_bg).enhance(1.3)
thumb_bg = ImageEnhance.Color(thumb_bg).enhance(1.25)

grad = Image.new("RGBA", (1280, 720), (0, 0, 0, 0))
g_draw = ImageDraw.Draw(grad)
for x in range(1280):
    alpha = int(max(30, 225 - (x / 1280.0) * 195))
    g_draw.line([(x, 0), (x, 720)], fill=(5, 10, 25, alpha))

comp = Image.alpha_composite(thumb_bg.convert("RGBA"), grad).convert("RGB")
draw = ImageDraw.Draw(comp)
draw.rectangle((0, 0, 22, 720), fill=(0, 220, 255))

font_thumb = ImageFont.load_default(size=92)
words = pkg.get("thumb_text", "MIND HACKS").upper().split()
lines = [" ".join(words[i:i+2]) for i in range(0, len(words), 2)][:3]
for idx_l, line in enumerate(lines):
    y_line = 165 + idx_l * 155
    if idx_l == len(lines) - 1:
        x1, y1, x2, y2 = draw.textbbox((75, y_line), line, font=font_thumb, anchor="lm")
        draw.rounded_rectangle((x1 - 18, y1 - 14, x2 + 22, y2 + 18), radius=14, fill=(0, 170, 230))
        color = (255, 255, 255)
    else:
        color = (255, 230, 60) if idx_l == 1 else (255, 255, 255)
    draw.text((75, y_line), line, fill=color, font=font_thumb, anchor="lm", stroke_width=4, stroke_fill=(0, 0, 0))

comp.save("thumbnail.jpg", quality=95)

creds = Credentials.from_authorized_user_info(json.loads(os.environ["YOUTUBE_TOKEN"]))
youtube = build("youtube", "v3", credentials=creds)

snippet_data = dict(
    title=pkg.get("title", "Psychology Secrets")[:95],
    description=pkg.get("description", ""),
    tags=pkg.get("tags", []),
    categoryId="27"
)
status_data = dict(privacyStatus="public")
vid_res = youtube.videos().insert(
    part="snippet,status",
    body=dict(snippet=snippet_data, status=status_data),
    media_body=MediaFileUpload("youtube_ready_video.mp4", chunksize=-1, resumable=True)
).execute()

vid_id = vid_res.get("id")
cap_snippet = dict(videoId=vid_id, language="en", name="English", isDraft=False)
youtube.captions().insert(
