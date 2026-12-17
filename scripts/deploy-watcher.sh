#!/usr/bin/env bash
# Deploy the watcher to a Docker host: copy this tree and the printer's settings there,
# build the image on the host and replace the bambu-watcher container.
#
# Usage: scripts/deploy-watcher.sh USER@HOST
#
# The settings come from this machine's bambu config: the printer's address, the access
# code, Bambu's CA certificates, the ntfy topic and the watcher's photo setting. They
# land in ~/bambu-watcher/config on the host; the event log is in ~/bambu-watcher/data.
set -Eeuo pipefail

target="${1:?usage: scripts/deploy-watcher.sh USER@HOST}"
repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# The printer's address, the files to copy and the photo setting, one per line.
settings=()
while IFS= read -r line; do
    settings+=("${line}")
done < <(
    "${repo}/.venv/bin/python" - <<'PYTHON'
from bambu_tools.config import DEFAULT_CONFIG_FILE, load_config

config = load_config(DEFAULT_CONFIG_FILE.expanduser())
print(config.host or "")
print(config.access_code_file.expanduser())
print(config.ca_file.expanduser())
print(config.watcher.ntfy_topic_file.expanduser())
print("true" if config.watcher.photo else "false")
PYTHON
)
printer_host="${settings[0]}"
access_code_file="${settings[1]}"
ca_file="${settings[2]}"
topic_file="${settings[3]}"
photo="${settings[4]}"

if [[ -z "${printer_host}" ]]; then
    echo "deploy-watcher: no printer address: set host in the bambu config" >&2
    exit 1
fi
for file in "${access_code_file}" "${ca_file}"; do
    if [[ ! -r "${file}" ]]; then
        echo "deploy-watcher: cannot read ${file}" >&2
        exit 1
    fi
done

revision="$(git -C "${repo}" rev-parse --short HEAD)"
if [[ -n "$(git -C "${repo}" status --porcelain)" ]]; then
    revision="${revision}-dirty"
fi

staging="$(mktemp -d)"
trap 'rm -rf "${staging}"' EXIT
cp "${access_code_file}" "${staging}/access_code"
cp "${ca_file}" "${staging}/printer.cer"
if [[ -r "${topic_file}" ]]; then
    cp "${topic_file}" "${staging}/ntfy_topic"
else
    echo "deploy-watcher: no ${topic_file}: the watcher will log events and send nothing" >&2
fi
cat > "${staging}/config.toml" <<CONFIG
host = "${printer_host}"
ca_file = "~/.config/bambu-tools/printer.cer"

[watcher]
photo = ${photo}
CONFIG

echo "deploy-watcher: copying revision ${revision} to ${target}"
ssh "${target}" 'rm -rf ~/bambu-watcher/src ~/bambu-watcher/config \
    && mkdir -p ~/bambu-watcher/src ~/bambu-watcher/config ~/bambu-watcher/data \
    && chmod 700 ~/bambu-watcher/config'
# The source goes as the files git knows and the new ones it does not ignore.
git -C "${repo}" ls-files -z --cached --others --exclude-standard -- \
    pyproject.toml README.md Dockerfile .dockerignore src \
    | COPYFILE_DISABLE=1 tar --no-xattrs -C "${repo}" --null -T - -czf - \
    | ssh "${target}" 'tar -xzf - -C ~/bambu-watcher/src'
scp -q "${staging}"/* "${target}:bambu-watcher/config/"

echo "deploy-watcher: building the image and starting the container"
# shellcheck disable=SC2029  # the revision is expanded on this side on purpose
ssh "${target}" "REVISION='${revision}' bash -s" <<'REMOTE'
set -Eeuo pipefail
cd ~/bambu-watcher
docker build --quiet --label "bambu-watcher.revision=${REVISION}" \
    -t "bambu-watcher:${REVISION}" -t bambu-watcher:current src
docker rm -f bambu-watcher > /dev/null 2>&1 || true
docker run -d --name bambu-watcher --restart unless-stopped \
    --user "$(id -u):$(id -g)" \
    -v "${HOME}/bambu-watcher/config:/home/watcher/.config/bambu-tools:ro" \
    -v "${HOME}/bambu-watcher/data:/home/watcher/.local/state/bambu-tools/watcher" \
    bambu-watcher:current > /dev/null
# Images of earlier deploys: other revisions, and builds that lost their tag to this one.
docker images --format '{{.Repository}}:{{.Tag}}' bambu-watcher \
    | { grep -v -e ':current$' -e ":${REVISION}\$" || true; } \
    | xargs -r docker rmi > /dev/null
docker image prune --force --filter label=bambu-watcher.revision > /dev/null
docker ps --filter name=bambu-watcher --format '{{.Names}}: {{.Status}}, image {{.Image}}'
REMOTE
