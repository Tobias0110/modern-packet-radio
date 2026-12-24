# Simulation container for modern-packet-radio. Key-only SSH, non-root user, no hardware.
FROM python:3.12-slim-bookworm

ARG SIM_UID=1000
ARG SIM_GID=1000
ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
        openssh-server rsync git tmux procps htop less ca-certificates \
        build-essential cmake \
    && rm -rf /var/lib/apt/lists/* \
    && mkdir -p /run/sshd

# Unprivileged user. Password field '*' (not '!'): sshd rejects '!' accounts as locked even for key login when UsePAM is off.
RUN groupadd -g ${SIM_GID} sim \
    && useradd -m -u ${SIM_UID} -g ${SIM_GID} -s /bin/bash sim \
    && usermod -p '*' sim \
    && mkdir -p /work && chown sim:sim /work

# Python environment owned by sim, so Claude Code can pip install into it (no root needed).
COPY requirements-container.txt /tmp/requirements-container.txt
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir -r /tmp/requirements-container.txt \
    && chown -R sim:sim /opt/venv

# One BLAS/FFT thread per process: the simulations parallelise with ProcessPoolExecutor, extra threads only oversubscribe.
ENV VIRTUAL_ENV=/opt/venv \
    PATH=/opt/venv/bin:$PATH \
    OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 \
    PYTHONUNBUFFERED=1 MPLBACKEND=Agg

# sshd sessions do not inherit Docker ENV: set the same for login and non-login shells.
RUN printf '%s\n' \
      'export VIRTUAL_ENV=/opt/venv' \
      'export PATH=/opt/venv/bin:$PATH' \
      'export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 PYTHONUNBUFFERED=1 MPLBACKEND=Agg' \
      > /etc/sim-env.sh \
    && echo '[ -f /etc/sim-env.sh ] && . /etc/sim-env.sh' | cat - /home/sim/.bashrc > /tmp/bashrc.new \
    && mv /tmp/bashrc.new /home/sim/.bashrc && chown sim:sim /home/sim/.bashrc \
    && echo '. /etc/sim-env.sh' > /home/sim/.profile && chown sim:sim /home/sim/.profile

COPY sshd_config /etc/ssh/sshd_config
COPY entrypoint.sh /usr/local/bin/entrypoint.sh
COPY job /usr/local/bin/job
RUN chmod 755 /usr/local/bin/entrypoint.sh /usr/local/bin/job

WORKDIR /work
EXPOSE 22
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
