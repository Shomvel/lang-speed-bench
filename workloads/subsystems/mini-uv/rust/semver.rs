//! Stable Cargo requirements as half-open intervals, then finite version sets.
#[derive(Clone, Copy, Default, PartialEq, Eq, PartialOrd, Ord)]
pub(super) struct Version(u32, u32, u32);

impl Version {
    fn prefix(text: &[u8]) -> Result<(Self, usize), ()> {
        let mut value = [0u32; 3];
        let mut i = 0;
        for field in text.split(|&c| c == b'.') {
            if i == 3
                || field.is_empty()
                || field.len() > 8
                || (field[0] == b'0' && field.len() != 1)
            {
                return Err(());
            }
            for &c in field {
                if !c.is_ascii_digit() {
                    return Err(());
                }
                value[i] = value[i] * 10 + u32::from(c - b'0');
            }
            i += 1;
        }
        Ok((Self(value[0], value[1], value[2]), i))
    }

    pub(super) fn parse(text: &[u8]) -> Result<Self, ()> {
        let (v, parts) = Self::prefix(text)?;
        if parts == 3 {
            Ok(v)
        } else {
            Err(())
        }
    }

    // Advance a prefix, resetting less significant fields to zero.
    fn after(self, i: usize) -> Self {
        match i {
            0 => Self(self.0 + 1, 0, 0),
            1 => Self(self.0, self.1 + 1, 0),
            _ => Self(self.0, self.1, self.2 + 1),
        }
    }
}

pub(super) struct Interval {
    pub lo: Version,
    pub hi: Version,
}

impl Interval {
    pub(super) fn parse(req: &[u8]) -> Result<Self, ()> {
        let first = Version(0, 0, 0);
        let end = Version(100_000_000, 0, 0);
        let (mut lo, mut hi) = (first, end);
        if req == b"*" {
            return Ok(Self { lo, hi });
        }
        for part in req.split(|&c| c == b',') {
            let split = part.iter().position(u8::is_ascii_digit).ok_or(())?;
            let (op, text) = part.split_at(split);
            let (v, digits) = Version::prefix(text)?;
            let (lower, upper) = match op {
                b"" | b"^" => {
                    let stable = if v.0 != 0 || digits == 1 {
                        0
                    } else if v.1 != 0 || digits == 2 {
                        1
                    } else {
                        2
                    };
                    (v, v.after(stable))
                }
                b"~" => (v, v.after(if digits == 1 { 0 } else { 1 })),
                b"=" => (v, v.after(digits - 1)),
                b">=" => (v, end),
                b">" => (v.after(digits - 1), end),
                b"<=" => (first, v.after(digits - 1)),
                b"<" => (first, v),
                _ => return Err(()),
            };
            lo = lo.max(lower);
            hi = hi.min(upper);
        }
        Ok(Self { lo, hi })
    }
}
