# The tools `make rerun` needs (scripts/rerun.py), as CI's test workflow installs them
# (scripts/versions.txt): Ubuntu 24.04, its sigrok-cli 0.7.2, tshark and rtl_433 from apt,
# Python 3.11 with test/requirements.txt, Icarus Verilog 13.0 built from its release tag, and
# the outside judges' decoders at the commits test/cosim/outside_decoders.sh pins.
#
# Ubuntu, not Debian 12, because sigrok's decoders run on the Python libsigrokdecode embeds:
# 3.12 on Ubuntu 24.04, 3.11 on Debian 12. libsigrokdecode 0.5.3 drops one reference too many
# to Python's True or False; on 3.12 those are immortal and nothing happens, while on 3.11 the
# graycode decoder (the quadrature judge) aborts at exit with "Fatal Python error:
# bool_dealloc", after its output. The tests run on a separate Python 3.11, as CI's
# setup-python gives them.
#
#   docker build -f .devcontainer/Dockerfile -t escapement-rerun .
#   docker run --rm -v "$PWD:/work" -w /work escapement-rerun make rerun
#
# A GitHub Codespace builds the same image from .devcontainer/devcontainer.json.
FROM ubuntu:24.04@sha256:541f4bc68ba6724c7bbf055e3f8e9fd1be134f690a5521a22e7904249ed82f09

# Ubuntu's packages carry no version here: 24.04 changes a package only by a security or
# bug-fix update (the reasoning test.yaml gives for its apt packages)
RUN apt-get update \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      ca-certificates git make g++ gcc pkg-config autoconf gperf flex bison \
      python3-dev libglib2.0-dev \
      sigrok-cli tshark rtl-433 \
 && rm -rf /var/lib/apt/lists/*

# Icarus Verilog 13.0 (.github/actions/iverilog: older releases give X on the PDK's cell models)
RUN git clone -q --depth 1 -b v13_0 https://github.com/steveicarus/iverilog /tmp/iverilog \
 && cd /tmp/iverilog && sh autoconf.sh && ./configure -q --prefix=/usr/local \
 && make -s -j"$(nproc)" && make -s install && rm -rf /tmp/iverilog

# Python 3.11 for the tests, a prebuilt CPython as setup-python installs on CI; uv is pinned,
# and each uv release pins the CPython build it fetches
COPY --from=ghcr.io/astral-sh/uv:0.8.17@sha256:e4644cb5bd56fdc2c5ea3ee0525d9d21eed1603bccd6a21f887a938be7e85be1 /uv /usr/local/bin/uv
COPY test/requirements.txt /tmp/requirements.txt
ENV UV_PYTHON_INSTALL_DIR=/opt/python
RUN uv venv -q --python 3.11 /opt/venv \
 && uv pip install -q --python /opt/venv/bin/python -r /tmp/requirements.txt pytest-xdist==3.8.0
ENV PATH=/opt/venv/bin:$PATH PYTHON=python3

# The outside decoders, outside the work tree so a mounted checkout does not hide them
COPY test/cosim/outside_decoders.sh test/cosim/rcswitch_rx.cpp test/cosim/wiringPi.h /opt/esc/test/cosim/
ENV OUTSIDE_PD=/opt/outside-decoders
RUN bash /opt/esc/test/cosim/outside_decoders.sh && rm -rf /opt/esc

# the checkout is mounted, owned by another user: let git read it (rerun.py prints the commit)
RUN git config --system --add safe.directory '*'
