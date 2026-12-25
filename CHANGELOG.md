# Changelog

## Unreleased

- The website can choose the picture of each camera (Smooth, Balanced, Sharp or Data saver) and whether all
  cameras are sent or only one. Without a choice, the settings file counts as before.
- The robot reports how many pictures per second each camera really delivers and how many were damaged on the
  USB connection.
- Setup can use all connected cameras at once and asks for a name for each.
- The website says why a camera shows no picture.
- A camera that is busy at the start no longer switches off the hardware encoder.
- After the clock was set, the video no longer stays at a quarter of its pictures.
- The claim token is now called connection code, as on the website. The settings file keeps `claim_token`.
- The log says why the video connection ended.
- The name of cameras such as "UVC Camera (046d:081d)" is shown in full.

## 0.3.0

Everything got simpler. Run the install command from the README; it also replaces version 0.2 and keeps
your token and settings.

- One command installs and updates. If a new version does not start, the old one comes back by itself.
- `botparty-robot setup` asks for the token, camera, motors, speaker and microphone, and tests each of them.
- `botparty-robot check` says what is wrong and how to fix it. `botparty-robot report` saves a file for a bug
  report. All other commands are gone.
- The settings file is much shorter, and mistakes in it no longer stop the robot.
- Video goes straight from the camera to the server with less delay. The separate streamer is no longer needed.
- The usual L298N wiring with four pins works. So do sliders, your own buttons and reading the chat aloud.
- Your own hardware needs only a `robot.py` with one function for each command.
- Drivers for rarely used boards are now examples. Cozmo, Vector, NavQ and GoPiGo 2 are gone, and so are the
  cloud voices.
- A 64-bit system is required.

## [0.2.1] - 2026-08-09

### Fixed

- Locked dependencies remain installable across every supported Python version.
- Installer rollback preserves every untouched active component when activation stops early.
- Installation paths containing symlink components are rejected before canonicalization.

## [0.2.0] - 2026-07-18

### Added

- Latched command-epoch safety controller, precise motion deadlines and prioritized bounded dispatch.
- Signed streamer manifests and transactional signed A/B OTA updates with rollback.
- Strict transport/config/protocol validation, stable device state and capability manifests.
- Liveness/readiness/degraded health, metrics, diagnostics acknowledgement and TTS limits.
- Operator setup, config transfer, doctor, support bundle and encrypted backup/restore commands.
- Hardened service installer, reproducible release workflows, SBOM and dependency scanning.

### Changed

- Control starts independently of media and stops immediately on gateway loss.
- Camera ownership prevents duplicate publishers; server bitrate is a hard cap.
- Telemetry, product analytics and diagnostics are opt-in.
- Production installation uses a dedicated service user and immutable wheel environments.
- The main installer downloads the architecture-matched video streamer automatically from a
  release-pinned hash catalog; custom signed manifests remain supported.
- OTA uses a prefilled, disabled standard release channel and runs only after an authorized
  `update_client` action from the BotParty server.
- Production setup uses the signed-commit bootstrap plus an attested, hash-bound offline bundle.

### Removed

- Unsigned runtime streamer downloads, git-in-place updates and nonfunctional publish modes.
- Nonfunctional physical E-STOP pin option, the `espeak_loop` alias and unused compatibility
  modules.

### Security and safety migration

- Moving adapters are fail-closed unless their capability metadata and current HIL evidence prove
  a confirmed safe-stop contract. Start the first boot with `hardware.type: none`.
- MQTT motion requires TLS, QoS acknowledgement and an acknowledgement-capable downstream design;
  serial motion requires framed command and device acknowledgements.
- OTA manifests use schema version 2 and bind platform and architecture. Re-sign old manifests.
- The bootstrap accepts only an immutable commit and a trusted SSH allowed-signers file.
- Profile options are closed and range-checked. Run `config validate` before restarting an upgraded
  service and move unsupported keys to a reviewed custom adapter only when required.

### Known limitations

- No moving adapter is advertised as supported without a version-bound HIL report.
