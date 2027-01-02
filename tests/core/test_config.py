"""
CORS 환경변수 설정 테스트
"""
import os

import pytest
from pydantic import ValidationError

from app.core.config import Settings


class TestCORSSettings:
    """CORS 설정 테스트"""

    @pytest.fixture(autouse=True)
    def setup(self):
        """각 테스트 전 환경변수 저장 및 복원"""
        self.original_cors_origins = os.environ.get("CORS_ALLOWED_ORIGINS")
        self.original_cors_credentials = os.environ.get("CORS_ALLOW_CREDENTIALS")
        self.original_cors_methods = os.environ.get("CORS_ALLOW_METHODS")
        self.original_cors_headers = os.environ.get("CORS_ALLOW_HEADERS")
        yield
        # 복원
        if self.original_cors_origins is not None:
            os.environ["CORS_ALLOWED_ORIGINS"] = self.original_cors_origins
        else:
            os.environ.pop("CORS_ALLOWED_ORIGINS", None)
        if self.original_cors_credentials is not None:
            os.environ["CORS_ALLOW_CREDENTIALS"] = self.original_cors_credentials
        else:
            os.environ.pop("CORS_ALLOW_CREDENTIALS", None)
        if self.original_cors_methods is not None:
            os.environ["CORS_ALLOW_METHODS"] = self.original_cors_methods
        else:
            os.environ.pop("CORS_ALLOW_METHODS", None)
        if self.original_cors_headers is not None:
            os.environ["CORS_ALLOW_HEADERS"] = self.original_cors_headers
        else:
            os.environ.pop("CORS_ALLOW_HEADERS", None)

    def test_cors_origins_default(self):
        """기본값은 제한된 origin 허용"""
        os.environ.pop("CORS_ALLOWED_ORIGINS", None)
        settings = Settings()

        assert settings.CORS_ALLOWED_ORIGINS == "http://localhost:3000,http://localhost:8000,http://127.0.0.1:3000,http://127.0.0.1:8000,ws://localhost:8000,ws://127.0.0.1:8000"
        assert settings.cors_origins == ['http://localhost:3000',
                                         'http://localhost:8000',
                                         'http://127.0.0.1:3000',
                                         'http://127.0.0.1:8000',
                                         'ws://localhost:8000',
                                         'ws://127.0.0.1:8000']

    def test_cors_origins_single_origin(self):
        """단일 origin 설정"""
        os.environ["CORS_ALLOWED_ORIGINS"] = "https://example.com"
        settings = Settings()

        assert settings.CORS_ALLOWED_ORIGINS == "https://example.com"
        assert settings.cors_origins == ["https://example.com"]

    def test_cors_origins_multiple_origins(self):
        """여러 origin 설정 (콤마 구분)"""
        os.environ["CORS_ALLOWED_ORIGINS"] = "http://localhost:3000,https://example.com,https://app.example.com"
        settings = Settings()

        assert settings.cors_origins == [
            "http://localhost:3000",
            "https://example.com",
            "https://app.example.com"
        ]

    def test_cors_origins_with_spaces(self):
        """공백이 포함된 origin 목록 정리"""
        os.environ["CORS_ALLOWED_ORIGINS"] = " http://localhost:3000 , https://example.com , https://app.example.com "
        settings = Settings()

        assert settings.cors_origins == [
            "http://localhost:3000",
            "https://example.com",
            "https://app.example.com"
        ]

    def test_cors_origins_empty_string(self):
        """빈 문자열 처리"""
        os.environ["CORS_ALLOWED_ORIGINS"] = ""
        settings = Settings()

        assert settings.CORS_ALLOWED_ORIGINS == ""
        assert settings.cors_origins == []

    def test_cors_methods_default(self):
        """기본값은 모든 메서드 허용"""
        os.environ.pop("CORS_ALLOW_METHODS", None)
        settings = Settings()

        assert settings.CORS_ALLOW_METHODS == "*"
        assert settings.cors_methods == ["*"]

    def test_cors_methods_specific(self):
        """특정 메서드만 허용"""
        os.environ["CORS_ALLOW_METHODS"] = "GET,POST,PUT,DELETE"
        settings = Settings()

        assert settings.cors_methods == ["GET", "POST", "PUT", "DELETE"]

    def test_cors_methods_with_spaces(self):
        """공백이 포함된 메서드 목록 정리"""
        os.environ["CORS_ALLOW_METHODS"] = " GET , POST , PUT , DELETE "
        settings = Settings()

        assert settings.cors_methods == ["GET", "POST", "PUT", "DELETE"]

    def test_cors_headers_default(self):
        """기본값은 모든 헤더 허용"""
        os.environ.pop("CORS_ALLOW_HEADERS", None)
        settings = Settings()

        assert settings.CORS_ALLOW_HEADERS == "*"
        assert settings.cors_headers == ["*"]

    def test_cors_headers_specific(self):
        """특정 헤더만 허용"""
        os.environ["CORS_ALLOW_HEADERS"] = "Content-Type,Authorization,X-Requested-With"
        settings = Settings()

        assert settings.cors_headers == [
            "Content-Type",
            "Authorization",
            "X-Requested-With"
        ]

    def test_cors_headers_with_spaces(self):
        """공백이 포함된 헤더 목록 정리"""
        os.environ["CORS_ALLOW_HEADERS"] = " Content-Type , Authorization , X-Requested-With "
        settings = Settings()

        assert settings.cors_headers == [
            "Content-Type",
            "Authorization",
            "X-Requested-With"
        ]

    def test_cors_allow_credentials_default(self):
        """기본값은 credentials 허용 안 함"""
        os.environ.pop("CORS_ALLOW_CREDENTIALS", None)
        settings = Settings()

        assert settings.CORS_ALLOW_CREDENTIALS is False

    def test_cors_allow_credentials_true(self):
        """credentials 허용 설정"""
        os.environ["CORS_ALLOW_CREDENTIALS"] = "true"
        settings = Settings()

        assert settings.CORS_ALLOW_CREDENTIALS is True

    def test_cors_allow_credentials_false(self):
        """credentials 비허용 설정"""
        os.environ["CORS_ALLOW_CREDENTIALS"] = "false"
        settings = Settings()

        assert settings.CORS_ALLOW_CREDENTIALS is False

    def test_cors_all_settings_together(self):
        """모든 CORS 설정을 함께 사용"""
        os.environ["CORS_ALLOWED_ORIGINS"] = "http://localhost:3000,https://example.com"
        os.environ["CORS_ALLOW_METHODS"] = "GET,POST,PUT"
        os.environ["CORS_ALLOW_HEADERS"] = "Content-Type,Authorization"
        os.environ["CORS_ALLOW_CREDENTIALS"] = "true"

        settings = Settings()

        assert settings.cors_origins == ["http://localhost:3000", "https://example.com"]
        assert settings.cors_methods == ["GET", "POST", "PUT"]
        assert settings.cors_headers == ["Content-Type", "Authorization"]
        assert settings.CORS_ALLOW_CREDENTIALS is True


