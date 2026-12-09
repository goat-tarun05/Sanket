"""Runtime settings, read from environment variables only."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
PROMPTS_DIR = BASE_DIR / "prompts"
STATIC_DIR = BASE_DIR / "static"
SAMPLES_DIR = BASE_DIR / "samples"

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash")
GEMINI_FALLBACK_MODEL = os.environ.get("GEMINI_FALLBACK_MODEL", "gemini-3.1-flash-lite")
# "low" keeps latency around 10 s per call; set "" to use the model's default thinking.
GEMINI_THINKING_LEVEL = os.environ.get("GEMINI_THINKING_LEVEL", "low")
GEMINI_TIMEOUT_S = float(os.environ.get("GEMINI_TIMEOUT_S", "40"))

MAX_IMAGES = 4
MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_AUDIO_BYTES = 10 * 1024 * 1024
MAX_TEXT_CHARS = 4000
MAX_REQUEST_BYTES = 45 * 1024 * 1024
RATE_LIMIT_PER_MIN = int(os.environ.get("RATE_LIMIT_PER_MIN", "20"))
# Header that the edge proxy sets to the real visitor address, overwriting any value the client sent
# (Cloudflare: "cf-connecting-ip"). Empty: use the TCP peer. X-Forwarded-For is never trusted.
CLIENT_IP_HEADER = os.environ.get("CLIENT_IP_HEADER", "").strip().lower()

LOW_CONFIDENCE = 0.7
