"""Web Push용 VAPID 키 한 쌍을 만들어 환경 변수 형식(VAPID_PUBLIC_KEY, VAPID_PRIVATE_KEY)으로 출력한다.

python scripts/generate_vapid_keys.py
"""

from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from py_vapid import Vapid02
from py_vapid.utils import b64urlencode, num_to_bytes


def main() -> None:
    vapid = Vapid02()
    vapid.generate_keys()
    public_key = vapid.public_key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    private_key = num_to_bytes(vapid.private_key.private_numbers().private_value, 32)
    print(f"VAPID_PUBLIC_KEY={b64urlencode(public_key)}")
    print(f"VAPID_PRIVATE_KEY={b64urlencode(private_key)}")


if __name__ == "__main__":
    main()