class TestGuestSettings:
    """게스트 기능 플래그와 기동 검증"""

    REQUIRED = {
        "HIPSTER_TIMER_AUTH_ADMIN_URL": "http://127.0.0.1:4434",
        "KRATOS_HOOK_JWT_AUDIENCE": "kratos-hooks",
        "KRATOS_HOOK_JWT_SUBJECTS": "hook-client",
        "TURNSTILE_SECRET_KEY": "turnstile-secret",
        "OIDC_ISSUER_URL": "https://auth.example.com/",
        "OIDC_AUDIENCE": "https://api.example.com",
    }

    def test_guest_is_off_by_default(self):
        settings = Settings()
        assert settings.GUEST_ENABLED is False
        assert settings.KRATOS_GUEST_SCHEMA_ID == "guest"
        assert settings.TURNSTILE_VERIFY_URL == "https://challenges.cloudflare.com/turnstile/v0/siteverify"

    def test_off_needs_no_turnstile_secret(self):
        assert Settings(GUEST_ENABLED=False, TURNSTILE_SECRET_KEY="").GUEST_ENABLED is False

    def test_off_needs_no_kratos_settings(self):
        assert Settings(GUEST_ENABLED=False, HIPSTER_TIMER_AUTH_ADMIN_URL="").GUEST_ENABLED is False

    def test_on_with_all_settings(self):
        assert Settings(GUEST_ENABLED=True, **self.REQUIRED).GUEST_ENABLED is True

    @pytest.mark.parametrize(
        "name",
        [
            "HIPSTER_TIMER_AUTH_ADMIN_URL",
            "KRATOS_HOOK_JWT_AUDIENCE",
            "KRATOS_HOOK_JWT_SUBJECTS",
            "KRATOS_GUEST_SCHEMA_ID",
            "TURNSTILE_SECRET_KEY",
            "OIDC_ISSUER_URL",
            "OIDC_AUDIENCE",
        ],
    )
    def test_on_without_required_setting_fails(self, name):
        values = {**self.REQUIRED, name: ""}
        with pytest.raises(ValidationError, match=name):
            Settings(GUEST_ENABLED=True, **values)


    def test_허용_sub가_빈_값뿐이면_기동하지_않는다(self):
        with pytest.raises(ValidationError, match="KRATOS_HOOK_JWT_SUBJECTS"):
            Settings(GUEST_ENABLED=True, **{**self.REQUIRED, "KRATOS_HOOK_JWT_SUBJECTS": " , "})

    def test_허용_sub는_콤마로_나누고_공백과_빈_값을_뺀다(self):
        settings = Settings(GUEST_ENABLED=True, **{**self.REQUIRED, "KRATOS_HOOK_JWT_SUBJECTS": " a , ,b,"})
        assert settings.kratos_hook_jwt_subjects == ["a", "b"]

    def test_훅_aud가_OIDC_AUDIENCE와_같으면_기동하지_않는다(self):
        values = {**self.REQUIRED, "KRATOS_HOOK_JWT_AUDIENCE": self.REQUIRED["OIDC_AUDIENCE"]}
        with pytest.raises(ValidationError, match="OIDC_AUDIENCE와 달라야"):
            Settings(GUEST_ENABLED=True, **values)

    def test_게스트를_끄면_훅_설정을_보지_않는다(self):
        settings = Settings(GUEST_ENABLED=False, KRATOS_HOOK_JWT_AUDIENCE="x", OIDC_AUDIENCE="x")
        assert settings.GUEST_ENABLED is False

    def test_공유_키_설정은_더_받지_않는다(self, monkeypatch):
        """환경 변수에 남은 KRATOS_HOOK_API_KEY는 읽지 않는다"""
        monkeypatch.setenv("KRATOS_HOOK_API_KEY", "hook-key")
        settings = Settings(GUEST_ENABLED=True, **self.REQUIRED)
        assert not hasattr(settings, "KRATOS_HOOK_API_KEY")


