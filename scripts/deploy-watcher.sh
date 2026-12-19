#!/usr/bin/env bash
# Deploy the watcher to a Docker host: copy this tree and the printer's settings there,
# build the image on the host and replace the culm-watcher container.
#
# Usage: scripts/deploy-watcher.sh USER@HOST
#
# The settings come from this machine's culm config and land in ~/culm-watcher/config on
# the host. The event log is in ~/culm-watcher/data. The watcher follows the printer that
# a command acts on by default, which has to be a Bambu printer.
set -Eeuo pipefail

target="${1:?usage: scripts/deploy-watcher.sh USER@HOST}"
repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# The printer's backend and address, the files to copy and the photo setting, one per line.
settings=()
while IFS= read -r line; do
    settings+=("${line}")
done < <(
    "${repo}/.venv/bin/python" - <<'PYTHON'
from culm.backends.bambu.connection import DEFAULT_ACCESS_CODE_FILE, DEFAULT_CA_FILE
from culm.config import DEFAULT_CONFIG_FILE, load_config

config = load_config(DEFAULT_CONFIG_FILE.expanduser())
printer = config.entry()
print(printer.backend)
print(printer.host or "")
print(printer.options.get("access_code_file", DEFAULT_ACCESS_CODE_FILE).expanduser())
print(printer.options.get("ca_file", DEFAULT_CA_FILE).expanduser())
print(config.watcher.ntfy_topic_file.expanduser())
print("true" if config.watcher.photo else "false")
print(config.watcher.ntfy_server)
PYTHON
)
backend="${settings[0]:-}"
printer_host="${settings[1]:-}"
access_code_file="${settings[2]:-}"
ca_file="${settings[3]:-}"
topic_file="${settings[4]:-}"
photo="${settings[5]:-}"
ntfy_server="${settings[6]:-}"

if [[ "${backend}" != bambu ]]; then
    echo "deploy-watcher: the default printer of the culm config is not a Bambu printer" \
        "(backend: ${backend:-not read}): this script deploys no other watcher yet" >&2
    exit 1
fi
if [[ -z "${printer_host}" ]]; then
    echo "deploy-watcher: no printer address: set host in the culm config" >&2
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
ca_file = "~/.config/culm/printer.cer"

[watcher]
photo = ${photo}
ntfy_server = "${ntfy_server}"
CONFIG

echo "deploy-watcher: copying revision ${revision} to ${target}"
# The new source and settings go beside the ones in use and take their place once the
# image is built, so a deploy that fails before then leaves the running watcher whole.
ssh "${target}" 'rm -rf ~/culm-watcher/next \
    && mkdir -p ~/culm-watcher/next/src ~/culm-watcher/next/config ~/culm-watcher/data \
    && chmod 700 ~/culm-watcher/next/config'
# The source goes as the files git knows and the new ones it does not ignore. git lists a
# file deleted from the working tree until the deletion is staged, so those are skipped.
(
    cd "${repo}"
    git ls-files -z --cached --others --exclude-standard -- \
        pyproject.toml README.md Dockerfile .dockerignore src \
        | while IFS= read -r -d '' file; do
            if [[ -e "${file}" ]]; then
                printf '%s\0' "${file}"
            fi
        done \
        | COPYFILE_DISABLE=1 tar --no-xattrs --null -T - -czf -
) | ssh "${target}" 'tar -xzf - -C ~/culm-watcher/next/src'
scp -q "${staging}"/* "${target}:culm-watcher/next/config/"

echo "deploy-watcher: building the image and starting the container"
# shellcheck disable=SC2029  # the revision is expanded on this side on purpose
ssh "${target}" "REVISION='${revision}' bash -s" <<'REMOTE'
set -Eeuo pipefail
cd ~/culm-watcher
mounts=(
    --user "$(id -u):$(id -g)"
    -v "${HOME}/culm-watcher/data:/home/watcher/.local/state/culm/watcher"
)
docker build --quiet --label "culm-watcher.revision=${REVISION}" \
    -t "culm-watcher:${REVISION}" next/src
# A watcher that cannot start is found here, while the one in use still runs. With no
# time to run, it reads its settings and the event log and connects to nothing.
docker run --rm "${mounts[@]}" \
    -v "${HOME}/culm-watcher/next/config:/home/watcher/.config/culm:ro" \
    "culm-watcher:${REVISION}" watcher --minutes 0 > /dev/null
# stop lets the watcher finish the event it is handling, where rm -f would kill it. A
# frame and a notification that is tried again can take over a minute.
docker stop -t 90 culm-watcher > /dev/null 2>&1 || true
docker rm culm-watcher > /dev/null 2>&1 || true
rm -rf src config
mv next/src src
mv next/config config
rmdir next
docker tag "culm-watcher:${REVISION}" culm-watcher:current
docker run -d --name culm-watcher --restart unless-stopped --stop-timeout 90 \
    --log-opt max-size=10m --log-opt max-file=3 "${mounts[@]}" \
    -v "${HOME}/culm-watcher/config:/home/watcher/.config/culm:ro" \
    culm-watcher:current > /dev/null
# Images of earlier deploys: other revisions, and builds that lost their tag to this one.
docker images --format '{{.Repository}}:{{.Tag}}' culm-watcher \
    | { grep -v -e ':current$' -e ":${REVISION}\$" || true; } \
    | xargs -r docker rmi > /dev/null
docker image prune --force --filter label=culm-watcher.revision > /dev/null
# docker run returns when the container exists. One that ends at once is started again
# and again, which its restart count shows.
sleep 5
state="$(docker inspect --format '{{.State.Status}} {{.RestartCount}}' culm-watcher)"
if [[ "${state}" != "running 0" ]]; then
    echo "deploy-watcher: the new container does not stay up (${state}):" >&2
    docker logs --tail 20 culm-watcher >&2
    exit 1
fi
docker ps --filter name=culm-watcher --format '{{.Names}}: {{.Status}}, image {{.Image}}'
REMOTE
