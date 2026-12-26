# Harness config (fixed 2026-12-25)
- DeepInfra Qwen/Qwen3.5-9B concurrency: **16** (measured windows:
  6→291 eps/h, 12→620 eps/h, 16→836 eps/h; 429=0 in all windows;
  local load <0.5). Use 16 for remainder + future runs unless 429 persists.
- 429 handling: per-call exponential backoff+jitter, up to 5 retries
  (di_client.py); stop only if 429 persists >10 min or 402.
- Budget breaker + per-episode fsync/manifest/resume: see formal prereg.