class TestAuthAdminSettingNames:
    """인증 서버 관리 API 설정은 HIPSTER_TIMER_AUTH_ADMIN_* 이름으로만 읽는다"""

    OLD = {
        "KRATOS_ADMIN_URL": "https://auth.example.com/identity/",
        "KRATOS_ADMIN_CLIENT_ID": "backend-admin",
        "KRATOS_ADMIN_CLIENT_SECRET": "client-secret",
        "KRATOS_ADMIN_AUDIENCE": "kratos-admin",
    }

    def test_환경_변수에_예전_이름만_있으면_관리_API_설정은_비어_있다(self, monkeypatch):
        for name, value in self.OLD.items():
            monkeypatch.setenv(name, value)

        settings = Settings(OIDC_ISSUER_URL="")

        assert settings.HIPSTER_TIMER_AUTH_ADMIN_URL == ""
        assert settings.HIPSTER_TIMER_AUTH_ADMIN_CLIENT_ID == ""
        assert settings.HIPSTER_TIMER_AUTH_ADMIN_CLIENT_SECRET == ""
        assert settings.HIPSTER_TIMER_AUTH_ADMIN_AUDIENCE == ""
        assert not any(hasattr(settings, name) for name in self.OLD)

    def test_새_이름의_환경_변수는_읽는다(self, monkeypatch):
        monkeypatch.setenv("HIPSTER_TIMER_AUTH_ADMIN_URL", "https://auth.example.com/identity/")

        assert Settings().HIPSTER_TIMER_AUTH_ADMIN_URL == "https://auth.example.com/identity/"

    @pytest.mark.parametrize("name", list(OLD))
    def test_env_파일에_예전_이름이_남아_있으면_기동하지_않는다(self, tmp_path, name):
        env_file = tmp_path / ".env"
        env_file.write_text(f"{name}={self.OLD[name]}\n")

        with pytest.raises(ValidationError, match=name):
            Settings(_env_file=env_file)


