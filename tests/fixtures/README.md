# Test fixtures

Each file is one AESO API response body (the `payload` part of a landing envelope).

- `*.json` (top level): **hand-written** in the exact shape of the live API, with values
  chosen to exercise edge cases:
  - `pool_price.json` / `load.json`: span the end of daylight saving time on 2024-11-03
    (two UTC hours are both 01:00 in Alberta) and include unsettled hours (blank values).
  - `smp.json`: ends with the interval still in effect, whose end is AESO's 23:59 placeholder.
  - `asset_list.json`: includes NX01, which AESO lists once per pool participant.
- `live/*.json`: **real responses** recorded on 2026-12-15 with
  `aeso-extract --local-dir`, trimmed to a few rows. `test_live_contract.py` parses them to
  catch differences between the documented and the actual API.
