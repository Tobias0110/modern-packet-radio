# Cross-compile image for the NanoPi spike (task 0035): armhf, Cortex-A7, hard float.
# Debian trixie matches the board image (Armbian trixie); the binaries are linked statically anyway.
# Build:  docker build -t nanopi-spike-cross cpp-spike/
# qemu-user: lets the PC run the static armhf NEON binaries (tests/test_neon_qemu.py, task 0062 item 4c)
# Use:    see cpp-spike/README.md (docker run --rm -v "$PWD/cpp-spike:/work" -u "$(id -u):$(id -g)" nanopi-spike-cross ./build.sh cross)
FROM debian:trixie-slim
ENV DEBIAN_FRONTEND=noninteractive
# armhf multiarch for alsa-lib (task 0063 item 2: i2s_duplex, linked dynamically: Debian ships no libasound.a)
RUN dpkg --add-architecture armhf \
 && apt-get update \
 && apt-get install -y --no-install-recommends \
        g++ gcc binutils bc time bash coreutils \
        g++-arm-linux-gnueabihf gcc-arm-linux-gnueabihf binutils-arm-linux-gnueabihf \
        libeigen3-dev qemu-user libasound2-dev:armhf \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /work
