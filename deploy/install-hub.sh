#!/bin/sh
# Run inside the Debian LXC, from a trusted checkout. Never changes sshd or networking.
set -eu
if [ "$(id -u)" != 0 ] || [ "$#" != 1 ]; then
    echo 'Usage (root): deploy/install-hub.sh /path/to/livebox.pub' >&2
    exit 64
fi
key=$(awk 'NR == 1 && $1 == "ssh-ed25519" {print $1, $2}' "$1")
printf '%s\n' "$key" | ssh-keygen -lf - >/dev/null
command -v uv >/dev/null
cd "$(dirname "$0")/.."
app=/opt/mcp/livebox
conf=/etc/mcp/livebox
user=mcp-livebox
if id "$user" >/dev/null 2>&1 || [ -e "$app" ] || [ -e "$conf" ] || [ -e "/home/$user" ]; then
    echo 'Existing account or installation; refusing to overwrite.' >&2
    exit 1
fi
install -d -m 755 "$app"
install -m 644 livebox_mcp.py livebox_admin.py livebox_credentials.py livebox_transport.py \
    livebox_system.py livebox_network.py livebox_firewall.py pyproject.toml uv.lock README.md LICENSE "$app/"
install -m 755 deploy/livebox-stdio "$app/stdio"
# Use Debian's Python, not an interpreter stored in root's private home directory.
uv sync --project "$app" --python /usr/bin/python3 --no-python-downloads --no-editable --no-dev --locked
useradd --system --user-group --no-create-home --home-dir "/home/$user" --shell /bin/sh "$user"
install -d -m 750 -g "$user" "$conf" "/home/$user" "/home/$user/.ssh"
printf 'restrict,command="%s/stdio" %s\n' "$app" "$key" > "/home/$user/.ssh/authorized_keys"
chmod 644 "/home/$user/.ssh/authorized_keys"
echo "Installed. Create $conf/password as root:$user mode 0640 for authenticated diagnostics."
