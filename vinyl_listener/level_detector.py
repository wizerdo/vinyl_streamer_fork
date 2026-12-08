"""Music / noise detection for Vinyl Listener.

Works on RMS level in dBFS instead of peak values, so a single click or pop
does not count as music. The noise floor (preamp hiss, hum, idle stream) is
learned continuously from the quiet parts of the signal:

- music starts when the level stays at least `music_margin_db` above the
  noise floor for `start_hold` seconds;
- a track gap is a drop of `gap_drop_db` below the recent music level
  (surface noise between tracks is usually well above the idle hiss, so a
  fixed threshold near the floor would miss it);
- the floor falls quickly but rises slowly, and never above `max_floor_db`,
  so long albums or quiet music cannot drag it up;
- a signal whose level barely changes (hiss, hum, an idle stream) is never
  music, however loud: real music moves several dB from moment to moment.
  Such steady noise is learned into the floor quickly.
"""
import math
import statistics
from collections import deque

MIN_DB = -90.0
DIGITAL_SILENCE_DB = -85.0   # dropouts / zeros: not representative of the noise floor


def rms_db(levels_rms):
    """RMS (0-32768 scale) to dBFS, clamped at MIN_DB."""
    if levels_rms <= 0:
        return MIN_DB
    return max(MIN_DB, 20 * math.log10(levels_rms / 32768.0))


def _percentile(values, p):
    s = sorted(values)
    if not s:
        return None
    return s[min(len(s) - 1, int(len(s) * p))]


