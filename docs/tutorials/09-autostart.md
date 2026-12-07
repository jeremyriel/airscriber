# Tutorial 9: Run around the clock

You will make AirScriber start at login and recover from crashes.

## Windows

### Step 1: Install autostart

Double-click `install_autostart.bat`.
It adds AirScriber to the Startup folder and puts a shortcut on the desktop.
It also creates a scheduled task that checks on AirScriber every five minutes.

### Step 2: Confirm

Sign out and back in.
The AirScriber window opens after about fifteen seconds.

### Step 3: Stop or remove

`stop_airscriber.bat` stops AirScriber until the next login.
`uninstall_autostart.bat` removes autostart completely.

The watchdog restarts the recorder after a crash.
Its log is `data/logs/supervisor.log`.

## macOS

Add `launch_airscriber.command` to System Settings, General, Login Items.
The launcher keeps the Mac awake with `caffeinate`.

## Linux

Create a systemd user service.

```ini
# ~/.config/systemd/user/airscriber.service
[Unit]
Description=AirScriber airband logger

[Service]
WorkingDirectory=%h/airscriber
ExecStart=%h/airscriber/.venv/bin/python -m airscriber
Restart=on-failure

[Install]
WantedBy=default.target
```

Enable it with these commands.

```bash
systemctl --user daemon-reload
systemctl --user enable --now airscriber
loginctl enable-linger "$USER"
```

## Keep the computer awake

AirScriber asks Windows to stay awake during logging.
The display can still sleep.
Check your power settings for any forced sleep timer.

Next: [share a read-only log on the web](10-public-hosting.md).
