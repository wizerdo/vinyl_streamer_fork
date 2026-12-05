# Vinyl Listener (Stream fork)

Fork of [Thrasher2020/vinyl_listener](https://github.com/Thrasher2020/vinyl_listener) (Apache 2.0) that can listen to a **network audio stream** (Icecast/HTTP, e.g. `http://192.168.1.50:8000/turntable.mp3`) instead of a USB sound card.

## Changes in this fork
- `audio_source: stream` reads the stream through one persistent ffmpeg connection and a 40 s ring buffer (`stream_source.py`). `.m3u`/`.pls` playlist URLs are resolved automatically. `local` keeps the original sound-card behaviour.
- `turntable_entity` is optional: without it, a stream that delivers audio counts as "on".
- New **album** sensor (`sensor.vinyl_listener_vinyl_album`). Album and cover come from Shazam first, then iTunes / Last.fm.
- Optional Icecast metadata update (`icecast_admin_password`): writes "Artist - Title" into the stream, so Sonos shows it.
- `idle_timeout_seconds`: resets the sensors to Idle after long silence while the stream keeps running.
- **Noise-proof music detection** (`level_detector.py`) replaces the one-off peak calibration:
  - click-robust RMS level in dBFS (median of 50 ms blocks), so pops and run-out-groove clicks don't count;
  - the noise floor (preamp hiss, hum, idle stream) is learned continuously; music must stay `music_margin_db` above it for 4 s;
  - a steady signal (hiss/hum, even loud or suddenly appearing) is never treated as music;
  - track gaps = a drop of `gap_drop_db` below the recent music level for `silence_gap_seconds`, tolerant of clicks;
  - new MQTT sensors: audio level, noise floor, music threshold (dBFS) and a "music detected" binary sensor. The button now relearns the noise floor.
- iTunes search no longer appends "Metal" to every query.
- `mqtt_port` option. Dockerfile always builds from `python:3.11-slim`.
- Slug changed to `vinyl_listener_stream`, so it can sit next to the original.

## Install from GitHub
Settings → Apps → App store → ⋮ → Repositories → add `https://github.com/wizerdo/vinyl_streamer_fork`, then install **Vinyl Listener (Stream)**.

## Install as a local app
1. Copy the `vinyl_listener` folder to `/addons/vinyl_listener_stream` on your Home Assistant machine (Samba or SSH app).
2. Settings → Apps → App store → ⋮ → Check for updates. It appears under **Local apps**.
3. Install, set `stream_url` (use an IP address, not `.local`) and your MQTT details, start it.

---

# Vinyl Listener
Vinyl Listener for Home Assistant A high-precision vinyl identification app.

Features
Hybrid Identification: Attempts free local identification using Shazam first. Only falls back to ACRCloud if the track is not found, saving you API calls. You get 100 calls a day for the free level of ACRCloud.

Silence Detection: Automatically arms itself after the gap between tracks, preventing unnecessary API spam.

Automatic Album Art: Fetches high-res metadata and artwork via the iTunes API.

Installation
Add this repository to the Repositories in Apps.

Install the app.

# Configuration: 

Enter your MQTT details.

Select your audio input device and output device.

Optional - Enter your ACRCloud API keys in the add-on configuration tab. (Identification works for free without them using Shazam).

Upon launch the add-on will create three sensors : 

sensor.vinyl_listener_vinyl_album_art

sensor.vinyl_listener_vinyl_artist

sensor.vinyl_listener_vinyl_title


Recommended hardware to interface is a Behringer UCA222 USB Audio Interface

Link : https://www.amazon.co.uk/dp/B0023BYDHK?ref=ppx_yo2ov_dt_b_fed_asin_title&th=1

App will react to a switch - in my instance it's the turntable power. This prevents it from running all the time for no reason.

You can set the silence gap also (default 2s)
