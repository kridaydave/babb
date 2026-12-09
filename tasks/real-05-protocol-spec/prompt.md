# Implement BRPC v1 Binary Framed Wire Protocol

Read `SPEC.md` and implement the binary wire encoder (`encode_frame`) and streaming incremental decoder (`StreamDecoder::feed`) in `src/lib.rs`.

Your implementation will be tested with:
- Arbitrary chunk splits (1-byte, 3-byte, random splits across header/payload/CRC boundaries)
- Multiple coalesced frames in one chunk
- Boundary payloads (0 bytes and 65,536 bytes)
- Strict rejection of invalid magic, unsupported version, unknown flag bits, oversized frames (> 65,536 bytes), and corrupted IEEE CRC-32 checksums.

Run `cargo test` to verify against the public starter tests.
