"""Loopback-only synthetic demo ASR worker, run from the GigaAM Python environment.

The backend sends bounded, mono PCM16LE at 16 kHz. Audio is not saved to disk.
Only one inference executes at a time. Reset stream state for every utterance.
"""
import argparse
import json
from http.server import BaseHTTPRequestHandler, HTTPServer

MAX_PCM_BYTES = 16000 * 2 * 10


def decode_pcm(stream, pcm: bytes) -> str:
    import numpy as np
    import torch

    if not pcm or len(pcm) > MAX_PCM_BYTES or len(pcm) % 2:
        raise ValueError("Invalid PCM length")
    audio = torch.from_numpy(np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768)
    stream.reset_state()
    pieces = []
    try:
        for packet in audio.split(3200):
            pieces.append(stream.transcribe_partial(packet)["e2e"].text)
        pieces.append(stream.flush()["e2e"].text)
        return "".join(pieces).strip()
    finally:
        stream.reset_state()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--future-context-ms", type=int, choices=(160, 320, 640), default=160)
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535 or not 1 <= args.threads <= 32:
        parser.error("Invalid port or thread count")

    import gigaam
    import torch

    torch.set_num_threads(args.threads)
    stream = gigaam.load_model("v4_rnnt", streaming=True,
                               future_context_ms=args.future_context_ms, device="cpu")
    decode_pcm(stream, bytes(16000 * 2))  # Verify model before announcing readiness.

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(15)

        def log_message(self, format, *args):
            pass  # Do not log audio or transcripts.

        def reply(self, status, payload):
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/health":
                self.reply(200, {"status": "ok", "model": "v4_rnnt"})
            else:
                self.reply(404, {"error": "not_found"})

        def do_POST(self):
            if self.path != "/transcribe":
                self.reply(404, {"error": "not_found"})
                return
            if self.headers.get("Origin") or self.headers.get("Content-Type") != "application/octet-stream":
                self.reply(415, {"error": "unsupported_request"})
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= MAX_PCM_BYTES or size % 2:
                    raise ValueError
                pcm = self.rfile.read(size)
                if len(pcm) != size:
                    raise ValueError
            except (ValueError, OSError):
                self.reply(400, {"error": "invalid_pcm"})
                return
            try:
                text = decode_pcm(stream, pcm)
                if len(text) > 4000:
                    raise ValueError
            except Exception:
                self.reply(503, {"error": "inference_failed"})
                return
            self.reply(200, {"text": text})

    with HTTPServer(("127.0.0.1", args.port), Handler) as server:
        print(f"GigaAM v4 RNNT ready on http://127.0.0.1:{args.port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
