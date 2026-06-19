# ClipForge — MVP Setup Guide

This is a real, working version of the pipeline from your pitch deck:
YouTube URL → download → Whisper transcript → highlight scoring →
vertical clips with burned-in captions.

## 0. Prerequisites

You said you already have Python 3.9+ and Node installed — good, Node isn't
even needed here (the frontend is a plain HTML file).

You ALSO need **FFmpeg** installed and on your PATH, since it does the actual
video cutting/cropping/caption-burning.

- **Mac**: `brew install ffmpeg`
- **Windows**: `choco install ffmpeg` (or download from ffmpeg.org and add to PATH)
- **Linux**: `sudo apt install ffmpeg`

Check it worked: `ffmpeg -version`

## 1. Install Python dependencies

From the `clipforge/` folder:

```bash
pip install -r requirements.txt
```

This installs:
- `yt-dlp` — downloads the YouTube video
- `openai-whisper` — transcription (downloads its model the first time you run it, ~150MB for "base")
- `flask` + `flask-cors` — the API server
- `ffmpeg-python` — not strictly required by current code but handy if you extend it

**Note:** The first time Whisper runs, it downloads the model weights. Do this
BEFORE your pitch, not during it:

```bash
python -c "import whisper; whisper.load_model('base')"
```

## 2. Run the backend

```bash
python app.py
```

You should see Flask start on `http://localhost:5000`. Leave this running.

## 3. Open the frontend

Just open `frontend.html` directly in your browser (double-click it, or
right-click → Open With → your browser). No server needed for the frontend.

## 4. Demo it

1. Pick a short YouTube video (under 5 minutes — you already planned for this).
2. Paste the URL into the input box.
3. Click "Generate Clips."
4. Wait ~1-3 minutes (downloading + transcribing is the slow part).
5. You'll get back 3 vertical, captioned clips you can preview and download.

## Timing tip for the pitch

Processing takes a couple of minutes. **Don't run it live and wait silently
on stage.** Instead:

- Run it once BEFORE your pitch on your demo video, and have the output clips
  already sitting in the `clips/` folder.
- During the pitch, you can either:
  - Show the pre-generated clips immediately (safe option), AND
  - Kick off a live run at the START of your pitch talking through the slides,
    so by the time you reach the demo section it's already finished (impressive option).

## What's simplified vs. the full vision (be upfront about this if asked)

- **Highlight scoring** is a lightweight keyword/punctuation heuristic, not a
  trained sentiment model. It's a clearly explainable placeholder for the
  "NLP sentiment analysis" mentioned in your deck — totally fine to say
  "this is our v1 scoring heuristic, the roadmap is a fine-tuned model."
- **No auto-posting/scheduling** — that's future roadmap (slide 6), not MVP.
- **Whisper "base" model** — fast enough for a demo; "small" or "medium" are
  more accurate but slower. Don't switch sizes right before pitching.

## If something breaks during setup

- `ffmpeg: command not found` → FFmpeg isn't installed or isn't on PATH.
- `yt-dlp` download fails → YouTube sometimes rate-limits; try a different
  video or wait a minute and retry.
- CORS errors in browser console → make sure `app.py` is actually running
  and `API_BASE` in `frontend.html` matches its address.
- Whisper very slow → you're likely running CPU-only without a GPU; this is
  expected, "base" model on a short clip should still take well under a
  couple of minutes on a normal laptop.
