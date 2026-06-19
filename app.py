"""
ClipForge backend API.
POST /process { "url": "<youtube url>" } -> kicks off the pipeline synchronously
                                              and returns clip metadata.
GET  /clips/<filename>                    -> serves a generated clip file.

Run with: python app.py
Then open frontend/index.html in your browser (or serve it statically).
"""

import uuid
import traceback
from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS

from pipeline import run_pipeline, CLIPS_DIR

app = Flask(__name__)
CORS(app)  # allow the frontend (different origin/file) to call this API


@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "ok"})


@app.route("/process", methods=["POST"])
def process():
    data = request.get_json(force=True)
    youtube_url = (data or {}).get("url", "").strip()

    if not youtube_url:
        return jsonify({"error": "Missing 'url' in request body"}), 400

    job_id = uuid.uuid4().hex[:8]

    try:
        clips = run_pipeline(youtube_url, job_id)
        return jsonify({"job_id": job_id, "clips": clips})
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": str(e)}), 500


@app.route("/clips/<filename>", methods=["GET"])
def get_clip(filename):
    return send_from_directory(CLIPS_DIR, filename)


if __name__ == "__main__":
    # Threaded so the health check / static clip serving doesn't block
    # while a video is processing (note: still synchronous per request).
    app.run(host="0.0.0.0", port=5000, debug=True, threaded=True)
