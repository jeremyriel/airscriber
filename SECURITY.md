# Security policy

## Supported versions

Security fixes go into the latest release.

## Reporting a problem

Please report security problems privately.
Use GitHub's private vulnerability reporting under the Security tab of this repository.
Include the version, the steps to reproduce and the impact you expect.
You should get a reply within a week.

## Hosting safely

AirScriber binds to `127.0.0.1` by default.
Only the computer it runs on can reach it.

Follow these rules before you expose it to a network:

1. Set `read_only = true` in `config.toml`.
2. Put it behind a reverse proxy with HTTPS, such as Caddy, nginx or Cloudflare Tunnel.
3. Keep admin actions on the local machine. AirScriber refuses them from other hosts.

[Tutorial 10](docs/tutorials/10-public-hosting.md) walks through a safe setup.