class LevelDetector:
    def __init__(self, music_margin_db=15.0, gap_drop_db=20.0, max_floor_db=-45.0,
                 start_hold=4.0, floor_window=600.0, floor_rise_db_per_min=1.0,
                 steady_std_db=1.5, steady_window=10.0, short_window=2.5, short_std_db=0.5, steady_rise_db_per_min=15.0,
                 release_margin_db=6.0, release_hold=20.0, music_steady_hold=60.0):
        self.music_margin_db = music_margin_db
        # Once music is on it stays on until the level has been within
        # release_margin_db of the floor for release_hold seconds, so quiet
        # passages and fade-outs don't switch it off (hysteresis).
        self.release_margin_db = release_margin_db
        self.release_hold = release_hold
        self.music_steady_hold = music_steady_hold
        self.gap_drop_db = gap_drop_db
        self.max_floor_db = max_floor_db
        self.start_hold = start_hold
        self.floor_window = floor_window
        self.floor_rise = floor_rise_db_per_min / 60.0
        self.steady_std_db = steady_std_db
        self.steady_window = steady_window
        self.short_window = short_window
        self.short_std_db = short_std_db
        self.steady_rise = steady_rise_db_per_min / 60.0
        self.reset()

    def reset(self):
        self.floor = None
        self._noise = deque()        # (t, db) of samples that looked like noise
        self._music = deque()        # (t, db) of recent music samples
        self._recent = deque()       # (t, db) of everything, for steadiness
        self.steady = False
        self._above_since = None
        self._music_on = False
        self._below_since = None
        self._flat_since = None
        self._last_floor_update = None
        self.level = MIN_DB

    # --- thresholds ------------------------------------------------------
    @property
    def music_threshold(self):
        return (self.floor if self.floor is not None else self.max_floor_db) + self.music_margin_db

    @property
    def release_threshold(self):
        return (self.floor if self.floor is not None else self.max_floor_db) + self.release_margin_db

    @property
    def music_level(self):
        vals = [db for _, db in self._music]
        return _percentile(vals, 0.5) if vals else None

    @property
    def gap_threshold(self):
        floor = self.floor if self.floor is not None else self.max_floor_db
        ml = self.music_level
        if ml is None:
            return self.music_threshold
        return max(ml - self.gap_drop_db, floor + 4.0)

    # --- update ----------------------------------------------------------
    def update(self, db, now):
        """Feed one level measurement. Returns True while music is playing:
        on after the level held above the music threshold for start_hold
        seconds, off after release_hold seconds near the noise floor."""
        self.level = db
        if self._last_floor_update is None:
            self._last_floor_update = now

        self._recent.append((now, db))
        while self._recent and now - self._recent[0][0] > self.steady_window:
            self._recent.popleft()
        flat = self._is_steady(now)
        if not flat:
            self._flat_since = None
        else:
            self._flat_since = self._flat_since or now
        # While music plays, a quiet passage or synth pad can be flat for a while;
        # only a minute of flat level (hum, hiss) counts as steady noise then.
        self.steady = flat and (not self._music_on or now - self._flat_since >= self.music_steady_hold)

        above = db >= self.music_threshold and not self.steady
        if above:
            self._above_since = self._above_since or now
            self._music.append((now, db))
        else:
            self._above_since = None
            # Quiet music (between release and music threshold) is not noise
            if db > DIGITAL_SILENCE_DB and (not self._music_on or db < self.release_threshold):
                self._noise.append((now, db))

        if not self._music_on:
            if self._above_since is not None and now - self._above_since >= self.start_hold:
                self._music_on = True
                self._below_since = None
        elif db >= self.release_threshold and not self.steady:
            self._below_since = None
        else:
            self._below_since = self._below_since or now
            if now - self._below_since >= self.release_hold:
                self._music_on = False
                self._below_since = None

        while self._noise and now - self._noise[0][0] > self.floor_window:
            self._noise.popleft()
        while self._music and now - self._music[0][0] > 20.0:
            self._music.popleft()

        if now - self._last_floor_update >= 1.0:
            self._update_floor(now)

        return self.is_music(now)

    def _is_steady(self, now):
        """Hiss/hum: almost no level change over 10 s, or none at all over 2.5 s
        (catches noise that suddenly appears, e.g. an amplifier switching on)."""
        if len(self._recent) < 10:
            return False
        vals = [db for _, db in self._recent]
        if max(vals) <= DIGITAL_SILENCE_DB:
            return True
        short = [db for t, db in self._recent if now - t <= self.short_window]
        if len(short) >= 10 and statistics.pstdev(short) < self.short_std_db:
            return True
        if now - self._recent[0][0] < self.steady_window * 0.8:
            return False
        return statistics.pstdev(vals) < self.steady_std_db

    def _update_floor(self, now):
        dt = now - self._last_floor_update
        self._last_floor_update = now
        if self.floor is None:
            # Learn the first floor from 3 s of noise; until then use max_floor_db
            if len(self._noise) < 2 or self._noise[-1][0] - self._noise[0][0] < 3.0:
                return
            self.floor = min(_percentile([db for _, db in self._noise], 0.2), self.max_floor_db)
            return
        recent_noise = [db for t, db in self._noise if self.steady or now - t <= self.floor_window]
        if self.steady:
            # Steady signal: follow its level, using the last few seconds only
            recent_noise = [db for t, db in self._recent if db > DIGITAL_SILENCE_DB]
        target = _percentile(recent_noise, 0.2)
        if target is None:
            return
        rise = self.steady_rise if self.steady else self.floor_rise
        if target < self.floor:
            self.floor = target                                  # fall fast
        else:
            self.floor = min(target, self.floor + rise * dt)     # rise slowly
        self.floor = max(MIN_DB, min(self.floor, self.max_floor_db))

    def is_music(self, now):
        return self._music_on

    def is_gap(self):
        return self.level < self.gap_threshold

    def quiet_for(self, seconds, now):
        """True if at least 75% of the last `seconds` was below the gap
        threshold, so clicks and pops between tracks don't reset the count."""
        thr = self.gap_threshold
        window = [db for t, db in self._recent if now - t <= seconds]
        if not self._recent or now - self._recent[0][0] < seconds * 0.9 or len(window) < 3:
            return False
        return sum(1 for db in window if db < thr) >= 0.75 * len(window)

    def relearn(self):
        """Forget the learned floor (MQTT 'Relearn Noise Floor' button)."""
        self.reset()
