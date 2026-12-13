FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN apt-get update && apt-get install -y --no-install-recommends \
        python3 \
        python3-pip \
        python3-tk \
        python3-dbus \
        python3-gi \
        gir1.2-glib-2.0 \
        libgl1 \
        libgl1-mesa-dri \
        libglx-mesa0 \
        libglfw3 \
        libosmesa6 \
        libx11-6 \
        libxcursor1 \
        libxi6 \
        libxinerama1 \
        libxrandr2 \
        fontconfig \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt ./
RUN pip3 install --no-cache-dir --break-system-packages -r requirements.txt

COPY *.py *.xml interface.html ./
COPY docker/ ./docker/
COPY tests/ ./tests/

CMD ["python3", "docker/smoke.py", "--render"]
