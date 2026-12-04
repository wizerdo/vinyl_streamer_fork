import os
import sys
import time
import json
import struct
import subprocess
import hmac
import hashlib
import base64
import requests
import signal
import paho.mqtt.client as mqtt
import asyncio
from urllib.parse import urlparse
from shazamio import Shazam
import pylast
from stream_source import StreamReader, sample_levels

# Load config from Home Assistant options
with open('/data/options.json') as f:
    config = json.load(f)

# --- CONFIGURATION ---
MQTT_HOST = config.get('mqtt_host')
MQTT_PORT = int(config.get('mqtt_port', 1883))

# Audio source: "stream" (Icecast/HTTP URL) or "local" (sound card via PulseAudio)
AUDIO_SOURCE = (config.get('audio_source') or 'stream').strip().lower()
STREAM_URL = (config.get('stream_url') or '').strip()
IDLE_TIMEOUT = config.get('idle_timeout_seconds', 300)
ICECAST_ADMIN_USER = (config.get('icecast_admin_user') or 'admin').strip()
ICECAST_ADMIN_PASSWORD = config.get('icecast_admin_password') or ''
MQTT_USER = config.get('mqtt_user')
MQTT_PASSWORD = config.get('mqtt_password')

ACR_KEY = config.get('acr_access_key')
ACR_SECRET = config.get('acr_access_secret')
ACR_HOST = "identify-eu-west-1.acrcloud.com"

TURNTABLE_ENTITY = (config.get('turntable_entity') or '').strip()
REQUIRED_SILENCE_SEC = config.get('silence_gap_seconds', 2)
IDLE_IMAGE = config.get('idle_image_url', '')

# New Features Configuration
AUTO_CALIBRATE = config.get('auto_calibrate', True)
MANUAL_THRESHOLD = config.get('manual_threshold', 500)
NEEDLE_DROP_FLOOR = config.get('needle_drop_floor', 300)
LASTFM_ENABLED = config.get('lastfm_enabled', False)
LASTFM_KEY = config.get('lastfm_api_key')
MAX_RETRIES = config.get('max_retries', 3)
SAMPLE_DELAY = config.get('sample_delay_seconds', 5)
DEBUG_MODE = config.get('debug_mode', False)

SPEED_CORRECTION = config.get('speed_correction', 1.0)
SPEED_SEARCH = config.get('speed_search', False)
AUDD_TOKEN = config.get('audd_api_token', '')

# Initialize global threshold
global_volume_threshold = MANUAL_THRESHOLD

stream = None
if AUDIO_SOURCE == 'stream':
    if not STREAM_URL:
        print("❌ audio_source is 'stream' but stream_url is empty. Set it in the configuration tab.")
        sys.exit(1)
    if (urlparse(STREAM_URL).hostname or '').endswith('.local'):
        print("⚠️ The stream URL uses a .local hostname. Containers often cannot resolve these; use an IP address if the stream does not connect.")
    stream = StreamReader(STREAM_URL).start()

def get_volume():
    """Peak level of the most recent audio, from the stream or the sound card."""
    if stream:
        return stream.peak(0.3)
    return get_local_volume()

