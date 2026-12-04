"""Network audio source for Vinyl Listener (Icecast / HTTP stream).

A single long-running ffmpeg process decodes the stream to raw PCM and keeps
the most recent seconds in a ring buffer. Volume checks, calibration and
fingerprint samples are all read from that buffer, so the stream is opened
once instead of being reconnected for every measurement.
"""
import os
import threading
import time
import wave
import urllib.request
from array import array
from urllib.parse import urlparse

SAMPLE_RATE = 44100
CHANNELS = 2
BYTES_PER_FRAME = 2 * CHANNELS  # s16le
BYTES_PER_SECOND = SAMPLE_RATE * BYTES_PER_FRAME


def resolve_stream_url(url, log=print):
    """Turns a playlist URL (.m3u / .pls) into the actual stream URL.

    Icecast serves /mount.m3u next to /mount, so if the playlist cannot be
    read we fall back to the URL without the playlist extension.
    """
    path = urlparse(url).path.lower()
    if not path.endswith((".m3u", ".pls")):
        return url
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            text = r.read(65536).decode("utf-8", errors="ignore")
        for line in text.splitlines():
            line = line.strip()
            if line.lower().startswith("file") and "=" in line:
                line = line.split("=", 1)[1].strip()
            if line.startswith(("http://", "https://")):
                return line
    except Exception as e:
        log(f"⚠️ Could not read playlist {url}: {e}")
    return url.rsplit(".", 1)[0]


class StreamReader:
    def __init__(self, url, buffer_seconds=40, log=print, realtime=False):
        self.url = url
        self.log = log
        self.realtime = realtime  # only used for testing with local files
        self.max_bytes = int(buffer_seconds * BYTES_PER_SECOND)
        self._buf = bytearray()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._proc = None
        self.total_bytes = 0
        self.last_data_time = 0.0
        self.resolved_url = url
        self._thread = threading.Thread(target=self._run, daemon=True)

    # --- lifecycle -------------------------------------------------------
    def start(self):
        self._thread.start()
        return self

    def stop(self):
        self._stop.set()
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()

    def _run(self):
        import subprocess
        backoff = 2
        while not self._stop.is_set():
            self.resolved_url = resolve_stream_url(self.url, self.log)
            cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin"]
            if self.resolved_url.startswith(("http://", "https://")):
                cmd += ["-reconnect", "1", "-reconnect_streamed", "1",
                        "-reconnect_delay_max", "10", "-rw_timeout", "15000000"]
            if self.realtime:
                cmd += ["-re"]
            cmd += ["-i", self.resolved_url, "-vn", "-f", "s16le",
                    "-acodec", "pcm_s16le", "-ac", str(CHANNELS),
                    "-ar", str(SAMPLE_RATE), "pipe:1"]
            self.log(f"📡 Connecting to stream {self.resolved_url}")
            try:
                self._proc = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                                              stderr=subprocess.PIPE)
            except Exception as e:
                self.log(f"⚠️ Could not start ffmpeg: {e}")
                time.sleep(backoff)
                continue

            fd = self._proc.stdout.fileno()
            got_data = False
            while not self._stop.is_set():
                chunk = os.read(fd, 65536)
                if not chunk:
                    break
                got_data = True
                with self._lock:
                    self._buf += chunk
                    overflow = len(self._buf) - self.max_bytes
                    if overflow > 0:
                        # keep frame alignment
                        overflow += (-overflow) % BYTES_PER_FRAME
                        del self._buf[:overflow]
                    self.total_bytes += len(chunk)
                    self.last_data_time = time.time()

            err = b""
            try:
                self._proc.kill()
                err = self._proc.stderr.read() or b""
            except Exception:
                pass
            if self._stop.is_set():
                break
            msg = err.decode(errors="ignore").strip().splitlines()
            self.log(f"⚠️ Stream ended{': ' + msg[-1] if msg else ''}. Reconnecting in {backoff}s...")
            time.sleep(backoff)
            backoff = 2 if got_data else min(backoff * 2, 60)

    # --- reading ---------------------------------------------------------
    def is_receiving(self, max_age=5.0):
        return self.last_data_time > 0 and (time.time() - self.last_data_time) < max_age

    def latest(self, seconds):
        n = int(seconds * BYTES_PER_SECOND)
        n -= n % BYTES_PER_FRAME
        with self._lock:
            return bytes(self._buf[-n:]) if n else b""

    def wait_for_new_audio(self, seconds, timeout=None):
        """Blocks until `seconds` of audio arrived after this call."""
        need = int(seconds * BYTES_PER_SECOND)
        start = self.total_bytes
        deadline = time.time() + (timeout if timeout is not None else seconds + 15)
        while self.total_bytes - start < need:
            if time.time() > deadline or self._stop.is_set():
                return False
            time.sleep(0.05)
        return True

    def capture_raw(self, seconds):
        if not self.wait_for_new_audio(seconds):
            return b""
        return self.latest(seconds)

    def capture_wav(self, path, seconds):
        data = self.capture_raw(seconds)
        if not data:
            return False
        with wave.open(path, "wb") as w:
            w.setnchannels(CHANNELS)
            w.setsampwidth(2)
            w.setframerate(SAMPLE_RATE)
            w.writeframes(data)
        return True


def rms_of(data):
    """RMS of raw s16le PCM (0-32768 scale)."""
    samples = array("h")
    samples.frombytes(data[: len(data) - len(data) % 2])
    if not samples:
        return 0.0
    return (sum(x * x for x in samples) / len(samples)) ** 0.5


def level_rms(data, block_seconds=0.05):
    """Click-robust level: median RMS of short blocks. A click or pop only
    lifts one 50 ms block, so it barely changes the result."""
    block = int(block_seconds * BYTES_PER_SECOND)
    block -= block % BYTES_PER_FRAME
    if block <= 0 or len(data) < block:
        return rms_of(data)
    values = sorted(rms_of(data[i:i + block]) for i in range(0, len(data) - block + 1, block))
    return values[len(values) // 2]
