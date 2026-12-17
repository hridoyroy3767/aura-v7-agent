# AURA — permission matrix (generated)

Generated from `AURA_v7_model.json` by `agent/gen_contracts.py`. Do not edit by hand.

- verbs: **20**
- approval-required: **10**
- denied: **1**

| verb | class | verdict | approval | timeout | idempotent | scope |
|---|---|---|---|---|---|---|
| `read_file` | R0 | ALLOW | no | 5s | yes | read |
| `read_page` | R0 | ALLOW | no | 5s | yes | read |
| `capture_window` | R1 | ALLOW | no | 10s | no | local-reversible |
| `draft_message` | R1 | ALLOW | no | 10s | no | local-reversible |
| `focus_window` | R1 | ALLOW | no | 10s | no | local-reversible |
| `move_window` | R1 | ALLOW | no | 10s | no | local-reversible |
| `open_app` | R1 | ALLOW | no | 10s | no | local-reversible |
| `scroll` | R1 | ALLOW | no | 10s | no | local-reversible |
| `set_volume` | R1 | ALLOW | no | 10s | no | local-reversible |
| `click_at` | R2 | CONFIRM | yes | 15s | no | local-modify |
| `click_element` | R2 | CONFIRM | yes | 15s | no | local-modify |
| `close_window` | R2 | CONFIRM | yes | 15s | no | local-modify |
| `fill_form` | R2 | CONFIRM | yes | 15s | no | local-modify |
| `set_value` | R2 | CONFIRM | yes | 15s | no | local-modify |
| `type_keys` | R2 | CONFIRM | yes | 15s | no | local-modify |
| `write_file` | R2 | CONFIRM | yes | 15s | no | local-modify |
| `trash` | R3 | CONFIRM | yes | 30s | no | local-destructive |
| `send_message` | R4 | CONFIRM | yes | 20s | no | external |
| `submit_form` | R4 | CONFIRM | yes | 20s | no | external |
| `run_shell` | R5 | DENY | no | 0s | no | none |