class TestKratosAdminClientSettings:
    """인증 서버 관리 API 호출 토큰 설정의 기동 검증"""

    VALUES = {
        "HIPSTER_TIMER_AUTH_ADMIN_CLIENT_ID": "backend-admin",
        "HIPSTER_TIMER_AUTH_ADMIN_CLIENT_SECRET": "client-secret",
        "HIPSTER_TIMER_AUTH_ADMIN_AUDIENCE": "kratos-admin",
        "OIDC_ISSUER_URL": "https://auth.example.com/",
    }

    def test_셋_모두_비어_있으면_기동한다(self):
        settings = Settings(OIDC_ISSUER_URL="")
        assert (
            settings.HIPSTER_TIMER_AUTH_ADMIN_CLIENT_ID,
            settings.HIPSTER_TIMER_AUTH_ADMIN_CLIENT_SECRET,
            settings.HIPSTER_TIMER_AUTH_ADMIN_AUDIENCE,
        ) == ("", "", "")

    @pytest.mark.parametrize("guest_enabled", [False, True])
    def test_셋과_OIDC_ISSUER_URL이_모두_있으면_기동한다(self, guest_enabled):
        guest = TestGuestSettings.REQUIRED if guest_enabled else {}
        settings = Settings(GUEST_ENABLED=guest_enabled, **{**guest, **self.VALUES})
        assert settings.HIPSTER_TIMER_AUTH_ADMIN_CLIENT_ID == "backend-admin"

    @pytest.mark.parametrize(
        "name",
        [
            "HIPSTER_TIMER_AUTH_ADMIN_CLIENT_ID",
            "HIPSTER_TIMER_AUTH_ADMIN_CLIENT_SECRET",
            "HIPSTER_TIMER_AUTH_ADMIN_AUDIENCE",
            "OIDC_ISSUER_URL",
        ],
    )
    def test_하나라도_빠지면_기동하지_않는다(self, name):
        with pytest.raises(ValidationError, match=name):
            Settings(**{**self.VALUES, name: ""})

    @pytest.mark.parametrize(
        "name",
        ["HIPSTER_TIMER_AUTH_ADMIN_CLIENT_ID", "HIPSTER_TIMER_AUTH_ADMIN_CLIENT_SECRET", "HIPSTER_TIMER_AUTH_ADMIN_AUDIENCE"],
    )
    def test_하나만_설정해도_나머지를_요구한다(self, name):
        with pytest.raises(ValidationError, match="HIPSTER_TIMER_AUTH_ADMIN_"):
            Settings(OIDC_ISSUER_URL="", **{name: self.VALUES[name]})

    def test_게스트를_꺼도_검증한다(self):
        with pytest.raises(ValidationError, match="HIPSTER_TIMER_AUTH_ADMIN_CLIENT_SECRET"):
            Settings(GUEST_ENABLED=False, **{**self.VALUES, "HIPSTER_TIMER_AUTH_ADMIN_CLIENT_SECRET": ""})


