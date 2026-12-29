FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive \
    LANG=C.UTF-8 \
    LC_ALL=C.UTF-8

RUN apt-get update && apt-get install -y --no-install-recommends \
    bash \
    bash-completion \
    man-db \
    info \
    coreutils \
    findutils \
    grep \
    gawk \
    sed \
    diffutils \
    tree \
    file \
    tar \
    gzip \
    bzip2 \
    xz-utils \
    zip \
    unzip \
    vim \
    nano \
    cron \
    rsyslog \
    plocate \
    less \
    procps \
    psmisc \
    iproute2 \
    net-tools \
    ca-certificates \
    curl \
    wget \
    sudo \
    openjdk-21-jdk \
  && updatedb \
  && rm -rf /var/lib/apt/lists/*

COPY lab-entrypoint.sh /usr/local/bin/lab-entrypoint.sh
RUN sed -i 's/\r$//' /usr/local/bin/lab-entrypoint.sh && chmod +x /usr/local/bin/lab-entrypoint.sh

WORKDIR /lab
ENTRYPOINT ["/bin/bash", "/usr/local/bin/lab-entrypoint.sh"]
CMD ["bash"]

# docker build -t epam-linux-lab .
# docker run -itd --name epam-linux-lab -v "$(pwd)/lab-data:/lab" epam-linux-lab
# docker exec -it epam-linux-lab bash
# docker start epam-linux-lab
# docker rm -f epam-linux-lab
# docker run -it --rm --name epam-linux-lab -v "/Users/andrshv/PycharmProjects/ML_Practice/linux/lab-data:/lab" epam-linux-lab
# docker run -itd --name epam-linux-lab -v "/Users/andrshv/PycharmProjects/ML_Practice/linux/lab-data:/lab" epam-linux-lab sleep infinity