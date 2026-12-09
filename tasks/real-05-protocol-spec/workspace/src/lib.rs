pub const MAGIC: [u8; 4] = *b"BRPC";
pub const VERSION: u8 = 1;
pub const FLAG_END_STREAM: u8 = 0x01;
pub const MAX_PAYLOAD_LEN: usize = 65_536;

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

pub fn encode_frame(_frame: &Frame) -> Result<Vec<u8>, EncodeError> {
    todo!("implement BRPC v1 frame encoder per SPEC.md")
}

#[derive(Default)]
pub struct StreamDecoder {
    _buf: Vec<u8>,
}

impl StreamDecoder {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn feed(&mut self, _chunk: &[u8]) -> Result<Vec<Frame>, DecodeError> {
        todo!("implement streaming BRPC v1 frame decoder per SPEC.md")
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
