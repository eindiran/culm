# bambu-watcher: the `bambu watcher` service, which follows the printer and notifies the
# user. scripts/deploy-watcher.sh builds it on the Docker host and runs it with the
# printer's settings mounted at ~/.config/bambu-tools and the event log's directory at
# ~/.local/state/bambu-tools/watcher, the places the command looks in by default.

FROM python:3.14-slim@sha256:03d49e06b761277805c529646a538515c22d7b1e2240fc62b704b0e027a2ae2e AS base

FROM base AS build
WORKDIR /src
COPY pyproject.toml ./
# The dependencies come from pyproject.toml, so a change to the source alone reuses
# this layer.
RUN python -c "import tomllib; print('\n'.join(tomllib.load(open('pyproject.toml', 'rb'))['project']['dependencies']))" \
        > requirements.txt \
    && pip wheel --no-cache-dir --wheel-dir /wheels -r requirements.txt
COPY README.md ./
COPY src ./src
RUN pip wheel --no-cache-dir --no-deps --wheel-dir /wheels .

FROM base AS runtime
ARG DEBIAN_FRONTEND=noninteractive
# ffmpeg reads the camera frame that goes with an event.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg tini \
    && rm -rf /var/lib/apt/lists/*
RUN --mount=type=bind,from=build,source=/wheels,target=/wheels \
    pip install --no-cache-dir --no-index /wheels/*.whl
# The container runs as the host user that owns the mounted directories, who has no
# entry in the image's passwd file, so HOME is set here.
ENV HOME=/home/watcher \
    PYTHONUNBUFFERED=1
RUN mkdir -p /home/watcher/.config/bambu-tools /home/watcher/.local/state/bambu-tools/watcher \
    && chmod -R a+rwX /home/watcher
USER 65534:65534
# The watcher touches the heartbeat file every 30 s while its loop turns, whether or
# not the printer answers.
HEALTHCHECK --interval=60s --timeout=10s --start-period=30s --retries=3 \
    CMD ["python", "-c", "import os, sys, time; sys.exit(time.time() - os.path.getmtime(os.path.expanduser('~/.local/state/bambu-tools/watcher/heartbeat')) > 120)"]
ENTRYPOINT ["tini", "--", "bambu"]
CMD ["watcher"]
