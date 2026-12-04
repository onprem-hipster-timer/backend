"""이 이미지의 asyncpg, psycopg, httpx가 TLS 1.3과 X25519MLKEM768만 받는 서버에 연결하는지 확인한다.

docker-compose.pq-key-exchange.yaml이 Dockerfile로 빌드한 이미지 안에서 실행한다. 먼저 X25519만 제안하는 연결이
두 서버에서 거절되는지 확인하고, 하나라도 연결하지 못하면 그 구간을 출력하고 1로 끝난다.
"""

import asyncio
import os
import socket
import ssl
import subprocess
import sys
import tempfile
import time

import asyncpg
import httpx
import psycopg

POSTGRES = ("postgres-mlkem", 5432)
HTTPS = ("https-mlkem", 8443)
CA_FILE = "/certs/ca.crt"
WITHIN_SECONDS = 15

# OpenSSL이 프로세스의 모든 TLS 연결에서 X25519만 제안하게 하는 설정
CLASSICAL_OPENSSL_CONF = """openssl_conf = openssl_init
[openssl_init]
ssl_conf = ssl_sect
[ssl_sect]
system_default = system_default_sect
[system_default_sect]
Groups = X25519
"""

# PostgreSQL 클라이언트가 TLS를 시작하자고 보내는 SSLRequest(길이 8, 코드 80877103)
SSL_REQUEST = (8).to_bytes(4, "big") + (80877103).to_bytes(4, "big")


def handshake(host: str, port: int, postgres: bool) -> None:
    """표준 라이브러리 ssl로 TLS 1.3 연결을 맺는다. 인증서는 CA_FILE로 확인한다."""
    context = ssl.create_default_context(cafile=CA_FILE)
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    with socket.create_connection((host, port), timeout=5) as sock:
        if postgres:
            sock.sendall(SSL_REQUEST)
            if sock.recv(1) != b"S":
                raise RuntimeError("PostgreSQL이 TLS 연결을 받지 않음")
        with context.wrap_socket(sock, server_hostname=host):
            pass


def classical_rejected() -> int:
    """X25519만 제안한 연결이 두 서버에서 TLS 경고로 거절되면 0이다. OPENSSL_CONF가 CLASSICAL_OPENSSL_CONF인 프로세스에서 부른다."""
    failed = 0
    for (host, port), postgres in ((POSTGRES, True), (HTTPS, False)):
        try:
            handshake(host, port, postgres)
        except ssl.SSLError as error:
            print(f"거절됨: {host}:{port} ({error.reason})")
            continue
        print(f"실패: {host}:{port}이 X25519만 제안한 연결을 받음. 이 서버로는 X25519MLKEM768 연결을 확인할 수 없음")
        failed = 1
    return failed


def check_control() -> bool:
    with tempfile.NamedTemporaryFile("w", suffix=".cnf") as conf:
        conf.write(CLASSICAL_OPENSSL_CONF)
        conf.flush()
        env = {**os.environ, "OPENSSL_CONF": conf.name}
        result = subprocess.run([sys.executable, __file__, "--classical"], env=env, check=False)
    return result.returncode == 0


def trusted() -> ssl.SSLContext:
    """실행할 때 만든 CA로 서버 인증서와 호스트 이름을 확인하는 설정."""
    return ssl.create_default_context(cafile=CA_FILE)


async def asyncpg_select() -> None:
    conn = await asyncpg.connect(
        host=POSTGRES[0], port=POSTGRES[1], user="postgres", database="postgres", ssl=trusted(), timeout=5
    )
    try:
        await conn.fetchval("SELECT 1")
    finally:
        await conn.close()


async def psycopg_select() -> None:
    async with await psycopg.AsyncConnection.connect(
        host=POSTGRES[0],
        port=POSTGRES[1],
        user="postgres",
        dbname="postgres",
        sslmode="verify-full",
        sslrootcert=CA_FILE,
        connect_timeout=5,
    ) as conn:
        await conn.execute("SELECT 1")


async def httpx_get() -> None:
    async with httpx.AsyncClient(verify=trusted(), timeout=5) as client:
        (await client.get(f"https://{HTTPS[0]}:{HTTPS[1]}/")).raise_for_status()


async def connects(hop: str, attempt) -> bool:
    """attempt가 성공할 때까지 WITHIN_SECONDS 동안 다시 시도한다. 끝내 실패하면 hop 구간과 마지막 오류를 출력한다."""
    deadline = time.monotonic() + WITHIN_SECONDS
    while True:
        try:
            await attempt()
        except Exception as error:  # noqa: BLE001 - 어떤 오류든 연결하지 못한 것으로 보고 다시 시도한다
            if time.monotonic() >= deadline:
                print(f"실패: {hop} 구간이 X25519MLKEM768로 연결되지 않음. 마지막 오류: {error!r}")
                return False
            await asyncio.sleep(1)
        else:
            print(f"통과: {hop}")
            return True


async def main() -> int:
    if not check_control():
        print("실패: X25519만 제안한 연결이 거절되지 않아 구간을 확인하지 않음")
        return 1
    results = [
        await connects("asyncpg → PostgreSQL", asyncpg_select),
        await connects("psycopg → PostgreSQL", psycopg_select),
        await connects("httpx → https 서버", httpx_get),
    ]
    return 0 if all(results) else 1


if __name__ == "__main__":
    if sys.argv[1:] == ["--classical"]:
        sys.exit(classical_rejected())
    sys.exit(asyncio.run(main()))
