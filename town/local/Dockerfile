# Local "In this town" studio: the same engine, Blender and voice as the bot's
# image, for making videos by hand from Claude Code on this machine
# (town/local/town.sh). Build from the repository root:
#   docker build -f town/local/Dockerfile -t in-this-town .
FROM python:3.12-slim
ARG BLENDER_VERSION=5.2.5
ARG BLENDER_SHA256=6a93f1316ea794dec3027129fbc05f48b368184be25a8f993dd0301a6020a204
ARG TOWN_ENGINE_COMMIT=709befbdfc002d8065014fffa1e86fe174f5b930
ARG KOKORO_URL=https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0
ARG KOKORO_ONNX_SHA256=7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5
ARG KOKORO_VOICES_SHA256=bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg git curl ca-certificates xz-utils \
        libegl1 libgl1 libgl1-mesa-dri libglu1-mesa libvulkan1 mesa-vulkan-drivers \
        libx11-6 libxi6 libxxf86vm1 libxfixes3 libxrender1 libxkbcommon0 libxkbcommon-x11-0 libsm6 libice6 \
        libxext6 libxrandr2 libxinerama1 libxcursor1 libwayland-client0 libwayland-egl1 libwayland-cursor0 \
        libdecor-0-0 libdbus-1-3 libfontconfig1 libfreetype6 build-essential \
    && pip install --no-cache-dir numpy scipy opencv-python-headless soundfile pocketsphinx edge-tts kokoro-onnx==0.6.1 \
    && apt-get purge -y build-essential && apt-get autoremove -y && rm -rf /var/lib/apt/lists/* \
    && curl -fsSL --retry 3 -o /tmp/blender.tar.xz \
         "https://download.blender.org/release/Blender${BLENDER_VERSION%.*}/blender-${BLENDER_VERSION}-linux-x64.tar.xz" \
    && echo "${BLENDER_SHA256}  /tmp/blender.tar.xz" | sha256sum -c - \
    && mkdir /opt/blender && tar -xJf /tmp/blender.tar.xz -C /opt/blender --strip-components=1 && rm /tmp/blender.tar.xz \
    && mkdir -p /opt/kokoro \
    && curl -fsSL --retry 3 -o /opt/kokoro/kokoro-v1.0.onnx "${KOKORO_URL}/kokoro-v1.0.onnx" \
    && curl -fsSL --retry 3 -o /opt/kokoro/voices-v1.0.bin "${KOKORO_URL}/voices-v1.0.bin" \
    && printf '%s  %s\n' "${KOKORO_ONNX_SHA256}" /opt/kokoro/kokoro-v1.0.onnx "${KOKORO_VOICES_SHA256}" /opt/kokoro/voices-v1.0.bin \
       | sha256sum -c - \
    && git init -q /opt/town-engine && cd /opt/town-engine \
    && git fetch -q --depth 1 https://github.com/CocajolaOffical/town-story-engine.git "${TOWN_ENGINE_COMMIT}" \
    && git checkout -q FETCH_HEAD && rm -rf .git .claude bounce/clips && mkdir -p bounce/clips
ENV KOKORO_DIR=/opt/kokoro
COPY town/engine-overlay/ /opt/town-engine/
RUN printf '%s\n' '{"voice": {"provider": "kokoro", "kokoro_voice": "am_adam", "speed": 0.83, "pitch": 1.52, "edge_voice": "en-US-GuyNeural"}, "blender": "/opt/blender/blender", "render_jobs": 2}' \
       > /opt/town-engine/settings.json \
    && chmod -R a+rX,go-w /opt/town-engine /opt/blender /opt/kokoro \
    && useradd -m -u 1000 town
USER town
WORKDIR /workspace
