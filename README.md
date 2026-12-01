# Stream & Save Video Player

Streams a large local video file in chunks while simultaneously playing it in the browser and saving the exact streamed bytes to disk.

## 1. Prepare Your Video (Fragmented MP4)
Repackage your MP4 without re-encoding so browser MSE can play chunks immediately:
```bash
ffmpeg -i movie.mp4 -c copy -movflags frag_keyframe+empty_moov+default_base_moof streamable.mp4
```
Place `streamable.mp4` in this folder.

## 2. Install Dependencies
```bash
pip install -r requirements.txt
```

## 3. Run the Server
```bash
uvicorn server:app --host 0.0.0.0 --port 8000
```

## 4. Open or Share
- **Local:** Open `http://localhost:8000` in Chrome, Edge, or Brave.
- **Remote:** Expose port `8000` over HTTPS using `ngrok http 8000` or `cloudflared tunnel --url http://localhost:8000`.
