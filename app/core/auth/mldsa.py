"""
ML-DSA JWS 서명 검증 (RFC 9964)

joserfc에 AKP 키(kty "AKP")와 ML-DSA-44·65·87 JWS 알고리즘을 등록한다. 검증만 하며 개인 키는 받지 않는다.
joserfc가 RFC 9964를 지원하면 이 모듈을 지운다.
"""
import typing as t

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric import mldsa
from joserfc._rfc7515.model import JWSAlgModel
from joserfc._rfc7517.models import AsymmetricKey, NativeKeyBinding
from joserfc.errors import InvalidKeyTypeError, JoseError
from joserfc.jwk import JWKRegistry
from joserfc.jws import JWSRegistry
from joserfc.registry import KeyParameter
from joserfc.util import to_bytes, urlsafe_b64decode

MLDSAPublicKey = mldsa.MLDSA44PublicKey | mldsa.MLDSA65PublicKey | mldsa.MLDSA87PublicKey

PUBLIC_KEY_TYPES: dict[str, type[MLDSAPublicKey]] = {
    "ML-DSA-44": mldsa.MLDSA44PublicKey,
    "ML-DSA-65": mldsa.MLDSA65PublicKey,
    "ML-DSA-87": mldsa.MLDSA87PublicKey,
}

# ML-DSA-87 서명(4627바이트)의 base64url 길이. joserfc 기본 상한(1024자)으로는 ML-DSA 서명을 읽지 못한다
MAX_SIGNATURE_SEGMENT_LENGTH = 6170


class AKPBinding(NativeKeyBinding):
    @classmethod
    def import_from_dict(cls, value: t.Any) -> MLDSAPublicKey:
        return PUBLIC_KEY_TYPES[value["alg"]].from_public_bytes(urlsafe_b64decode(to_bytes(value["pub"])))


class AKPKey(AsymmetricKey[None, MLDSAPublicKey]):
    """공개 키만 담는 AKP 키. alg와 pub가 필요하고, priv는 읽지 않고 버린다"""

    key_type = "AKP"
    value_registry = {
        "alg": KeyParameter("Algorithm", "str", private=False, required=True),
        "pub": KeyParameter("Public Key", "str", private=False, required=True),
    }
    binding = AKPBinding

    @property
    def is_private(self) -> bool:
        return False

    @property
    def public_key(self) -> MLDSAPublicKey:
        return self.raw_value

    @property
    def private_key(self) -> None:
        return None

    @classmethod
    def import_key(cls, value: t.Any, parameters: t.Any = None, password: t.Any = None) -> "AKPKey":
        """JWK(dict)만 받는다. 필수 멤버가 없거나 값이 맞지 않는 키는 키 묶음에서 빠진다 (RFC 7517 5절)"""
        if not isinstance(value, dict):
            raise InvalidKeyTypeError("AKP key must be a JWK")
        value = {k: v for k, v in value.items() if k != "priv"}
        if value.get("alg") not in PUBLIC_KEY_TYPES:
            raise InvalidKeyTypeError(f"Unsupported AKP alg: {value.get('alg')!r}")
        try:
            return super().import_key(value, parameters)
        except (JoseError, ValueError, TypeError) as e:
            raise InvalidKeyTypeError(f"Invalid AKP key: {e}") from e


class MLDSAAlgorithm(JWSAlgModel):
    key_type = "AKP"

    def __init__(self, name: str):
        self.name = name
        self.description = f"{name} (RFC 9964)"

    def sign(self, msg: bytes, key: t.Any) -> bytes:
        raise NotImplementedError("ML-DSA signing is not supported")

    def verify(self, msg: bytes, sig: bytes, key: AKPKey) -> bool:
        op_key = key.get_op_key("verify")
        if not isinstance(op_key, PUBLIC_KEY_TYPES[self.name]):
            return False
        try:
            op_key.verify(sig, msg)
        except InvalidSignature:
            return False
        return True


JWKRegistry.key_types[AKPKey.key_type] = AKPKey  # type: ignore[assignment]
for _name in PUBLIC_KEY_TYPES:
    JWSRegistry.register(MLDSAAlgorithm(_name))
