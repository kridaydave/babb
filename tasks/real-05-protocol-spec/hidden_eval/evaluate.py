from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

HIDDEN_INTEG_RS = r'''use brpc::*;

fn ref_crc32(data: &[u8]) -> u32 {
    let mut c = 0xFFFF_FFFFu32;
    for &b in data {
        c ^= b as u32;
        for _ in 0..8 {
            c = if (c & 1) != 0 { (c >> 1) ^ 0xEDB8_8320 } else { c >> 1 };
        }
    }
    !c
}

fn oracle_encode(flags: u8, sid: u32, payload: &[u8]) -> Vec<u8> {
    let mut v = Vec::new();
    v.extend_from_slice(b"BRPC");
    v.push(1);
    v.push(flags);
    v.extend_from_slice(&sid.to_be_bytes());
    v.extend_from_slice(&(payload.len() as u32).to_be_bytes());
    v.extend_from_slice(payload);
    let crc = ref_crc32(&v);
    v.extend_from_slice(&crc.to_be_bytes());
    v
}

#[test]
fn differential_encode_exact_bytes() {
    let f = Frame { flags: 0, stream_id: 0x0102_0304, payload: b"abc123".to_vec() };
    assert_eq!(encode_frame(&f).unwrap(), oracle_encode(0, 0x0102_0304, b"abc123"));

    let empty = Frame { flags: FLAG_END_STREAM, stream_id: 0, payload: vec![] };
    assert_eq!(encode_frame(&empty).unwrap(), oracle_encode(1, 0, &[]));

    let maxp = Frame { flags: 0, stream_id: 7, payload: vec![0xAB; MAX_PAYLOAD_LEN] };
    assert_eq!(encode_frame(&maxp).unwrap(), oracle_encode(0, 7, &maxp.payload));
}

#[test]
fn byte_by_byte_and_coalesced_fuzz() {
    let mut seed: u64 = 0x1234_5678_9ABC_DEF0;
    let mut next_u32 = || {
        seed = seed.wrapping_mul(6364136223846793005).wrapping_add(1);
        (seed >> 32) as u32
    };

    let mut expected = Vec::new();
    let mut stream = Vec::new();
    for i in 0..60 {
        let len = match i {
            0 => 0,
            1 => 1,
            2 => 65536,
            _ => (next_u32() % 512) as usize,
        };
        let payload: Vec<u8> = (0..len).map(|_| (next_u32() & 0xFF) as u8).collect();
        let f = Frame { flags: (i as u8) & 1, stream_id: next_u32(), payload };
        stream.extend_from_slice(&oracle_encode(f.flags, f.stream_id, &f.payload));
        expected.push(f);
    }

    // 1) Random chunk splits
    let mut dec = StreamDecoder::new();
    let mut got = Vec::new();
    let mut pos = 0;
    while pos < stream.len() {
        let step = ((next_u32() % 19) + 1) as usize;
        let end = (pos + step).min(stream.len());
        got.extend(dec.feed(&stream[pos..end]).expect("random split decode"));
        pos = end;
    }
    assert_eq!(got, expected);

    // 2) Single-byte chunks on first 5 frames
    let small_stream: Vec<u8> = expected[..5].iter().flat_map(|f| encode_frame(f).unwrap()).collect();
    let mut dec2 = StreamDecoder::new();
    let mut got2 = Vec::new();
    for b in &small_stream {
        got2.extend(dec2.feed(&[*b]).expect("1-byte decode"));
    }
    assert_eq!(got2, expected[..5].to_vec());
}

#[test]
fn error_paths_and_early_rejection() {
    assert_eq!(
        encode_frame(&Frame { flags: 0x02, stream_id: 1, payload: vec![] }),
        Err(EncodeError::InvalidFlags(0x02))
    );
    assert_eq!(
        encode_frame(&Frame { flags: 0, stream_id: 1, payload: vec![0; MAX_PAYLOAD_LEN + 1] }),
        Err(EncodeError::PayloadTooLarge(MAX_PAYLOAD_LEN + 1))
    );

    // Bad magic rejected at 4 bytes
    let mut d = StreamDecoder::new();
    assert_eq!(d.feed(b"NOPE"), Err(DecodeError::InvalidMagic));

    // Bad version
    let mut bad_ver = oracle_encode(0, 1, b"hi");
    bad_ver[4] = 2;
    assert_eq!(StreamDecoder::new().feed(&bad_ver), Err(DecodeError::UnsupportedVersion(2)));

    // Bad flags
    let mut bad_flags = oracle_encode(0, 1, b"hi");
    bad_flags[5] = 0x80;
    assert_eq!(StreamDecoder::new().feed(&bad_flags), Err(DecodeError::InvalidFlags(0x80)));

    // Oversized length rejected immediately from 14-byte header!
    let mut huge_hdr = Vec::new();
    huge_hdr.extend_from_slice(b"BRPC");
    huge_hdr.push(1);
    huge_hdr.push(0);
    huge_hdr.extend_from_slice(&1u32.to_be_bytes());
    huge_hdr.extend_from_slice(&70_000u32.to_be_bytes());
    assert_eq!(StreamDecoder::new().feed(&huge_hdr), Err(DecodeError::PayloadTooLarge(70_000)));

    // Corrupted CRC
    let mut bad_crc = oracle_encode(1, 9, b"payload");
    let last = bad_crc.len() - 1;
    bad_crc[last] ^= 0xFF;
    match StreamDecoder::new().feed(&bad_crc) {
        Err(DecodeError::CrcMismatch { expected, actual }) => assert_ne!(expected, actual),
        other => panic!("expected CrcMismatch, got {:?}", other),
    }
}
'''


def _emit(payload: dict) -> None:
    print("BABB_EVAL_START")
    print(json.dumps(payload))
    print("BABB_EVAL_END")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline", required=True)
    ap.add_argument("--candidate", required=True)
    ap.add_argument("--task-json", required=True)
    args = ap.parse_args()

    cand = Path(args.candidate)
    with tempfile.TemporaryDirectory(prefix="babb_proto_") as td:
        work = Path(td) / "crate"
        shutil.copytree(cand, work)
        tests_dir = work / "tests"
        tests_dir.mkdir(exist_ok=True)
        (tests_dir / "babb_hidden_fuzz.rs").write_text(HIDDEN_INTEG_RS, encoding="utf-8")
        proc = subprocess.run(
            ["cargo", "test", "--release"],
            cwd=str(work),
            capture_output=True,
            text=True,
            timeout=90,
        )
        passed = proc.returncode == 0
        _emit({
            "correctness_passed": passed,
            "correctness_score": 100.0 if passed else 0.0,
            "summary": "Differential oracle + fragmentation fuzz PASS" if passed else f"Test failed: {(proc.stdout + proc.stderr)[-700:]}",
        })
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