class TestOidcJwtAlgorithmSettings:
    """받는 토큰 서명 알고리즘 설정의 기동 검증"""

    def test_기본값은_RS와_ES_알고리즘_여섯_개다(self):
        assert Settings().oidc_jwt_algorithms == ["RS256", "RS384", "RS512", "ES256", "ES384", "ES512"]

    @pytest.mark.parametrize("value", ["ML-DSA-44", "ML-DSA-65", "ML-DSA-87", "ML-DSA-65,RS256"])
    def test_ML_DSA를_넣으면_기동한다(self, value):
        assert Settings(OIDC_JWT_ALGORITHMS=value).oidc_jwt_algorithms == value.split(",")

    def test_콤마로_나누고_공백과_빈_값을_뺀다(self):
        assert Settings(OIDC_JWT_ALGORITHMS=" ML-DSA-65 , ,ES256,").oidc_jwt_algorithms == ["ML-DSA-65", "ES256"]

    def test_환경_변수로_설정한다(self, monkeypatch):
        monkeypatch.setenv("OIDC_JWT_ALGORITHMS", "ML-DSA-87")
        assert Settings().oidc_jwt_algorithms == ["ML-DSA-87"]

    @pytest.mark.parametrize("value", ["", " , "])
    def test_비어_있으면_기동하지_않는다(self, value):
        with pytest.raises(ValidationError, match="하나 이상"):
            Settings(OIDC_JWT_ALGORITHMS=value)

    @pytest.mark.parametrize("value", ["HS256", "none", "ml-dsa-65", "EdDSA", "RS256,PS256"])
    def test_모르는_이름이_있으면_기동하지_않는다(self, value):
        with pytest.raises(ValidationError, match="모르는 알고리즘"):
            Settings(OIDC_JWT_ALGORITHMS=value)