def record_raw(seconds):
    if stream:
        return stream.capture_raw(seconds)
    process = subprocess.run(
        ["arecord", "-D", "pulse", "-d", str(seconds), "-f", "S16_LE", "-r", "16000", "-t", "raw"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return process.stdout if process.returncode == 0 else b""

def record_sample(path, seconds):
    if stream:
        return stream.capture_wav(path, seconds)
    process = subprocess.run(["arecord", "-D", "pulse", "-d", str(seconds), "-f", "cd", path],
                             stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    return process.returncode == 0

def get_local_volume():
    process = subprocess.run([
        "arecord", "-D", "pulse", "-d", "1", "-f", "S16_LE", "-r", "16000", "-t", "raw"
    ], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    
    if process.returncode != 0:
        return 0
        
    data = process.stdout
    if not data:
        return 0
        
    count = len(data) // 2
    shorts = struct.unpack(f"{count}h", data)
    return max(abs(x) for x in shorts) if shorts else 0

def calibrate_noise_floor():
    """Samples the lead-in groove right after the needle drops to set the threshold."""
    print("🎧 Needle drop detected. Calibrating noise floor...")
    data = record_raw(1.5 if stream else 2)
    if not data:
        return global_volume_threshold
    levels = sorted(sample_levels(data))
    floor = levels[int(len(levels) * 0.95)] if levels else 0
    new_threshold = max(300, int(floor * 2.5))
    if new_threshold > 6000:
        # Music instead of lead-in groove was sampled; don't lock ourselves out.
        print(f"⚠️ Calibration heard loud audio (floor {int(floor)}). Capping threshold at 6000.")
        new_threshold = 6000
    print(f"✅ Calibration complete! Noise floor: {int(floor)}. Threshold locked at: {new_threshold}")
    return new_threshold

# 1. DEFINE MQTT MESSAGE CALLBACK FIRST
def on_message(client, userdata, msg):
    global global_volume_threshold
    
    if msg.topic == "home/vinyl/command/calibrate":
        print("👆 Manual calibration triggered via Home Assistant!")
        global_volume_threshold = calibrate_noise_floor()

# 2. INITIALIZE CLIENTS
client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
client.username_pw_set(MQTT_USER, MQTT_PASSWORD)
client.on_message = on_message
client.connect(MQTT_HOST, MQTT_PORT, 60)
client.subscribe("home/vinyl/command/calibrate")
client.loop_start()
shazam = Shazam()

def setup_mqtt_discovery():
    """Publishes device and sensor configurations to Home Assistant via MQTT Auto-Discovery."""
    print("Publishing MQTT Auto-Discovery configuration...")
    device_info = {
        "identifiers": ["vinyl_listener_addon"],
        "name": "Vinyl Listener",
        "manufacturer": "Thrasher2020",
        "model": "Hybrid Audio Scrobbler"
    }

    sensors = {
        "artist": {"name": "Vinyl Artist", "icon": "mdi:account-music", "template": "{{ value_json.artist }}"},
        "title": {"name": "Vinyl Title", "icon": "mdi:music-circle", "template": "{{ value_json.title }}"},
        "album": {"name": "Vinyl Album", "icon": "mdi:album", "template": "{{ value_json.album | default('') }}"},
        "album_art": {"name": "Vinyl Album Art", "icon": "mdi:image-album", "template": "{{ value_json.album_art }}"}
    }

    for sensor, details in sensors.items():
        payload = {
            "name": details["name"],
            "unique_id": f"vinyl_listener_{sensor}",
            "state_topic": "home/vinyl/now_playing",
            "value_template": details["template"],
            "icon": details["icon"],
            "device": device_info
        }
        client.publish(f"homeassistant/sensor/vinyl_listener/{sensor}/config", json.dumps(payload), retain=True)
     
    button_payload = {
        "name": "Calibrate Noise Floor",
        "unique_id": "vinyl_listener_calibrate_btn",
        "command_topic": "home/vinyl/command/calibrate",
        "icon": "mdi:tune",
        "device": device_info
    }
    client.publish("homeassistant/button/vinyl_listener/calibrate/config", json.dumps(button_payload), retain=True)

setup_mqtt_discovery()

def is_turntable_on():
    """Without a turntable entity, a stream that is delivering audio counts as 'on'."""
    if not TURNTABLE_ENTITY:
        return stream.is_receiving() if stream else True
    if stream and not stream.is_receiving():
        return False
    token = os.environ.get("SUPERVISOR_TOKEN", "").strip()
    if not token:
        return False
        
    url = f"http://supervisor/core/api/states/{TURNTABLE_ENTITY}"
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json", "Host": "supervisor"}
    
    try:
        response = requests.get(url, headers=headers, timeout=5)
        if response.status_code == 200:
            return response.json().get("state") in ("on", "playing")
    except Exception:
        pass
    return False

def update_stream_title(text):
    """Writes 'Artist - Title' into the Icecast stream metadata, so Sonos and
    other players show it. Only runs when an Icecast admin password is set."""
    if not (stream and ICECAST_ADMIN_PASSWORD):
        return
    u = urlparse(stream.resolved_url)
    base = f"{u.scheme}://{u.netloc.split('@')[-1]}"
    try:
        r = requests.get(f"{base}/admin/metadata",
                         params={"mount": u.path or "/", "mode": "updinfo", "song": text, "charset": "UTF-8"},
                         auth=(ICECAST_ADMIN_USER, ICECAST_ADMIN_PASSWORD), timeout=5)
        if r.status_code != 200:
            print(f"⚠️ Icecast metadata update failed: HTTP {r.status_code}")
    except Exception as e:
        print(f"⚠️ Icecast metadata update failed: {e}")

def publish_now_playing(payload):
    client.publish("home/vinyl/now_playing", json.dumps(payload), retain=True)
    if payload.get("artist") and payload.get("title"):
        update_stream_title(f"{payload['artist']} - {payload['title']}")

def scrobble_track(artist, title):
    """Sends track data to Last.fm."""
    if not LASTFM_ENABLED:
        return
        
    api_secret = config.get('lastfm_api_secret')
    username = config.get('lastfm_username')
    password = config.get('lastfm_password')
    
    if not all([LASTFM_KEY, api_secret, username, password]):
        print("⚠️ Last.fm is enabled, but credentials are missing in the configuration.")
        return

    try:
        network = pylast.LastFMNetwork(
            api_key=LASTFM_KEY,
            api_secret=api_secret,
            username=username,
            password_hash=pylast.md5(password)
        )
        network.scrobble(artist=artist, title=title, timestamp=int(time.time()))
        print("🎶 Successfully scrobbled to Last.fm!")
    except Exception as e:
        print(f"⚠️ Failed to scrobble to Last.fm: {e}")

SPEED_SEARCH_RATIOS = [0.985, 0.99, 0.995, 1.005, 1.01, 1.015]

def resample_wav(src, dst, factor):
    rate = int(round(44100 * factor))
    process = subprocess.run(
        ["ffmpeg", "-y", "-i", src, "-af", f"asetrate={rate},aresample=44100", dst],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    return process.returncode == 0 and os.path.exists(dst)

def make_speed_variants(src):
    variants = []
    for r in SPEED_SEARCH_RATIOS:
        dst = f"/tmp/speed_{r:.4f}_{os.path.basename(src)}"
        if resample_wav(src, dst, r):
            variants.append(dst)
    return variants

def cleanup_files(paths):
    for p in paths:
        try:
            if p and os.path.exists(p):
                os.remove(p)
        except OSError:
            pass

def identify_acrcloud(file_path):
    http_method = "POST"
    http_uri = "/v1/identify"
    data_type = "audio"
    signature_version = "1"
    timestamp = str(int(time.time()))

    string_to_sign = '\n'.join([http_method, http_uri, ACR_KEY, data_type, signature_version, timestamp])
    sign = base64.b64encode(hmac.new(ACR_SECRET.encode('ascii'), string_to_sign.encode('ascii'), digestmod=hashlib.sha1).digest()).decode('ascii')

    files = {'sample': open(file_path, 'rb')}
    data = {
        'access_key': ACR_KEY, 'sample_bytes': os.path.getsize(file_path),
        'timestamp': timestamp, 'signature': sign, 'data_type': data_type, "signature_version": signature_version
    }
    
    try:
        if DEBUG_MODE:
            print("🐛 [DEBUG] Querying ACRCloud API...")
            
        r = requests.post(f"https://{ACR_HOST}{http_uri}", files=files, data=data, timeout=10)
        response_json = r.json()
        
        if DEBUG_MODE:
            print(f"🐛 [DEBUG] ACRCloud Raw Response: {json.dumps(response_json, indent=2)}")
            
        return response_json
    except Exception as e:
        if DEBUG_MODE:
            print(f"🐛 [DEBUG] ACRCloud Request Failed: {e}")
        return None

async def try_shazam(file_path):
    try:
        if DEBUG_MODE:
            print("🐛 [DEBUG] Querying Shazam API...")

        out = await shazam.recognize(file_path)

        if DEBUG_MODE:
            print(f"🐛 [DEBUG] Shazam Raw Response: {json.dumps(out, indent=2) if out else 'None'}")

        if out and 'track' in out:
            track = out['track']
            album = ''
            for section in track.get('sections', []) or []:
                for meta in section.get('metadata', []) or []:
                    if meta.get('title') == 'Album' and meta.get('text'):
                        album = meta['text']
            images = track.get('images', {}) or {}
            art = images.get('coverarthq') or images.get('coverart') or ''
            return {'title': track['title'], 'artist': track['subtitle'], 'album': album,
                    'album_art': art, 'source': 'Shazam'}
    except Exception as e:
        if DEBUG_MODE:
            print(f"🐛 [DEBUG] Shazam Request Failed: {e}")
    return None

def identify_audd(file_path):
    if not AUDD_TOKEN:
        return None

    try:
        if DEBUG_MODE:
            print("🐛 [DEBUG] Querying AudD API...")
        else:
            print("Shazam failed, falling back to AudD...")

        with open(file_path, 'rb') as f:
            r = requests.post(
                "https://api.audd.io/",
                data={"api_token": AUDD_TOKEN},
                files={"file": f},
                timeout=15,
            )
        data = r.json()

        if DEBUG_MODE:
            print(f"🐛 [DEBUG] AudD Raw Response: {json.dumps(data, indent=2)}")

        if data.get("status") == "success" and data.get("result"):
            res = data["result"]
            return {'title': res.get('title', 'Unknown'), 'artist': res.get('artist', 'Unknown'),
                    'album': res.get('album') or '', 'source': 'AudD'}
    except Exception as e:
        if DEBUG_MODE:
            print(f"🐛 [DEBUG] AudD Request Failed: {e}")
    return None

async def identify_hybrid(file_path):
    result = await try_shazam(file_path)
    if result:
        return result

    if SPEED_SEARCH:
        print("🔍 Speed search: trying pitch-shifted variants via Shazam...")
        variants = make_speed_variants(file_path)
        for variant in variants:
            result = await try_shazam(variant)
            if result:
                print(f"🎯 Speed search matched at {os.path.basename(variant)}")
                cleanup_files(variants)
                return result
        cleanup_files(variants)

    result = identify_audd(file_path)
    if result:
        return result

    if ACR_KEY and ACR_SECRET:
        if DEBUG_MODE:
            print("🐛 [DEBUG] AudD did not match. Falling back to ACRCloud...")
        else:
            print("AudD failed, falling back to ACRCloud...")

        out = identify_acrcloud(file_path)
        if out and out.get('status', {}).get('msg') == 'Success':
            metadata = out['metadata']['music'][0]
            title = metadata.get('title', 'Unknown')
            artist = metadata['artists'][0].get('name', 'Unknown') if metadata.get('artists') else 'Unknown'
            album = (metadata.get('album') or {}).get('name', '')
            return {'title': title, 'artist': artist, 'album': album, 'source': 'ACRCloud'}

    return None

itunes_album = ''

def get_album_art(artist, title):
    """Fetches album art from iTunes, with a fallback to Last.fm for underground metadata.
    Also remembers the iTunes album name in `itunes_album`."""
    global itunes_album
    itunes_album = ''
    try:
        url = "https://itunes.apple.com/search"
        params = {"term": f"{artist} {title}", "media": "music", "entity": "song", "limit": 10}
        r = requests.get(url, params=params, timeout=5)
        data = r.json()
        if data.get('resultCount', 0) > 0:
            for result in data['results']:
                if artist.lower() in result.get('artistName', '').lower():
                    itunes_album = result.get('collectionName', '') or ''
                    return result.get('artworkUrl100', '').replace('100x100bb', '600x600bb')
    except Exception:
        pass

    if LASTFM_KEY:
        try:
            if DEBUG_MODE:
                print("🐛 [DEBUG] iTunes matched nothing. Searching Last.fm API for artwork...")
            else:
                print("🔍 iTunes matched nothing. Searching Last.fm API for artwork...")
                
            url = "http://ws.audioscrobbler.com/2.0/"
            params = {
                "method": "track.getInfo",
                "api_key": LASTFM_KEY,
                "artist": artist,
                "track": title,
                "format": "json"
            }
            r = requests.get(url, params=params, timeout=5)
            data = r.json()
            
            track_data = data.get('track', {})
            if track_data and 'album' in track_data and track_data['album']:
                images = track_data['album'].get('image', [])
                if images:
                    for img in reversed(images):
                        if img.get('#text'):
                            print("🎨 Successfully retrieved artwork via Last.fm API.")
                            return img.get('#text')
        except Exception as e:
            if DEBUG_MODE:
                print(f"🐛 [DEBUG] Last.fm artwork fallback failed: {e}")
            else:
                print(f"⚠️ Last.fm artwork fallback failed: {e}")
            
    return ""

# --- GRACEFUL SHUTDOWN HANDLER ---
def handle_shutdown(signum, frame):
    """Traps SIGTERM/SIGINT signals from the Supervisor for a clean exit."""
    print("\n🛑 SIGTERM received. Shutting down Vinyl Listener gracefully...")
    try:
        if stream:
            stream.stop()
        client.loop_stop()
        client.disconnect()
    except Exception:
        pass
    sys.exit(0)

def idle_payload():
    return {"title": "Idle", "artist": "Turntable", "album": "", "album_art": IDLE_IMAGE}

def main_loop():
    global global_volume_threshold
    source = f"stream {STREAM_URL}" if stream else "local sound card"
    print(f"Vinyl Listener hybrid service started. Listening to {source}...")

    in_track_lock = False
    silence_seconds = 0.0
    next_retry_time = 0
    last_turntable_state = None
    failed_attempts = 0
    calibration_pending = False
    last_sound_time = time.time()
    idle_published = False
    last_tick = time.time()

    while True:
        now = time.time()
        dt = now - last_tick
        last_tick = now

        turntable_on = is_turntable_on()

        if turntable_on != last_turntable_state:
            label = TURNTABLE_ENTITY or "stream"
            print(f"🎛️ Turntable ({label}) state changed to: {'ON' if turntable_on else 'OFF'}")

            if turntable_on:
                calibration_pending = AUTO_CALIBRATE
                last_sound_time = time.time()

            if not turntable_on and last_turntable_state is True:
                print("🛑 Turntable is OFF. Clearing MQTT track data.")
                publish_now_playing(idle_payload())
                idle_published = True
                failed_attempts = 0

            last_turntable_state = turntable_on

        if not turntable_on:
            in_track_lock = False
            silence_seconds = 0.0
            time.sleep(1 if stream else 5)
            last_tick = time.time()
            continue

        volume = get_volume()

        # Long silence on a stream that keeps running (record finished, arm lifted)
        if volume >= global_volume_threshold:
            last_sound_time = time.time()
            idle_published = False
        elif IDLE_TIMEOUT and not idle_published and time.time() - last_sound_time > IDLE_TIMEOUT:
            print(f"💤 No music for {IDLE_TIMEOUT}s. Clearing MQTT track data.")
            publish_now_playing(idle_payload())
            idle_published = True
            in_track_lock = False
            failed_attempts = 0
            calibration_pending = AUTO_CALIBRATE

        if calibration_pending:
            if volume >= NEEDLE_DROP_FLOOR:
                global_volume_threshold = calibrate_noise_floor()
                calibration_pending = False
                last_tick = time.time()
            time.sleep(0.1)
            continue

        if in_track_lock:
            if volume < global_volume_threshold:
                silence_seconds += dt
                if silence_seconds >= REQUIRED_SILENCE_SEC:
                    print(f"🎵 Track gap detected ({REQUIRED_SILENCE_SEC}s of silence). Arming for next song.")
                    in_track_lock = False
                    silence_seconds = 0.0
            else:
                silence_seconds = 0.0
        else:
            if volume >= global_volume_threshold:
                if time.time() < next_retry_time:
                    time.sleep(0.1)
                    continue

                if failed_attempts == 0 and SAMPLE_DELAY > 0:
                    print(f"⏳ Track start detected. Letting the intro play for {SAMPLE_DELAY}s before sampling...")
                    time.sleep(SAMPLE_DELAY)

                sample_file = "/share/debug_sample.wav" if DEBUG_MODE else "/tmp/sample.wav"
                print(f"🔊 Capturing fingerprint sample to {sample_file}...")

                if not record_sample(sample_file, 12):
                    print("⚠️ Could not capture a sample.")
                    last_tick = time.time()
                    continue

                recognition_file = sample_file
                corrected_file = None
                if SPEED_CORRECTION != 1.0:
                    corrected_file = "/share/debug_sample_corrected.wav" if DEBUG_MODE else "/tmp/sample_corrected.wav"
                    if resample_wav(sample_file, corrected_file, SPEED_CORRECTION):
                        recognition_file = corrected_file
                    else:
                        corrected_file = None
                        if DEBUG_MODE:
                            print("🐛 [DEBUG] Speed correction resample failed; using original capture.")

                result = asyncio.run(identify_hybrid(recognition_file))

                if result:
                    art = get_album_art(result['artist'], result['title'])
                    payload = {
                        "title": result['title'],
                        "artist": result['artist'],
                        "album": result.get('album') or itunes_album,
                        "album_art": result.get('album_art') or art or IDLE_IMAGE,
                    }

                    print(f"🔥 NEW TRACK DETECTED via {result['source']}: {result['artist']} - {result['title']}"
                          f"{' (' + payload['album'] + ')' if payload['album'] else ''}")
                    publish_now_playing(payload)
                    idle_published = False

                    scrobble_track(result['artist'], result['title'])

                    in_track_lock = True
                    silence_seconds = 0.0
                    failed_attempts = 0
                else:
                    failed_attempts += 1
                    if failed_attempts >= MAX_RETRIES:
                        print(f"❌ Failed to identify audio {MAX_RETRIES} times. Locking out until next track to save API credits.")
                        payload = {"title": "Unknown Track", "artist": "Unknown Artist", "album": "", "album_art": IDLE_IMAGE}
                        client.publish("home/vinyl/now_playing", json.dumps(payload), retain=True)

                        in_track_lock = True
                        silence_seconds = 0.0
                        failed_attempts = 0
                    else:
                        print(f"Audio detected but no metadata match found (Attempt {failed_attempts}/{MAX_RETRIES}). Cooling down 15s...")
                        next_retry_time = time.time() + 15

                if not DEBUG_MODE:
                    cleanup_files([sample_file, corrected_file])

                last_tick = time.time()

        time.sleep(0.1)

if __name__ == "__main__":
    signal.signal(signal.SIGTERM, handle_shutdown)
    signal.signal(signal.SIGINT, handle_shutdown)
    main_loop()
