vid_id = vid_res.get("id")
cap_snippet = dict(videoId=vid_id, language="en", name="English", isDraft=False)
cap_body = dict(snippet=cap_snippet)
cap_media = MediaFileUpload("captions.srt", mimetype="application/octet-stream")
youtube.captions().insert(part="snippet", body=cap_body, media_body=cap_media).execute()

try:
    thumb_media = MediaFileUpload("thumbnail.jpg")
    youtube.thumbnails().set(videoId=vid_id, media_body=thumb_media).execute()
    print("Custom AI Scene Thumbnail uploaded!")
except Exception as e:
    print("Thumbnail note:", e)

print("PUBLISHED CUSTOM AI ANIMATED VIDEO:", vid_id)
