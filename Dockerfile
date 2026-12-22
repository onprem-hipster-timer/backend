# syntax=docker/dockerfile:1

# Comments are provided throughout this file to help you get started.
# If you need more help, visit the Dockerfile reference guide at
# https://docs.docker.com/go/dockerfile-reference/

# Want to help us make this template better? Share your feedback here: https://forms.gle/ybq9Krt8jtBL3iCk7

FROM python:3.14-slim@sha256:03d49e06b761277805c529646a538515c22d7b1e2240fc62b704b0e027a2ae2e AS base

# Prevents Python from writing pyc files.
ENV PYTHONDONTWRITEBYTECODE=1

# Keeps Python from buffering stdout and stderr to avoid situations where
# the application crashes without emitting any logs due to buffering.
ENV PYTHONUNBUFFERED=1

# 앱의 Python 패키지는 가상 환경 /opt/venv에 있다. python, uvicorn, alembic이 이 환경에서 실행된다
ENV PATH="/opt/venv/bin:$PATH"

# 의존성은 이 단계의 가상 환경에 설치하고, 최종 이미지에는 그 환경만 복사한다
FROM base AS venv

RUN python -m venv /opt/venv

# Download dependencies as a separate step to take advantage of Docker's caching.
# Leverage a cache mount to /root/.cache/pip to speed up subsequent builds.
# Leverage a bind mount to requirements.txt to avoid having to copy them into
# into this layer.
RUN --mount=type=cache,target=/root/.cache/pip \
    --mount=type=bind,source=requirements.txt,target=requirements.txt \
    python -m pip install -r requirements.txt

# gosu 공식 릴리스 파일. 이미지를 게시하는 두 플랫폼(amd64, arm64)의 파일을 sha256으로 고정한다.
# 새 버전으로 올릴 때는 https://github.com/tianon/gosu/releases 에서 SHA256SUMS와 SHA256SUMS.asc를 받아
#   gpg --keyserver hkps://keys.openpgp.org --recv-keys B42F6819007F00F88E364FD4036A9C25BF357DD4
#   gpg --verify SHA256SUMS.asc SHA256SUMS
# 로 서명을 확인한 뒤, 두 URL의 버전과 SHA256SUMS의 gosu-amd64, gosu-arm64 값을 옮겨 적는다
FROM scratch AS gosu-amd64
ADD --checksum=sha256:b1892636c281590f34bc63c1118f058cd9de66c4ea463772e3909672d8b302ac --chmod=755 \
    https://github.com/tianon/gosu/releases/download/1.20/gosu-amd64 /gosu

FROM scratch AS gosu-arm64
ADD --checksum=sha256:c216cb762520edb5ab0acb21cb9bc4bcc5f1544d365e8952a21514f04ea233ee --chmod=755 \
    https://github.com/tianon/gosu/releases/download/1.20/gosu-arm64 /gosu

FROM gosu-${TARGETARCH} AS gosu

FROM base

ARG APP_VERSION=dev
ENV APP_VERSION=${APP_VERSION}

WORKDIR /app

# Create a non-privileged user that the app will run under.
# See https://docs.docker.com/go/dockerfile-user-best-practices/
ARG UID=10001
RUN adduser \
    --disabled-password \
    --gecos "" \
    --home "/nonexistent" \
    --shell "/sbin/nologin" \
    --no-create-home \
    --uid "${UID}" \
    appuser

COPY --from=venv /opt/venv /opt/venv

# gosu: nologin 쉘 계정에서도 안전하게 권한 전환
COPY --from=gosu /gosu /usr/local/bin/gosu

# Copy the source code into the container.
COPY . .

# SQLite 볼륨(/app/data) 권한을 위한 엔트리포인트 (root로 실행 후 appuser로 전환)
RUN chmod +x /app/scripts/docker-entrypoint.sh

# Expose the port that the application listens on.
EXPOSE 2614

# 엔트리포인트: /app/data 소유권 설정 후 비권한 사용자로 앱 실행
ENTRYPOINT ["/app/scripts/docker-entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "2614"]