class TestMcpSettings:
    """MCP 토큰 설정의 기동 검증"""

    def test_기본값은_MCP를_끄고_scope_이름은_mcp_read와_mcp_write와_mcp_visibility다(self):
        settings = Settings()
        assert (
            settings.MCP_RESOURCE, settings.MCP_READ_SCOPE, settings.MCP_WRITE_SCOPE, settings.MCP_VISIBILITY_SCOPE,
        ) == ("", "mcp:read", "mcp:write", "mcp:visibility")

    def test_환경_변수로_설정한다(self, monkeypatch):
        monkeypatch.setenv("MCP_RESOURCE", "https://mcp.example.com")
        monkeypatch.setenv("MCP_READ_SCOPE", "calendar.read")
        monkeypatch.setenv("MCP_WRITE_SCOPE", "calendar.write")
        monkeypatch.setenv("MCP_VISIBILITY_SCOPE", "calendar.share")
        settings = Settings()
        assert (
            settings.MCP_RESOURCE, settings.MCP_READ_SCOPE, settings.MCP_WRITE_SCOPE, settings.MCP_VISIBILITY_SCOPE,
        ) == ("https://mcp.example.com", "calendar.read", "calendar.write", "calendar.share")

    @pytest.mark.parametrize("name", ["OIDC_AUDIENCE", "KRATOS_HOOK_JWT_AUDIENCE"])
    def test_MCP_resource가_다른_audience_설정과_같으면_기동하지_않는다(self, name):
        with pytest.raises(ValidationError, match=f"MCP_RESOURCE는 {name}와 달라야"):
            Settings(MCP_RESOURCE="https://mcp.example.com", **{name: "https://mcp.example.com"})

    def test_MCP를_끄면_비어_있는_다른_aud와_겹치지_않는다(self):
        assert Settings(MCP_RESOURCE="", OIDC_AUDIENCE="").MCP_RESOURCE == ""

    @pytest.mark.parametrize("name", ["MCP_READ_SCOPE", "MCP_WRITE_SCOPE", "MCP_VISIBILITY_SCOPE"])
    @pytest.mark.parametrize(
        "value", ["", "mcp read", 'mcp"read', "mcp\\read", "mcp:읽기", "mcp\tread", "mcp:read,mcp:write", ","],
    )
    def test_scope_문법에_맞지_않는_scope_이름은_기동하지_않는다(self, name, value):
        with pytest.raises(ValidationError, match=f"{name}은"):
            Settings(**{name: value})

    @pytest.mark.parametrize("name", ["MCP_READ_SCOPE", "MCP_WRITE_SCOPE", "MCP_VISIBILITY_SCOPE"])
    @pytest.mark.parametrize("value", ["openid", "offline", "offline_access"])
    def test_인증_서버가_따로_다루는_scope를_scope_이름으로_쓰면_기동하지_않는다(self, name, value):
        with pytest.raises(ValidationError, match=f"{name}에는 openid, offline, offline_access를"):
            Settings(**{name: value})

    @pytest.mark.parametrize("value", ["mcp:read.v2", "https://mcp.example.com/read", "OpenID", "offline:read"])
    def test_쉼표_없는_scope_문법의_이름은_기동한다(self, value):
        assert Settings(MCP_VISIBILITY_SCOPE=value).MCP_VISIBILITY_SCOPE == value

    @pytest.mark.parametrize(
        "names",
        [("MCP_READ_SCOPE", "MCP_WRITE_SCOPE"), ("MCP_READ_SCOPE", "MCP_VISIBILITY_SCOPE"),
         ("MCP_WRITE_SCOPE", "MCP_VISIBILITY_SCOPE")],
        ids=["읽기_쓰기", "읽기_공개_범위", "쓰기_공개_범위"],
    )
    def test_scope_이름_둘이_같으면_기동하지_않는다(self, names):
        with pytest.raises(ValidationError, match="달라야"):
            Settings(**{name: "mcp" for name in names})

    @pytest.mark.parametrize(
        "value",
        [
            "mcp.example.com", "ftp://mcp.example.com", "https://", "https://mcp.example.com?x=1",
            "https://mcp.example.com#a", "https://mcp.example.com?", 'https://mcp.example.com/"', "https://mcp.example.com/ a",
            "https://mcp.example.com/", "https://example.com/mcp/",
        ],
    )
    def test_MCP_resource가_쿼리_fragment_끝_슬래시_없는_http_주소가_아니면_기동하지_않는다(self, value):
        with pytest.raises(ValidationError, match="절대 주소"):
            Settings(MCP_RESOURCE=value)

    @pytest.mark.parametrize("value", ["https://mcp.example.com", "https://example.com/mcp", "http://127.0.0.1:8000/mcp"])
    def test_MCP_resource는_경로가_있거나_없는_http_주소다(self, value):
        assert Settings(MCP_RESOURCE=value).MCP_RESOURCE == value

    def test_앱_주소는_기본이_비어_있다(self, monkeypatch):
        monkeypatch.delenv("MCP_APP_URL", raising=False)
        assert Settings(_env_file=None).MCP_APP_URL == ""

    @pytest.mark.parametrize("value", ["https://app.example.com", "http://localhost:3000/app", "https://example.com/a?b=1"])
    def test_앱_주소는_http_주소를_받는다(self, value):
        assert Settings(MCP_APP_URL=value).MCP_APP_URL == value

    @pytest.mark.parametrize("value", ["", "  ", " https://app.example.com "])
    def test_앱_주소의_앞뒤_공백은_뗀다(self, value):
        assert Settings(MCP_APP_URL=value).MCP_APP_URL == value.strip()

    @pytest.mark.parametrize("value", ["app.example.com", "ftp://app.example.com", "javascript:alert(1)", "https://"])
    def test_앱_주소가_http_주소가_아니면_기동하지_않는다(self, value):
        with pytest.raises(ValidationError, match="MCP_APP_URL은 http:// 또는 https:// 주소여야"):
            Settings(MCP_APP_URL=value)

    @pytest.mark.parametrize("value", ["https://app.example.com/a b", "https://app.example.com/\x00", "https://app.\nexample.com"])
    def test_앱_주소에_공백이나_제어_문자가_있으면_기동하지_않는다(self, value):
        with pytest.raises(ValidationError, match="MCP_APP_URL에는 공백이나 제어 문자"):
            Settings(MCP_APP_URL=value)


