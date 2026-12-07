# Tutorial 10: Share a read-only log on the web

You will publish your log for others to browse and keep all settings private.

Check your local law on sharing airband audio first.
Read the [disclaimer](../disclaimer.md).

## Step 1: Turn on read-only mode

Edit `config.toml`.

```toml
[server]
host = "127.0.0.1"
port = 47823
read_only = true
```

Read-only mode hides SETTINGS.
It disables deletes, corrections, exports, the folder browser and the test endpoint.
It also turns off the interactive API docs.

## Step 2: Add a reverse proxy

Keep AirScriber on `127.0.0.1` and let a proxy handle the outside world.

### Caddy

```
airband.example.com {
    reverse_proxy 127.0.0.1:47823
}
```

Caddy gets an HTTPS certificate for you.

### Cloudflare Tunnel

```bash
cloudflared tunnel --url http://127.0.0.1:47823
```

A tunnel needs no open ports on your router.

## Step 3: Test from another device

Open the public address on a phone.
The log, radar and audio work.
SETTINGS stays hidden.

<img src="../assets/screenshots/22-mobile.png" alt="AirScriber on a phone" width="320">

## Step 4: Change settings later

Settings stay locked in read-only mode.
Set `read_only = false` and restart AirScriber on the host computer.
Make your changes at <http://127.0.0.1:47823> on that computer.
Then set `read_only = true` and restart again.

## Safety checklist

- `read_only = true` on the public copy
- HTTPS through the proxy
- No port forwarding straight to AirScriber
- A radar center that hides your home address
