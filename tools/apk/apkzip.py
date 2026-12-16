"""Aligned ZIP writer + APK Signature Scheme v2 signer (pure Python +
`cryptography`). Stored entries are 4-byte aligned like zipalign does."""
import hashlib
import struct
import zlib

DOS_TIME, DOS_DATE = 0, (1 << 5) | 1  # 1980-01-01


def build_zip(entries, compress=False):
    """entries: list of (name, bytes, store: bool). Returns zip bytes.
    Everything is stored uncompressed unless compress=True: deflate's output depends on which zlib
    Python was built with (zlib and zlib-ng differ), and a release APK has to come out byte for byte the
    same on F-Droid's build server as on yours. (MuZiqMD's APK is 1.2 MB stored, 0.6 MB deflated.)"""
    out = bytearray()
    central = bytearray()
    for name, data, store in entries:
        store = store or not compress
        nb = name.encode()
        crc = zlib.crc32(data) & 0xFFFFFFFF
        if store:
            comp, method = data, 0
        else:
            c = zlib.compressobj(9, zlib.DEFLATED, -15)
            comp, method = c.compress(data) + c.flush(), 8
        offset = len(out)
        extra = b""
        if method == 0:
            pad = (-(offset + 30 + len(nb))) % 4
            extra = b"\x00" * pad
        out += struct.pack("<IHHHHHIIIHH", 0x04034B50, 20, 0x0800, method, DOS_TIME, DOS_DATE,
                           crc, len(comp), len(data), len(nb), len(extra)) + nb + extra + comp
        central += struct.pack("<IHHHHHHIIIHHHHHII", 0x02014B50, 20, 20, 0x0800, method, DOS_TIME, DOS_DATE,
                               crc, len(comp), len(data), len(nb), 0, 0, 0, 0, 0, offset) + nb
    cd_off = len(out)
    out += central
    out += struct.pack("<IHHHHIIH", 0x06054B50, 0, 0, len(entries), len(entries), len(central), cd_off, 0)
    return bytes(out)


def _lp(b):
    return struct.pack("<I", len(b)) + b


def _chunk_digest(sections):
    chunks = []
    for sec in sections:
        for i in range(0, len(sec), 1 << 20):
            c = sec[i:i + (1 << 20)]
            chunks.append(hashlib.sha256(b"\xa5" + struct.pack("<I", len(c)) + c).digest())
    return hashlib.sha256(b"\x5a" + struct.pack("<I", len(chunks)) + b"".join(chunks)).digest()


def sign_v2(apk, p12_path, password):
    # (only signing needs `cryptography`: an unsigned build for F-Droid doesn't)
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding
    from cryptography.hazmat.primitives.serialization import pkcs12
    with open(p12_path, "rb") as f:
        key, cert, _ = pkcs12.load_key_and_certificates(f.read(), password.encode())
    cert_der = cert.public_bytes(serialization.Encoding.DER)
    pub_der = key.public_key().public_bytes(serialization.Encoding.DER,
                                            serialization.PublicFormat.SubjectPublicKeyInfo)
    eocd = apk.rfind(b"PK\x05\x06")
    cd_size, cd_off = struct.unpack_from("<II", apk, eocd + 12)
    contents, cd, eocd_bytes = apk[:cd_off], apk[cd_off:cd_off + cd_size], apk[eocd:]

    ALG = 0x0103  # RSASSA-PKCS1-v1_5 with SHA2-256
    digest = _chunk_digest([contents, cd, eocd_bytes])
    digests = _lp(_lp(struct.pack("<I", ALG) + _lp(digest)))
    certs = _lp(_lp(cert_der))
    signed_data = digests + certs + _lp(b"")
    sig = key.sign(signed_data, padding.PKCS1v15(), hashes.SHA256())
    signer = _lp(signed_data) + _lp(_lp(struct.pack("<I", ALG) + _lp(sig))) + _lp(pub_der)
    v2_value = _lp(_lp(signer))

    pair = struct.pack("<QI", 4 + len(v2_value), 0x7109871A) + v2_value
    block_size = len(pair) + 8 + 16
    block = struct.pack("<Q", block_size) + pair + struct.pack("<Q", block_size) + b"APK Sig Block 42"
    new_eocd = bytearray(eocd_bytes)
    struct.pack_into("<I", new_eocd, 16, cd_off + len(block))
    return contents + block + cd + bytes(new_eocd)
