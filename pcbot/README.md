# pcbot

Send commands to the Telegram Wake-on-LAN bot from the terminal. The HSR Launcher's
Remote PC wheel uses it as its backend.

The ESP32 only accepts messages from your own Telegram account, and a bot token can only
send *as the bot*. So `pcbot` logs in as you (Telegram user API, via Telethon) and chats
with the bot the same way the Telegram app does.

## Setup

1. Get an `api_id` and `api_hash`: sign in at https://my.telegram.org, open
   **API development tools**, and create an app (any name).
2. Install (the launcher's installer does this for you; it needs [uv](https://docs.astral.sh/uv/)):
   ```bash
   ../install.sh        # installs the launcher and ~/.local/bin/pcbot  (--no-pcbot to skip)
   pcbot login          # api_id, api_hash, then phone number, login code, 2FA password if set
   ```

## Usage

```bash
pcbot wake
pcbot wakewait [--timeout 150]
pcbot status            # exit 0 = online, 1 = offline
pcbot shutdown          # asks y/N here, then sends /shutdown and yes; -y/--yes skips the prompt
pcbot reboot            # same flow with /reboot; waits until the PC is back online
pcbot send "/help"
pcbot whoami
pcbot logout
```

Add `--notify` to any command for a desktop notification. Exit codes: `0` ok,
`1` negative result, `2` setup/usage problem, `3` no reply in time.

## Security

- `~/.config/pcbot/session.session` is a full login to your Telegram account. It is stored
  with mode 600 in a 700 directory. Never commit or share it. `pcbot logout` ends it on
  Telegram's side and deletes the file.
- `api_hash` is stored in `~/.config/pcbot/config.json` (mode 600).
  `PCBOT_API_ID`, `PCBOT_API_HASH` and `PCBOT_BOT` override the config.
- You can also review or end sessions in Telegram under Settings > Privacy and Security > Devices.
- `shutdown` and `reboot` need a terminal or `--yes`. The bot itself waits for a `yes` reply for 5 seconds and
  cancels otherwise; `pcbot` sends that reply for you.
