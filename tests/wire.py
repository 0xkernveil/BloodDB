"""Independent v0 byte oracle. No production code, platform CRC or native layout."""
from pathlib import Path
import struct

GOLDEN = Path(__file__).parent / "fixtures/binary"
MAGIC = b"BLDB\r\n\x1a\n"


def crc32c(data):
    result = 0xffffffff
    for byte in data:
        result ^= byte
        for _ in range(8):
            result = (result >> 1) ^ (0x82f63b78 if result & 1 else 0)
    return result ^ 0xffffffff


def sealed(data):
    return data + struct.pack("<I", crc32c(data))


def header(uuid=bytes(range(16)), version=1, features=0, algo=1):
    return sealed(struct.pack("<8sHHIB16s27x", MAGIC, version, 64, features, algo, uuid))


def frame(rev, prev, key=b"k", value=b"{}", kind=None, flags=0):
    if kind is None:
        kind = 1 if value else 2
    prefix = struct.pack("<4sBBHQQIII", b"REC1", kind, flags, 0, rev, prev,
                         len(key), len(value), 44 + len(key) + len(value))
    return sealed(sealed(prefix) + key + value)


def fixtures():
    first = frame(1, 0, value=b'{"n":1.2300}')
    second = frame(2, 64, value=b"")
    log = header() + first + second
    return {
        "empty.bin": header(),
        "history.bin": log + frame(3, 64 + len(first), value=b'{"n":1.2300}'),
        "torn-header.bin": header() + first + second[:23],
        "torn-trailer.bin": log[:-1],
        "bad-crc.bin": log[:-1] + bytes([log[-1] ^ 1]),
        "unsupported.bin": header(features=1),
    }


if __name__ == "__main__":
    assert crc32c(b"123456789") == 0xe3069283
    GOLDEN.mkdir(parents=True, exist_ok=True)
    for name, blob in fixtures().items():
        (GOLDEN / name).write_bytes(blob)
