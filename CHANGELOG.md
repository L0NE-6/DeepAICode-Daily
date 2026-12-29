# Changelog

All notable changes to DeepAI Code Daily are documented in this file.

## [1.0.1] - 2026-12-29

### Fixed

- `DEFAULT_LANE` 4 → 10：桌面端 0.3.60 起计费车道抬到 10（0.3.61 仍为 10），
  上游车道门槛只放行当前窗口（9/10），旧的默认 4 会被 426 拒绝。
- `APP_VERSION` 0.3.60 → 0.3.61：与官方 `latest.yml`（2026-12-22）对齐，
  `X-DeepAI-Code-Beacon` 心跳版本随之更新。
- 401/403 新增 `VPN_BLOCKED` 结果码：识别上游出口 IP 风控
  （`not_available` / "not available with a VPN"），
  不再误报 `AUTH_EXPIRED`；Key 本身有效，重新登录无济于事。

### Tests

- 新增默认车道 / 桌面端版本、VPN 风控 401、普通 401 回归用例；18 项单测通过。

## [1.0.0] - 2026-11-24

### Added

- Standalone DeepAI Code daily Theos grant runner.
- Multi-account API-key parsing and isolated requests sessions.
- Real-device fingerprint header generation with an explicit override.
- One-request daily trigger using `/deepai_code/theos`.
- Persisted hashed-account refresh_at baseline without storing API keys.
- Honest `GRANT_ACTIVE`, `CLAIMED`, and `ALREADY_GRANTED` outcomes.
- Tests for first grant, repeated grant, refresh_at change, pending grant,
  disabled allowance, restart limit, login expiry, redaction, and isolation.
