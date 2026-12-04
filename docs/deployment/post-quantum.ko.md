# 양자내성

## 토큰 서명 검증

backend는 ML-DSA-44, ML-DSA-65, ML-DSA-87(RFC 9964)로 서명한 액세스 토큰을 검증합니다. `OIDC_JWT_ALGORITHMS`에 그 이름을 넣어야 받습니다([환경 변수](../getting-started/configuration.md), [토큰 검증](../guides/auth.md#3-토큰-검증)).

`OIDC_JWT_ALGORITHMS`의 기본값은 고전 알고리즘 여섯 개(`RS256,RS384,RS512,ES256,ES384,ES512`)입니다.

ML-DSA 공개 키는 JWKS에서 `kty`가 `AKP`이고 `alg`와 `pub`가 있는 키입니다. 한 JWKS에 RSA, EC 키와 `AKP` 키가 함께 있어도 됩니다.

### 서명 알고리즘 전환

인증 서버의 서명을 RS256에서 ML-DSA로 바꿀 때는 다음 순서로 진행하면 유효한 토큰이 거절되지 않습니다.

1. backend의 `OIDC_JWT_ALGORITHMS`에 쓰던 알고리즘과 ML-DSA를 `RS256,ML-DSA-44`처럼 함께 넣습니다.
2. 인증 서버가 ML-DSA로 서명하도록 바꿉니다.
3. RS256으로 서명한 토큰이 모두 만료된 뒤 `OIDC_JWT_ALGORITHMS`에서 `RS256`을 뺍니다.

### 토큰 크기

ML-DSA-44로 서명한 액세스 토큰은 약 3.8 KB, ML-DSA-65는 약 5 KB입니다. 이미지의 uvicorn은 64 KB의 `Authorization` 헤더도 받습니다. backend 앞의 프록시와 로드 밸런서는 각자의 헤더 크기 제한을 따릅니다.

## 연결 구간의 키 교환

게시된 이미지(Python 3.14, OpenSSL 3.5)는 다음 연결에서 X25519MLKEM768(X25519와 ML-KEM-768을 함께 쓰는 하이브리드 키 교환)을 제안합니다.

| 구간 | 사용 조건 |
|------|-----------|
| backend가 보내는 HTTPS 요청(인증 서버의 discovery, JWKS, 토큰 요청, admin API 등) | 받는 서버가 X25519MLKEM768을 지원할 때 |
| PostgreSQL(asyncpg, psycopg)과의 TLS 연결 | PostgreSQL 서버가 X25519MLKEM768을 지원할 때(OpenSSL 3.5 이상으로 빌드하고 `ssl_groups`에 X25519MLKEM768을 넣은 서버) |

상대가 지원하지 않으면 고전 키 교환으로 연결합니다. backend는 X25519MLKEM768을 강제하지 않습니다.

backend는 평문 HTTP로 받습니다. 클라이언트와의 키 교환은 backend 앞에서 TLS를 종료하는 프록시가 정합니다.

## 고전 방식으로 남는 부분

| 항목 | 내용 |
|------|------|
| 서버 인증서 | 공인 CA가 발급한 인증서의 서명은 고전 서명입니다 |
| 고전 알고리즘으로 서명한 토큰 | `OIDC_JWT_ALGORITHMS`에 고전 알고리즘이 있으면 그 알고리즘으로 서명한 토큰도 받습니다 |

## 표준 구현으로 바뀌는 부분

ML-DSA 서명 검증과 `AKP` 키는 joserfc 위에 얹은 작은 모듈(`app/core/auth/mldsa.py`)이 처리합니다. 이 모듈은 joserfc가 RFC 9964를 구현한 버전을 내면 joserfc의 구현으로 바뀝니다. 동작과 `OIDC_JWT_ALGORITHMS` 설정은 그대로입니다.
