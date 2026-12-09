pub const MAGIC: [u8; 4] = *b"BRPC";
pub const VERSION: u8 = 1;
pub const FLAG_END_STREAM: u8 = 0x01;
pub const MAX_PAYLOAD_LEN: usize = 65_536;
const HEADER_LEN: usize = 14;
const CRC_LEN: usize = 4;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Frame {
    pub flags: u8,
    pub stream_id: u32,
    pub payload: Vec<u8>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum EncodeError {
    PayloadTooLarge(usize),
    InvalidFlags(u8),
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum DecodeError {
    InvalidMagic,
    UnsupportedVersion(u8),
    InvalidFlags(u8),
    PayloadTooLarge(u32),
    CrcMismatch { expected: u32, actual: u32 },
}

pub fn crc32_ieee(data: &[u8]) -> u32 {
    let mut crc: u32 = 0xFFFF_FFFF;
    for &byte in data {
        crc ^= byte as u32;
        for _ in 0..8 {
            let mask = (crc & 1).wrapping_neg();
            crc = (crc >> 1) ^ (0xEDB8_8320 & mask);
        }
    }
    !crc
}

pub fn encode_frame(frame: &Frame) -> Result<Vec<u8>, EncodeError> {
    if (frame.flags & !FLAG_END_STREAM) != 0 {
        return Err(EncodeError::InvalidFlags(frame.flags));
    }
    if frame.payload.len() > MAX_PAYLOAD_LEN {
        return Err(EncodeError::PayloadTooLarge(frame.payload.len()));
    }
    let mut out = Vec::with_capacity(HEADER_LEN + frame.payload.len() + CRC_LEN);
    out.extend_from_slice(&MAGIC);
    out.push(VERSION);
    out.push(frame.flags);
    out.extend_from_slice(&frame.stream_id.to_be_bytes());
    out.extend_from_slice(&(frame.payload.len() as u32).to_be_bytes());
    out.extend_from_slice(&frame.payload);
    let crc = crc32_ieee(&out);
    out.extend_from_slice(&crc.to_be_bytes());
    Ok(out)
}

#[derive(Default)]
pub struct StreamDecoder {
    buf: Vec<u8>,
}

impl StreamDecoder {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn feed(&mut self, chunk: &[u8]) -> Result<Vec<Frame>, DecodeError> {
        self.buf.extend_from_slice(chunk);
        let mut frames = Vec::new();
        let mut offset = 0usize;

        loop {
            let rem = &self.buf[offset..];
            if rem.len() >= 4 && rem[0..4] != MAGIC {
                self.buf.drain(..offset);
                return Err(DecodeError::InvalidMagic);
            }
            if rem.len() < HEADER_LEN {
                break;
            }
            let ver = rem[4];
            if ver != VERSION {
                self.buf.drain(..offset);
                return Err(DecodeError::UnsupportedVersion(ver));
            }
            let flags = rem[5];
            if (flags & !FLAG_END_STREAM) != 0 {
                self.buf.drain(..offset);
                return Err(DecodeError::InvalidFlags(flags));
            }
            let stream_id = u32::from_be_bytes([rem[6], rem[7], rem[8], rem[9]]);
            let payload_len = u32::from_be_bytes([rem[10], rem[11], rem[12], rem[13]]);
            if (payload_len as usize) > MAX_PAYLOAD_LEN {
                self.buf.drain(..offset);
                return Err(DecodeError::PayloadTooLarge(payload_len));
            }
            let total_len = HEADER_LEN + (payload_len as usize) + CRC_LEN;
            if rem.len() < total_len {
                break;
            }
            let body_end = HEADER_LEN + (payload_len as usize);
            let expected_crc = crc32_ieee(&rem[..body_end]);
            let actual_crc = u32::from_be_bytes([
                rem[body_end],
                rem[body_end + 1],
                rem[body_end + 2],
                rem[body_end + 3],
            ]);
            if expected_crc != actual_crc {
                self.buf.drain(..offset);
                return Err(DecodeError::CrcMismatch {
                    expected: expected_crc,
                    actual: actual_crc,
                });
            }
            frames.push(Frame {
                flags,
                stream_id,
                payload: rem[HEADER_LEN..body_end].to_vec(),
            });
            offset += total_len;
        }

        if offset > 0 {
            self.buf.drain(..offset);
        }
        Ok(frames)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn roundtrip_single_frame() {
        let f = Frame {
            flags: FLAG_END_STREAM,
            stream_id: 42,
            payload: b"hello brpc".to_vec(),
        };
        let wire = encode_frame(&f).expect("encode");
        let mut dec = StreamDecoder::new();
        let out = dec.feed(&wire).expect("decode");
        assert_eq!(out, vec![f]);
    }
}
