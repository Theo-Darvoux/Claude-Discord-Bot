# Claude Code + the official Discord channel plugin, on Claude Sonnet 5.5 (default)
# or Haiku 5.5 (the /model Discord command, see entrypoint.sh).
#
# The image holds a pre-built home directory (plugin installed, dependencies
# fetched, onboarding done) in /opt/home-template. At runtime /home/node is an
# empty tmpfs and the entrypoint copies the template into it, so the root
# filesystem can stay read-only and nothing survives a restart.

FROM oven/bun:1.3.1 AS bun

FROM node:22.20.0-bookworm-slim

ARG CLAUDE_CODE_VERSION=2.1.326

# bubblewrap + socat: Claude Code's Bash sandbox on Linux.
# openssh-client: the Discord plugin's ssh_exec tool (VM_SSH_* in .env).
# nftables: firewall.sh keeps the container off private and local networks.
# iputils-ping, traceroute, bind9-dnsutils, whois: the plugin's net_probe tool
# (ICMP and raw DNS cannot go through the Bash sandbox's proxy).
# The rest is a small toolbox for the bot's own work in /workspace.
# fontconfig + fonts: text on images (meme.py, Pillow, ffmpeg drawtext).
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        bubblewrap socat ca-certificates git jq curl procps openssh-client \
        nftables iputils-ping traceroute bind9-dnsutils whois netbase \
        python3 python3-pip python3-venv ffmpeg \
        fontconfig fonts-dejavu-core fonts-liberation2 \
    && rm -rf /var/lib/apt/lists/* \
    && cp /usr/bin/ping /usr/bin/ping.new && mv -f /usr/bin/ping.new /usr/bin/ping
# ^ The copy drops ping's cap_net_raw file capability: with no-new-privileges
# and no capabilities, executing a file that has one fails ("Operation not
# permitted"). Without it, ping uses unprivileged ICMP sockets
# (net.ipv4.ping_group_range, open to every group in Docker containers).

# Pillow for image work in the sandbox (`import PIL`), plus meme fonts from
# Google Fonts (OFL): Anton (Impact look-alike, the classic meme font),
# Oswald, Comic Neue, Bangers. Read by meme.py and visible to fc-list.
RUN pip3 install --no-cache-dir --break-system-packages pillow \
    && mkdir -p /opt/fonts \
    && for f in anton/Anton-Regular.ttf oswald/Oswald%5Bwght%5D.ttf comicneue/ComicNeue-Bold.ttf bangers/Bangers-Regular.ttf; do \
         curl -fsSL --retry 3 -o "/opt/fonts/$(basename "$f" | sed 's/%5B.*%5D/-Variable/')" "https://github.com/google/fonts/raw/main/ofl/$f" || exit 1; \
       done \
    && chmod -R a+rX /opt/fonts \
    && ln -s /opt/fonts /usr/share/fonts/truetype/claude-bot \
    && fc-cache -f >/dev/null

# instagrapi: Instagram's private API, for the Instagram channel plugin's
# worker (marketplace/plugins/instagram/worker.py). Pinned: Instagram changes
# its private API often; bump it and rebuild when logins or polling break.
ARG INSTAGRAPI_VERSION=3.2.26
RUN pip3 install --no-cache-dir --break-system-packages "instagrapi==${INSTAGRAPI_VERSION}"

# Meme templates: imgflip's 100 most used, baked in so the sandbox needs no
# network for them (`python3 /opt/bot/meme.py list`).
COPY meme.py /opt/bot/meme.py
RUN chmod 0755 /opt/bot/meme.py \
    && python3 /opt/bot/meme.py fetch-templates /opt/memes \
    && chmod -R a+rX /opt/memes

# yt-dlp + ffmpeg: lets the bot "watch" video links (metadata, subtitles,
# frames). YouTube needs a JavaScript runtime for its challenges: yt-dlp only
# enables deno by default, so point it at node. If YouTube breaks it, the bot
# can update it at runtime with `pip install --user -U yt-dlp` (PyPI is
# reachable from the sandbox).
RUN pip3 install --no-cache-dir --break-system-packages "yt-dlp[default,curl-cffi]" \
    && printf '%s\n' '--js-runtimes node' > /etc/yt-dlp.conf

# faster-whisper: speech-to-text for videos and voice messages
# (/opt/bot/transcribe.py). The model is downloaded at build time so the
# sandbox does not need to reach Hugging Face. "small" (int8 on CPU) is a good
# fit for French within the container's 2 CPUs / 2 GB.
ARG WHISPER_MODEL=small
ENV WHISPER_MODEL_DIR=/opt/whisper/${WHISPER_MODEL}
RUN pip3 install --no-cache-dir --break-system-packages faster-whisper \
    && python3 -c "from huggingface_hub import snapshot_download; snapshot_download('Systran/faster-whisper-${WHISPER_MODEL}', local_dir='${WHISPER_MODEL_DIR}')" \
    && rm -rf "${WHISPER_MODEL_DIR}/.cache" /root/.cache \
    && chmod -R a+rX /opt/whisper

# "In this town" videos (town/, skill in-this-town): Town Story Engine (MIT,
# github.com/CocajolaOffical/town-story-engine, pinned) + Blender 5.2 LTS.
# The engine is read-only in /opt/town-engine; claude-bot's changes are laid
# over it from town/engine-overlay (town/sync-overlay.sh). Blender renders on
# the host's Intel/AMD GPU through Mesa (EGL, no display): /dev/dri in
# compose.yaml. Only the Discord plugin's town_render tool runs Blender; the
# Bash sandbox runs the light steps (story check, voice, staging check).
ARG BLENDER_VERSION=5.2.5
ARG BLENDER_SHA256=6a93f1316ea794dec3027129fbc05f48b368184be25a8f993dd0301a6020a204
ARG TOWN_ENGINE_COMMIT=709befbdfc002d8065014fffa1e86fe174f5b930
# Narrator: Kokoro TTS (Apache-2.0, local and offline, no key) voice am_adam,
# sped up like a tape (closest to the hits' voice; edge-tts stays the fallback).
ARG KOKORO_URL=https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0
ARG KOKORO_ONNX_SHA256=7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5
ARG KOKORO_VOICES_SHA256=bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        libegl1 libgl1 libgl1-mesa-dri libglu1-mesa libvulkan1 mesa-vulkan-drivers \
        libx11-6 libxi6 libxxf86vm1 libxfixes3 libxrender1 libxkbcommon0 libxkbcommon-x11-0 libsm6 libice6 \
        libxext6 libxrandr2 libxinerama1 libxcursor1 libwayland-client0 libwayland-egl1 libwayland-cursor0 \
        libdecor-0-0 libdbus-1-3 libfontconfig1 libfreetype6 xz-utils build-essential python3-dev \
    && pip3 install --no-cache-dir --break-system-packages numpy scipy opencv-python-headless soundfile pocketsphinx edge-tts kokoro-onnx==0.6.1 \
    && apt-get purge -y build-essential python3-dev && apt-get autoremove -y && rm -rf /var/lib/apt/lists/* \
    && curl -fsSL --retry 3 -o /tmp/blender.tar.xz \
         "https://download.blender.org/release/Blender${BLENDER_VERSION%.*}/blender-${BLENDER_VERSION}-linux-x64.tar.xz" \
    && echo "${BLENDER_SHA256}  /tmp/blender.tar.xz" | sha256sum -c - \
    && mkdir /opt/blender && tar -xJf /tmp/blender.tar.xz -C /opt/blender --strip-components=1 && rm /tmp/blender.tar.xz \
    && ln -s /opt/blender/blender /usr/local/bin/blender \
    && git init -q /opt/town-engine && cd /opt/town-engine \
    && git fetch -q --depth 1 https://github.com/CocajolaOffical/town-story-engine.git "${TOWN_ENGINE_COMMIT}" \
    && git checkout -q FETCH_HEAD && rm -rf .git .claude bounce/clips && mkdir -p bounce/clips \
    && mkdir -p /opt/kokoro \
    && curl -fsSL --retry 3 -o /opt/kokoro/kokoro-v1.0.onnx "${KOKORO_URL}/kokoro-v1.0.onnx" \
    && curl -fsSL --retry 3 -o /opt/kokoro/voices-v1.0.bin "${KOKORO_URL}/voices-v1.0.bin" \
    && printf '%s  %s\n' "${KOKORO_ONNX_SHA256}" /opt/kokoro/kokoro-v1.0.onnx "${KOKORO_VOICES_SHA256}" /opt/kokoro/voices-v1.0.bin \
       | sha256sum -c -
ENV KOKORO_DIR=/opt/kokoro
COPY town/engine-overlay/ /opt/town-engine/
COPY town/town.py town/render.py /opt/town/
COPY town/skill/in-this-town /opt/town/skill
RUN printf '%s\n' '{"voice": {"provider": "kokoro", "kokoro_voice": "am_adam", "speed": 0.83, "pitch": 1.52, "edge_voice": "en-US-GuyNeural"}, "blender": "/opt/blender/blender", "render_jobs": 2}' \
       > /opt/town-engine/settings.json \
    && chmod -R a+rX,go-w /opt/town-engine /opt/town /opt/blender /opt/kokoro \
    && chmod 0755 /opt/town/town.py /opt/town/render.py

COPY --from=bun /usr/local/bin/bun /usr/local/bin/bun

RUN npm install -g --no-fund --no-audit "@anthropic-ai/claude-code@${CLAUDE_CODE_VERSION}" \
    && npm cache clean --force

# Execute-only binaries: the kernel marks a process "non-dumpable" when its
# executable is not readable by the user running it. Then another process of
# the same user cannot read its /proc/<pid>/environ, mem or fd, nor ptrace it.
# Claude (OAuth token in memory) and bun (Discord MCP server, bot token in
# memory) stay out of reach of the commands Claude runs in its sandbox, which
# can see the container's /proc (enableWeakerNestedSandbox, see
# managed-settings.json).
# ssh too: while ssh_exec runs, it holds the VM's private key in memory.
RUN chmod 0711 /usr/local/lib/node_modules/@anthropic-ai/claude-code/bin/claude.exe /usr/local/bin/bun /usr/bin/ssh

# Policy files are owned by root and read-only for the bot user.
COPY managed-settings.json /etc/claude-code/managed-settings.json
COPY guard-reply.sh guard-account.py entrypoint.sh firewall.sh statusline.sh build-access.sh suppress-embeds.py require-reply.py transcribe.py watch.py meme.py /opt/bot/
COPY system-prompt.md /opt/bot/system-prompt.md
# Local marketplace holding the Discord plugin (official plugin + interactive
# components, see marketplace/plugins/discord/server.ts). Claude Code runs a
# directory marketplace's plugin from its source folder, and the plugin's
# start script runs `bun install` there, so it lives in the home directory
# (copied to a writable tmpfs at startup) rather than in the read-only image.
COPY --chown=node:node marketplace /home/node/claude-bot-marketplace
RUN chmod 0644 /etc/claude-code/managed-settings.json /opt/bot/system-prompt.md \
    && chmod 0755 /opt/bot/*.sh /opt/bot/*.py \
    && mkdir -p /workspace /opt/home-template /var/lib/claude-bot \
    && chown node:node /workspace /opt/home-template /var/lib/claude-bot \
    && chmod 0700 /workspace /var/lib/claude-bot

ENV DISABLE_AUTOUPDATER=1 \
    DISCORD_ACCESS_MODE=static

USER node
WORKDIR /workspace

# Install the plugin from the local marketplace and pre-fetch its Node
# dependencies so the MCP server starts without hitting the npm registry.
# The Instagram plugin is installed too; it stays idle (no tools) unless
# INSTAGRAM_* is set in .env (entrypoint.sh).
RUN claude plugin marketplace add "$HOME/claude-bot-marketplace" \
    && claude plugin install discord@claude-bot \
    && claude plugin install instagram@claude-bot \
    && plugin_dir="$(jq -r '.plugins["discord@claude-bot"][0].installPath' "$HOME/.claude/plugins/installed_plugins.json")" \
    && for d in "$plugin_dir" "$HOME/claude-bot-marketplace/plugins/discord"; do \
         test -f "$d/server.ts" && (cd "$d" && bun install --no-summary) && test -d "$d/node_modules/discord.js" || exit 1; \
       done \
    && plugin_dir="$(jq -r '.plugins["instagram@claude-bot"][0].installPath' "$HOME/.claude/plugins/installed_plugins.json")" \
    && for d in "$plugin_dir" "$HOME/claude-bot-marketplace/plugins/instagram"; do \
         test -f "$d/worker.py" && (cd "$d" && bun install --no-summary) && test -d "$d/node_modules/@modelcontextprotocol/sdk" || exit 1; \
       done \
    && python3 -c "import instagrapi"

# Skip the first-run dialogs: onboarding, and trust for the empty workspace.
# The in-this-town skill, as a personal skill of the bot user.
RUN mkdir -p "$HOME/.claude/skills" && cp -r /opt/town/skill "$HOME/.claude/skills/in-this-town"

RUN cfg="$HOME/.claude.json"; [ -f "$cfg" ] || echo '{}' > "$cfg"; \
    jq '.hasCompletedOnboarding = true | .projects["/workspace"].hasTrustDialogAccepted = true | .projects["/workspace"].hasCompletedProjectOnboarding = true' \
       "$cfg" > "$cfg.tmp" && mv "$cfg.tmp" "$cfg" \
    && cp -a "$HOME/." /opt/home-template/

# firewall.sh starts as root, loads the nftables rules, then runs
# entrypoint.sh as node with no capabilities left.
USER root
ENTRYPOINT ["/opt/bot/firewall.sh"]
