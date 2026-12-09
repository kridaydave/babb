# BRPC v1 Wire Format Specification

Every frame on the wire has the following exact big-endian binary layout:

| Offset | Size | Field | Description |
| --- | --- | --- | --- |
| 0 | 4 | `magic` | Exact ASCII bytes `b"BRPC"` (`0x42 0x52 0x50 0x43`) |
| 4 | 1 | `version` | Must be `0x01` |
| 5 | 1 | `flags` | Bit 0 (`0x01`): `FLAG_END_STREAM`. Bits 1..7 are reserved and MUST be 0. |
| 6 | 4 | `stream_id` | Unsigned 32-bit big-endian integer |
| 10 | 4 | `payload_len` | Unsigned 32-bit big-endian integer, max `65536` (`MAX_PAYLOAD_LEN`) |
| 14 | `payload_len` | `payload` | Raw payload bytes |
| `14 + payload_len` | 4 | `crc32` | Standard IEEE 802.3 CRC-32 (polynomial `0xEDB88320`, init `0xFFFFFFFF`, final XOR `0xFFFFFFFF`), big-endian `u32`, computed over bytes `0 .. 14 + payload_len` (header + payload). |

## Error Requirements (`DecodeError`)
- `InvalidMagic`: first 4 bytes are not `b"BRPC"` (should be detected as soon as 4 bytes are buffered)
- `UnsupportedVersion(u8)`: version byte != `1`
- `InvalidFlags(u8)`: `(flags & !0x01) != 0`
- `PayloadTooLarge(u32)`: `payload_len > 65536` (must be rejected as soon as the 14-byte header arrives, without waiting for the oversized payload!)
- `CrcMismatch { expected: u32, actual: u32 }`: CRC mismatch on frame completion

`encode_frame` must return `Err(EncodeError::PayloadTooLarge(len))` if `frame.payload.len() > 65536` or `Err(EncodeError::InvalidFlags(flags))` if `(frame.flags & !0x01) != 0`.