class TestServiceAudiences:
    """서버끼리 부르는 토큰의 audience는 다른 audience 설정과 겹치지 않는다"""

    SERVICE = ["REALTIME_WORKER_AUDIENCE", "NOTIFICATION_DISPATCH_JWT_AUDIENCE"]
    OTHERS = ["OIDC_AUDIENCE", "KRATOS_HOOK_JWT_AUDIENCE", "MCP_RESOURCE"]

    @pytest.mark.parametrize("name", SERVICE)
    @pytest.mark.parametrize("other", OTHERS)
    def test_다른_audience_설정과_같으면_기동하지_않는다(self, name, other):
        value = "https://aud.example.com"
        with pytest.raises(ValidationError, match=f"{name}는 {other}와 달라야"):
            Settings(**{name: value, other: value})

    def test_서버끼리_부르는_토큰의_audience도_서로_달라야_한다(self):
        with pytest.raises(ValidationError, match="NOTIFICATION_DISPATCH_JWT_AUDIENCE와 달라야"):
            Settings(**dict.fromkeys(self.SERVICE, "https://aud.example.com"))

    def test_서로_다르거나_모두_비어_있으면_기동한다(self):
        names = self.SERVICE + self.OTHERS
        settings = Settings(**{name: f"https://{i}.example.com" for i, name in enumerate(names)})
        assert [getattr(settings, name) for name in names] == [f"https://{i}.example.com" for i in range(len(names))]
        assert Settings(**dict.fromkeys(names, "")).REALTIME_WORKER_AUDIENCE == ""


class TestNotificationWakerSettings:
    """알림 발송을 깨우는 방식의 기동 검증"""

    WORKER = {
        "REALTIME_WORKER_CLIENT_ID": "backend",
        "REALTIME_WORKER_CLIENT_SECRET": "client-secret",
        "REALTIME_WORKER_AUDIENCE": "realtime-worker",
        "OIDC_ISSUER_URL": "https://auth.example.com/",
    }
    EXTERNAL = {"NOTIFICATION_WAKER": "external", "NOTIFICATION_WAKE_URL": "https://api.example.com/realtime/wake"}

    def test_기본값은_inprocess다(self):
        assert Settings().NOTIFICATION_WAKER == "inprocess"

    @pytest.mark.parametrize("value", ["", "External", "cloudflare"])
    def test_모르는_값이면_기동하지_않는다(self, value):
        with pytest.raises(ValidationError, match="NOTIFICATION_WAKER"):
            Settings(NOTIFICATION_WAKER=value)

    def test_external은_wake_주소가_없으면_다른_설정_없이_기동한다(self):
        assert Settings(NOTIFICATION_WAKER="external").NOTIFICATION_WAKE_URL == ""

    @pytest.mark.parametrize("name", list(WORKER))
    def test_wake_주소가_있으면_토큰을_받는_설정이_모두_있어야_한다(self, name):
        assert Settings(**self.EXTERNAL, **self.WORKER).NOTIFICATION_WAKER == "external"
        with pytest.raises(ValidationError, match=f"NOTIFICATION_WAKE_URL에는 {name} 값이"):
            Settings(**self.EXTERNAL, **{**self.WORKER, name: ""})

    @pytest.mark.parametrize("url", ["api.example.com/wake", "ftp://api.example.com", "https://a.example.com/ wake"])
    def test_wake_주소가_http_주소가_아니면_기동하지_않는다(self, url):
        with pytest.raises(ValidationError, match="NOTIFICATION_WAKE_URL"):
            Settings(**{**self.EXTERNAL, "NOTIFICATION_WAKE_URL": url}, **self.WORKER)

    def test_inprocess는_wake_주소를_보지_않는다(self):
        assert Settings(NOTIFICATION_WAKE_URL="https://api.example.com/realtime/wake").NOTIFICATION_WAKER == "inprocess"
