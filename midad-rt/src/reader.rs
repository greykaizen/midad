//! Fast zero-allocation binary cursor matching MIDAD Python/Kotlin encodings.

pub struct Cursor<'a> {
    pub data: &'a [u8],
    pub pos: usize,
}

impl<'a> Cursor<'a> {
    #[inline]
    pub fn new(data: &'a [u8]) -> Self {
        Self { data, pos: 0 }
    }

    #[inline]
    pub fn u8(&mut self) -> u8 {
        let v = self.data[self.pos];
        self.pos += 1;
        v
    }

    #[inline]
    pub fn u16(&mut self) -> u16 {
        let b = &self.data[self.pos..self.pos + 2];
        self.pos += 2;
        u16::from_le_bytes([b[0], b[1]])
    }

    #[inline]
    pub fn u32(&mut self) -> u32 {
        let b = &self.data[self.pos..self.pos + 4];
        self.pos += 4;
        u32::from_le_bytes([b[0], b[1], b[2], b[3]])
    }

    #[inline]
    pub fn f32(&mut self) -> f32 {
        let b = &self.data[self.pos..self.pos + 4];
        self.pos += 4;
        f32::from_le_bytes([b[0], b[1], b[2], b[3]])
    }

    #[inline]
    pub fn varint(&mut self) -> usize {
        let mut res: usize = 0;
        let mut shift: u32 = 0;
        loop {
            let b = self.u8();
            res |= ((b & 0x7F) as usize) << shift;
            if (b & 0x80) == 0 {
                return res;
            }
            shift += 7;
        }
    }

    #[inline]
    pub fn zigzag(&mut self) -> i32 {
        let v = self.varint() as u32;
        ((v >> 1) as i32) ^ (-((v & 1) as i32))
    }

    #[inline]
    pub fn u255(&mut self) -> i32 {
        let b0 = self.u8();
        if b0 < 253 {
            b0 as i32
        } else if b0 == 253 {
            253 + (self.u8() as i32)
        } else if b0 == 254 {
            509 + (self.u8() as i32)
        } else {
            self.varint() as i32
        }
    }

    #[inline]
    pub fn slice(&mut self, len: usize) -> &'a [u8] {
        let s = &self.data[self.pos..self.pos + len];
        self.pos += len;
        s
    }

    #[inline]
    pub fn magic4(&mut self) -> &[u8] {
        self.slice(4)
    }

    #[inline]
    pub fn skip_str(&mut self) {
        let n = self.varint();
        self.pos += n;
    }
}
