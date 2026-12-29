# AURA — permission matrix (generated)

Generated from `AURA_v7_model.json` by `agent/gen_contracts.py`. Do not edit by hand.

- verbs: **87**
- approval-required: **9**
- denied: **1**

| verb | class | verdict | approval | timeout | idempotent | scope |
|---|---|---|---|---|---|---|
| `calculate` | R0 | ALLOW | no | 5s | yes | read |
| `get_clipboard` | R0 | ALLOW | no | 5s | yes | read |
| `get_latest_news` | R0 | ALLOW | no | 5s | yes | read |
| `get_system_status` | R0 | ALLOW | no | 5s | yes | read |
| `get_volume` | R0 | ALLOW | no | 5s | yes | read |
| `get_weather` | R0 | ALLOW | no | 5s | yes | read |
| `list_app_recipes` | R0 | ALLOW | no | 5s | yes | read |
| `list_browser_tabs` | R0 | ALLOW | no | 5s | yes | read |
| `list_wifi_networks` | R0 | ALLOW | no | 5s | yes | read |
| `list_windows` | R0 | ALLOW | no | 5s | yes | read |
| `mcp_resource` | R0 | ALLOW | no | 5s | yes | read |
| `read_document` | R0 | ALLOW | no | 5s | yes | read |
| `read_file` | R0 | ALLOW | no | 5s | yes | read |
| `read_page` | R0 | ALLOW | no | 5s | yes | read |
| `recall_memory` | R0 | ALLOW | no | 5s | yes | read |
| `search_contact` | R0 | ALLOW | no | 5s | yes | read |
| `search_files` | R0 | ALLOW | no | 5s | yes | read |
| `search_web` | R0 | ALLOW | no | 5s | yes | read |
| `system_doctor` | R0 | ALLOW | no | 5s | yes | read |
| `adjust_volume` | R1 | ALLOW | no | 10s | no | local-reversible |
| `analyze_screen` | R1 | ALLOW | no | 10s | no | local-reversible |
| `browser_key` | R1 | ALLOW | no | 10s | no | local-reversible |
| `cancel_shutdown` | R1 | ALLOW | no | 10s | no | local-reversible |
| `capture_screen` | R1 | ALLOW | no | 10s | no | local-reversible |
| `capture_window` | R1 | ALLOW | no | 10s | no | local-reversible |
| `click_ui_element` | R1 | ALLOW | no | 10s | no | local-reversible |
| `draft_message` | R1 | ALLOW | no | 10s | no | local-reversible |
| `find_ui_element` | R1 | ALLOW | no | 10s | no | local-reversible |
| `focus_window` | R1 | ALLOW | no | 10s | no | local-reversible |
| `forget_recipe` | R1 | ALLOW | no | 10s | no | local-reversible |
| `lock_pc` | R1 | ALLOW | no | 10s | no | local-reversible |
| `media_control` | R1 | ALLOW | no | 10s | no | local-reversible |
| `move_window` | R1 | ALLOW | no | 10s | no | local-reversible |
| `office_status` | R1 | ALLOW | no | 10s | no | local-reversible |
| `open_app` | R1 | ALLOW | no | 10s | no | local-reversible |
| `open_cdp_chrome` | R1 | ALLOW | no | 10s | no | local-reversible |
| `open_folder` | R1 | ALLOW | no | 10s | no | local-reversible |
| `open_url` | R1 | ALLOW | no | 10s | no | local-reversible |
| `open_windows_settings` | R1 | ALLOW | no | 10s | no | local-reversible |
| `play_media` | R1 | ALLOW | no | 10s | no | local-reversible |
| `play_youtube` | R1 | ALLOW | no | 10s | no | local-reversible |
| `remember_memory` | R1 | ALLOW | no | 10s | no | local-reversible |
| `scroll` | R1 | ALLOW | no | 10s | no | local-reversible |
| `search_browser` | R1 | ALLOW | no | 10s | no | local-reversible |
| `set_brightness` | R1 | ALLOW | no | 10s | no | local-reversible |
| `set_clipboard` | R1 | ALLOW | no | 10s | no | local-reversible |
| `set_mute` | R1 | ALLOW | no | 10s | no | local-reversible |
| `set_reminder` | R1 | ALLOW | no | 10s | no | local-reversible |
| `set_volume` | R1 | ALLOW | no | 10s | no | local-reversible |
| `switch_browser_tab` | R1 | ALLOW | no | 10s | no | local-reversible |
| `take_screenshot` | R1 | ALLOW | no | 10s | no | local-reversible |
| `verify_action` | R1 | ALLOW | no | 10s | no | local-reversible |
| `click_at` | R2 | ALLOW | no | 15s | no | local-modify |
| `click_element` | R2 | ALLOW | no | 15s | no | local-modify |
| `close_browser_tab` | R2 | ALLOW | no | 15s | no | local-modify |
| `close_window` | R2 | ALLOW | no | 15s | no | local-modify |
| `connect_wifi` | R2 | ALLOW | no | 15s | no | local-modify |
| `copy_file` | R2 | CONFIRM | yes | 15s | no | local-modify |
| `double_click` | R2 | ALLOW | no | 15s | no | local-modify |
| `edit_spreadsheet` | R2 | ALLOW | no | 15s | no | local-modify |
| `empty_recycle_bin` | R2 | CONFIRM | yes | 15s | no | local-modify |
| `explain_screenshot` | R2 | ALLOW | no | 15s | no | local-modify |
| `fill_form` | R2 | ALLOW | no | 15s | no | local-modify |
| `forget_memory` | R2 | ALLOW | no | 15s | no | local-modify |
| `move_file` | R2 | CONFIRM | yes | 15s | no | local-modify |
| `new_browser_tab` | R2 | ALLOW | no | 15s | no | local-modify |
| `office_insert_text` | R2 | ALLOW | no | 15s | no | local-modify |
| `office_set_cell` | R2 | ALLOW | no | 15s | no | local-modify |
| `read_image_file` | R2 | ALLOW | no | 15s | no | local-modify |
| `record_screen` | R2 | ALLOW | no | 15s | no | local-modify |
| `rename_file` | R2 | CONFIRM | yes | 15s | no | local-modify |
| `screen_click` | R2 | ALLOW | no | 15s | no | local-modify |
| `screen_type` | R2 | ALLOW | no | 15s | no | local-modify |
| `set_bluetooth_state` | R2 | ALLOW | no | 15s | no | local-modify |
| `set_value` | R2 | ALLOW | no | 15s | no | local-modify |
| `set_wifi_state` | R2 | ALLOW | no | 15s | no | local-modify |
| `set_window_state` | R2 | ALLOW | no | 15s | no | local-modify |
| `shutdown_pc` | R2 | CONFIRM | yes | 15s | no | local-modify |
| `type_keys` | R2 | ALLOW | no | 15s | no | local-modify |
| `unzip_archive` | R2 | ALLOW | no | 15s | no | local-modify |
| `write_document` | R2 | ALLOW | no | 15s | no | local-modify |
| `write_file` | R2 | ALLOW | no | 15s | no | local-modify |
| `zip_folder` | R2 | CONFIRM | yes | 15s | no | local-modify |
| `trash` | R3 | CONFIRM | yes | 30s | no | local-destructive |
| `send_message` | R4 | CONFIRM | yes | 20s | no | external |
| `submit_form` | R4 | CONFIRM | yes | 20s | no | external |
| `run_shell` | R5 | DENY | no | 0s | no | none |
