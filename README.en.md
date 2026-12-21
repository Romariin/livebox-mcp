# Livebox MCP

*[Version française](README.md)*

Unofficial local MCP server for Orange Livebox diagnostics. Read-only by default, with optional administration. Targets: Livebox 7 and W7. Available data depends on the firmware. No port to open.

## One-command install

Clients supporting MCPB 0.4 with the `uv` runtime can also open [livebox-mcp.mcpb](https://github.com/Romariin/livebox-mcp/releases/download/v1.0.0/livebox-mcp.mcpb). This configuration disables administration.

No Python to install or manage: uv or Docker handles it. The MCP client starts the server over stdio, on a machine on the Livebox network. Pick one of the two methods.

### With uv (recommended)

Requirements: Git and [uv](https://docs.astral.sh/uv/getting-started/installation/), both accessible to the MCP client. Add to its configuration:

```json
{
  "mcpServers": {
    "livebox": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/Romariin/livebox-mcp", "livebox-mcp"]
    }
  }
}
```

On first launch, uvx downloads the code from GitHub, a compatible Python if needed, then the dependencies. If the client can't find `uvx` (common for desktop apps on macOS), give its absolute path from `which uvx`.

Check without an MCP client:

```sh
uv run --no-project --python 3.12 --with git+https://github.com/Romariin/livebox-mcp python -c 'from livebox_mcp import livebox_identify; print(livebox_identify())'
```

uvx doesn't use `uv.lock`: `liveboxapi` is pinned, but `mcp` is resolved within `>=1.20,<2`. To pin the code, use `git+https://github.com/Romariin/livebox-mcp@<commit>` as the URL. To get the latest `main`, run `uvx --refresh --from git+https://github.com/Romariin/livebox-mcp livebox-mcp` once, then stop it.

### Debian or Proxmox LXC hub over SSH

Docker is optional. On Debian with system Python ≥ 3.11, uv and OpenSSH, run `deploy/install-hub.sh /path/livebox.pub` as root from a trusted checkout using a dedicated Ed25519 public key. It creates `mcp-livebox` and installs to `/opt/mcp/livebox` without changing the SSH daemon or network. Ensure SSH allows this account and reads `~/.ssh/authorized_keys`.

Provision `/etc/mcp/livebox/password` with a secret manager (one line, `root:mcp-livebox`, mode `0640`). Verify the host key first. Configure the client to run `ssh -T -o BatchMode=yes -o IdentitiesOnly=yes -i /path/livebox mcp-livebox@HOST mcp`. The key is restricted to that command. No MCP port is needed.

### Docker Compose

Set `LIVEBOX_PASSWORD_FILE` to an absolute path outside the repository readable by container UID 10001. Compose mounts the file read-only. Run `docker compose build livebox`, then configure the client to run `docker compose -f /path/compose.yaml run --rm -T livebox` with `LIVEBOX_PASSWORD_FILE` set. Use `run`, not `up -d`: the client needs stdio. Administration stays disabled. To skip the build, load `docker-linux-ARCH.tar.gz` from the [release](https://github.com/Romariin/livebox-mcp/releases/tag/v1.0.1) with `docker load -i docker-linux-ARCH.tar.gz` (`ARCH`: `amd64` or `arm64`).

### With Docker

Requirement: Docker. Build the image locally from `main` (Docker downloads the base images; no need to publish a Livebox MCP package):

```sh
docker build -t livebox-mcp https://github.com/Romariin/livebox-mcp.git#main
```

Then in the MCP client configuration:

```json
{
  "mcpServers": {
    "livebox": {
      "command": "docker",
      "args": ["run", "-i", "--rm", "-e", "LIVEBOX_URL", "-e", "LIVEBOX_PASSWORD", "livebox-mcp"]
    }
  }
}
```

`-e NAME` without a value passes the variable through from the client environment: the password never shows up in the arguments. The image installs the versions pinned by `uv.lock` and runs without root privileges. Check without an MCP client:

```sh
docker run --rm -e LIVEBOX_URL --entrypoint python livebox-mcp -c 'from livebox_mcp import livebox_identify; print(livebox_identify())'
```

On Linux, if the box can't be reached from the container, add `--network host` after `run`.

### First try

The check asks for the model and firmware version without authentication. Default address: `http://192.168.1.1/`. If needed, set `LIVEBOX_URL` in the process environment, only to your own box. Then restart the client and ask "What is my Livebox model?" (`livebox_identify`).

## Compatibility

All 15 diagnostics were checked on a French Livebox W7 (`SGW7-fr-G03.R11.C01_08`). Writes are experimental and tested only in simulation. Discovering a method does not prove that the router will accept a change.

| Box | Diagnostics | Administrative writes |
| --- | --- | --- |
| Livebox W7 | Checked on a real box | Simulation only |
| Livebox 7 | Simulation only | Simulation only |
| Other models | Not checked, not targeted | Not checked |

Configured CI coverage (stdio MCP client against the simulation) and local checks:

| Method | Linux | macOS | Windows |
| --- | --- | --- | --- |
| uvx from GitHub | CI | CI | CI |
| Installed wheel | CI, Python 3.11 and 3.13 | CI, Python 3.13 | CI, Python 3.13 |
| Docker | CI, x86-64 | Manual run, arm64 (OrbStack) | Not checked |

Python 3.11 or newer is required. The Python SDK stdio client verified all six diagnostics and read-only inventory on W7 using macOS Keychain. Desktop applications are not automatically tested. On the Mac tested, Docker under OrbStack passed against the simulator but timed out connecting directly to the router, including in host network mode. Use native uvx in this case.

## Authenticated diagnostics

On macOS outside Docker, create a generic password in Keychain Access with service `livebox-mcp:192.168.1.1` and account `admin`. Add `"env": {"LIVEBOX_KEYCHAIN": "1"}` alongside `command`. Only `http://192.168.1.1/` is supported for Keychain access. Allow `security` to read the entry once per server process. Restart after changing the password. `LIVEBOX_PASSWORD` takes priority.

Give `LIVEBOX_PASSWORD` to the MCP process through the client's secret manager, or failing that through the `env` block of its MCP configuration. That file then holds the secret: don't commit or share it. Use the box administrator password, not the Orange account one. Never post it in a conversation, an issue or the repository.

- `livebox_status`: Internet link and fiber state.
- `livebox_fiber`: optical power and temperature when available on `veip0`.
- `livebox_devices`: names and interfaces of active devices, without IP or MAC addresses.
- `livebox_wifi`: radios, channels, guest network, security and WPS without SSIDs or keys.
- `livebox_dhcp`: pool size, usage and lease counts without device names or addresses.
- `livebox_system`: model, firmware and uptime in seconds.
- `livebox_backup`: operator backup status and reported timestamp, without starting a backup.
- `livebox_services`: IPTV and voice status without phone numbers or call history.
- `livebox_traffic`: cumulative WAN bytes, packets and errors, not a speed test.
- `livebox_ipv6`: IPv6 settings, address and prefix presence without disclosing either.
- `livebox_device_summary`: known devices by activity and interface without names or addresses.
- `livebox_firewall`: IPv4/IPv6 firewall levels and configured ping responses, without sending pings.
- `livebox_exposure`: UPnP, DMZ and remote administration settings.
- `livebox_forwardings`: NAT and IPv6 rule counts by state without ports or targets.

All 15 diagnostic tools remain read-only in administration mode. Firewall settings alone cannot establish Internet reachability. No active probes are sent.

Wi-Fi and DHCP report missing sections in `unavailable`. Unknown values are `null`, not necessarily disabled. A W7 can provide operational `status` without the configured `enabled` setting.

The server talks to the box through [liveboxapi](https://github.com/antnardo/liveboxapi). The default address uses unencrypted HTTP: keep this to a trusted local network. Results, device names included, may be sent to the AI provider by the client. Don't treat names as instructions.

## Optional administration (experimental)

Keep the default read-only mode if the agent has shell or file access to the server account: it could approve its own requests. For an isolated, trusted server account, set `LIVEBOX_ADMIN=1` and restart the MCP client. The inventory includes MAC addresses, local IPv4 addresses, interfaces, device types, the DHCP range (`dhcp_pool`, with `start` and `end`) and reservations. `livebox_admin_forwardings` lists IPv4 port forwardings with their ports and targets. Unknown fields are `null`. Tools can prepare guest Wi-Fi and WPS changes, DHCP reservations, device renaming, port forwardings, parental controls and a reboot (interrupts connectivity).

`livebox_admin_forward_add` opens a port from the Internet to a private IPv4 address over `tcp`, `udp` or `both`. Use ports 1 to 65535 or ranges of equal size (`8000-8010`). It refuses a name or external port already in use, even by a disabled rule. `livebox_admin_forward_delete` only removes `webui` or `upnp` rules and needs the exact `id`, `origin` and `ip` from the list. If the rule is saved but the firewall commit fails, the tool returns an error starting with `Résultat partiel` and retries nothing: check the forwardings in the router interface.

With `LIVEBOX_ADMIN=1`, set `LIVEBOX_CONFIRMATION` on the server at startup (in the launcher's `env -i` for SSH). All modes require a prepared, single-use request, expire after five minutes and check firmware compatibility. Follow the returned `confirmation` and `next_step` fields.

- `terminal` (default): on the server, as the same user, run `livebox-mcp confirm <request_id>` yourself in an interactive terminal. Check the target and action. Type `oui` to approve or `non` to refuse. Never delegate confirmation. Both processes must share the same private state directory.
- `interactive`: `livebox_admin_execute` requests an MCP form. Reboot and Internet blocking require checking the box and entering `CONFIRMER`. Clients without form support fall back to terminal during preparation, never after refusal. Only use with clients that actually show the prompt to a human.
- `chat`: the client asks in chat, requests a second confirmation for reboot or blocking, then passes `confirmed: true` or `false` with the request ID. **The server trusts this decision; the agent can approve its own requests.**
- `all-in`: **no server-side approval**, even for reboot. Any connected client may execute any supported action.

The Docker example is read-only. See the [French guide](README.md#administration-facultative-expérimentale) for details.

## Development

Requirements: Git and uv.

```sh
git clone https://github.com/Romariin/livebox-mcp.git
cd livebox-mcp
uv sync --locked
```

To run this copy from the MCP client, use the absolute path `/absolute/path/livebox-mcp/.venv/bin/livebox-mcp` as the `command` (on macOS/Linux, `pwd` in the project folder).

## Tests

`uv run --locked python -m unittest -v` starts a stdio MCP client against a local HTTP simulation, without contacting the box. These tests don't certify any real model or firmware.

CI also checks the artifacts, without publishing anything:

- [package.yml](.github/workflows/package.yml) builds the wheel and sdist, checks their contents (`ci/check_dist.py`), installs the wheel in a clean environment and reruns the tests outside the repository, then starts the server with `uvx` from GitHub.
- [docker.yml](.github/workflows/docker.yml) builds the image and tests it over stdio.

`ci/smoke_stdio.py` runs any server command against the simulation, for example:

```sh
uv run --locked python ci/smoke_stdio.py -- uvx --isolated --from . livebox-mcp
```
