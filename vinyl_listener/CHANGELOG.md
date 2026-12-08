## [1.5.1-stream.3] - 2026-12-08 (fork)
### Fixed
- "Music detected" is published to MQTT the moment it changes, before the fingerprint sample is taken. Automations that start playback on it no longer wait 20-30 s.

## [1.5.1-stream.2] - 2026-12-04 (fork)
### Changed
- Noise-proof music detection: learned noise floor, click-robust RMS, steady-noise rejection, click-tolerant gap detection.
- Replaced auto_calibrate / manual_threshold / needle_drop_floor with music_margin_db / gap_drop_db / max_noise_floor_db.
### Added
- MQTT sensors for audio level, noise floor, music threshold and music detected.

## [1.5.1-stream.1] - 2026-12-04 (fork)
### Added
- Network stream input (Icecast/HTTP, .m3u/.pls), album sensor, Icecast metadata update, idle timeout, MQTT port option.
### Changed
- Turntable entity optional; real-time silence measurement; calibration cap; iTunes search without "Metal".

# Changelog

## [1.5.1] - 2026-09-22
### Fixed
- Auto-calibrate now fires on needle drop (not turntable power-on); added `needle_drop_floor` option.

## [1.5.0] - 2026-09-21
### Added
- Turntable speed correction (resample) to fix pitch-shifted vinyl recognition.
- Optional speed search that brute-forces pitch variants via Shazam (free).
- AudD as an additional recognition backend (free tier) before ACRCloud.

## [1.4.4] - 2026-08-20
### Removed
- AcoustID removed.

## [1.4.3] - 2026-08-20
### Added
- API debug enabled with debug toggle.

## [1.4.2] - 2026-08-19
### Changed
- Code cleanup.

## [1.4.1] - 2026-08-19
### Added
- AcoustID free music match search added.

## [1.3.3] - 2026-08-19
### Changed
- Code cleanup

## [1.3.3] - 2026-08-19
### Added
- Debug option so you can listen the the samples to ensure they are clean/undistorted

## [1.3.2] - 2026-08-18
### Added
- Manual manual volume threshold
- Ability to trigger auto-caibration

## [1.3.1] - 2026-07-30
### Changed
- Silence seconds now more granular (0.1s) 

## [1.3.0] - 2026-07-28
### Removed
- Removed extended ACRCloud logging.

## [1.2.9] - 2026-07-28
### Added
- Sample delay added.

## [1.2.8] - 2026-07-28
### Fixed
- Max Retries error
  
## [1.2.7] - 2026-07-27
### Added
- Configuration cleanup.

## [1.2.6] - 2026-07-27
### Added
- Added max retries for ACRCloud API for single track.

## [1.2.5] - 2026-07-27
### Added
- Fix ACRCloud API drain if song not recognised.

## [1.2.4] - 2026-07-27
### Added
- Logging added.

## [1.2.3] - 2026-07-27
### Added
- Logging added.

## [1.2.2] - 2026-06-11
### Added
- Last.FM fallback if album art not found on iTunes and API key for Last.FM exists.

## [1.2.1] - 2026-06-10
### Added
- English translations

## [1.2.0] - 2026-06-10
### Added
- Last.fm integration for automatic track scrobbling.
- Dynamic auto-calibration feature to sample ambient noise and set the volume threshold automatically when the turntable is turned on.
### Changed
- Replaced the hardcoded volume threshold with a dynamic variable managed by the auto-calibration system.

## [1.1.3] - 2026-06-10
### Added
- Custom idle image for Now Playing.

## [1.1.2] - 2026-06-10
### Fixed
- Resolved an issue where MQTT retained the last track data indefinitely; sensors now wipe to "Idle" when the turntable turns off.

## [1.1.1] - 2026-06-10
### Added
- Custom icon and banner logo for the Home Assistant UI.

## [1.0.9] - 2026-06-10
### Added
- User-configurable silence gap parameter for track detection.
### Changed
- Implemented regex validation for the `turntable_entity` configuration to ensure valid switch domains are used.

## [1.0.6] - 2026-06-10
### Fixed
- Added `libasound2-plugins` and forced ALSA to route through the Home Assistant PulseAudio socket, resolving "No such device" microphone hardware errors.

## [1.0.0] - 2026-06-10
### Added
- Initial release.
- Hybrid local Shazam and ACRCloud audio fingerprinting.
- Auto-discovery payload for automatic MQTT sensor creation in Home Assistant.
