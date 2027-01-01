// SPDX-License-Identifier: GPL-2.0-only
// Extract a private stock MDLA functional vector without executing its library.
use std::{
    env,
    ffi::CStr,
    fs::{File, OpenOptions},
    io::{Read, Write},
    os::unix::fs::OpenOptionsExt,
    process::ExitCode,
};

const MAX_INPUT: u64 = 32 * 1024 * 1024;
const PARTS: [(&str, usize); 6] = [
    ("Command", 448),
    ("Activation_1", 528192),
    ("Weight_1", 1536),
    ("QuantTableAdd_1", 128),
    ("Golden_1", 31744),
    ("Golden_Mask_1", 31744),
];
const MAXPOWER_PARTS: [(&str, usize); 7] = [
    ("Command", 448),
    ("Activation_1", 574592),
    ("Weight_1", 294912),
    ("ChWCoeffTableAdd_1", 1024),
    ("ChWCoeffTableMul_1", 512),
    ("Golden_1", 2097152),
    ("Golden_Mask_1", 2097152),
];

fn layout(
    maxpower: bool,
) -> (
    &'static [u8; 8],
    &'static str,
    &'static [(&'static str, usize)],
) {
    if maxpower {
        (b"MDLAVEC2", "MaxPower_1", &MAXPOWER_PARTS)
    } else {
        (b"MDLAVEC1", "conv2d_depthwise", &PARTS)
    }
}

fn span(bytes: &[u8], offset: u64, size: u64) -> Result<&[u8], String> {
    let end = offset.checked_add(size).ok_or("ELF range overflow")?;
    let start = usize::try_from(offset).map_err(|_| "ELF offset overflow")?;
    let end = usize::try_from(end).map_err(|_| "ELF size overflow")?;
    bytes.get(start..end).ok_or("ELF range exceeds file".into())
}
fn u16_at(bytes: &[u8], offset: usize) -> Result<u16, String> {
    Ok(u16::from_le_bytes(
        span(bytes, offset as u64, 2)?.try_into().unwrap(),
    ))
}
fn u32_at(bytes: &[u8], offset: usize) -> Result<u32, String> {
    Ok(u32::from_le_bytes(
        span(bytes, offset as u64, 4)?.try_into().unwrap(),
    ))
}
fn u64_at(bytes: &[u8], offset: usize) -> Result<u64, String> {
    Ok(u64::from_le_bytes(
        span(bytes, offset as u64, 8)?.try_into().unwrap(),
    ))
}

struct Elf<'a> {
    bytes: &'a [u8],
    loads: Vec<(u64, u64, u64)>,
    sections: Vec<&'a [u8]>,
}
impl<'a> Elf<'a> {
    fn new(bytes: &'a [u8]) -> Result<Self, String> {
        if span(bytes, 0, 7)? != b"\x7fELF\x02\x01\x01"
            || u16_at(bytes, 16)? != 3
            || u16_at(bytes, 18)? != 183
            || u32_at(bytes, 20)? != 1
            || u16_at(bytes, 52)? != 64
            || u16_at(bytes, 54)? != 56
            || u16_at(bytes, 58)? != 64
        {
            return Err("expected a little-endian AArch64 ELF64 shared library".into());
        }
        let phoff = u64_at(bytes, 32)?;
        let shoff = u64_at(bytes, 40)?;
        let phnum = u16_at(bytes, 56)? as u64;
        let shnum = u16_at(bytes, 60)? as u64;
        if phnum == 0 || phnum > 256 || shnum == 0 || shnum > 4096 {
            return Err("invalid ELF table count".into());
        }
        let programs = span(bytes, phoff, phnum * 56)?;
        let mut loads = Vec::new();
        for p in programs.chunks_exact(56) {
            if u32_at(p, 0)? == 1 {
                let offset = u64_at(p, 8)?;
                let address = u64_at(p, 16)?;
                let size = u64_at(p, 32)?;
                span(bytes, offset, size)?;
                address.checked_add(size).ok_or("ELF address overflow")?;
                loads.push((offset, address, size));
            }
        }
        let sections = span(bytes, shoff, shnum * 64)?.chunks_exact(64).collect();
        Ok(Self {
            bytes,
            loads,
            sections,
        })
    }
    fn address(&self, address: u64, size: u64) -> Result<&'a [u8], String> {
        let mut found = None;
        for &(offset, base, length) in &self.loads {
            if let Some(delta) = address.checked_sub(base)
                && delta.checked_add(size).is_some_and(|end| end <= length)
            {
                if found.is_some() {
                    return Err("ambiguous ELF load mapping".into());
                }
                found = Some(span(self.bytes, offset + delta, size)?);
            }
        }
        found.ok_or("symbol has no file-backed load mapping".into())
    }
    fn symbol(&self, name: &str, expected: usize) -> Result<&'a [u8], String> {
        let mut found = None;
        for sec in &self.sections {
            if u32_at(sec, 4)? != 11 {
                continue;
            }
            if u64_at(sec, 56)? != 24 || u64_at(sec, 32)? % 24 != 0 {
                return Err("invalid ELF dynamic symbol table".into());
            }
            let strings = self
                .sections
                .get(u32_at(sec, 40)? as usize)
                .ok_or("invalid string table link")?;
            if u32_at(strings, 4)? != 3 {
                return Err("symbol names do not reference a string table".into());
            }
            let strings = span(self.bytes, u64_at(strings, 24)?, u64_at(strings, 32)?)?;
            for sym in span(self.bytes, u64_at(sec, 24)?, u64_at(sec, 32)?)?.chunks_exact(24) {
                let offset = u32_at(sym, 0)? as usize;
                let text = strings.get(offset..).ok_or("invalid symbol name offset")?;
                let text =
                    CStr::from_bytes_until_nul(text).map_err(|_| "unterminated symbol name")?;
                if text.to_bytes() != name.as_bytes() {
                    continue;
                }
                if sym[4] & 0xf != 1 || u16_at(sym, 6)? == 0 || u64_at(sym, 16)? != expected as u64
                {
                    return Err(format!("unexpected symbol type or size for {name}"));
                }
                if found.is_some() {
                    return Err(format!("duplicate symbol {name}"));
                }
                found = Some(self.address(u64_at(sym, 8)?, expected as u64)?);
            }
        }
        found.ok_or(format!("missing {name}"))
    }
}
fn vector(bytes: &[u8], maxpower: bool) -> Result<Vec<u8>, String> {
    let elf = Elf::new(bytes)?;
    let (magic, prefix, parts) = layout(maxpower);
    let mut output = magic.to_vec();
    for &(_, size) in parts {
        output.extend_from_slice(&(size as u32).to_le_bytes());
    }
    for &(name, size) in parts {
        output.extend_from_slice(elf.symbol(&format!("{prefix}_{name}"), size)?);
    }
    Ok(output)
}
fn run() -> Result<(), String> {
    let mut args = env::args().skip(1).collect::<Vec<_>>();
    let maxpower = args
        .first()
        .is_some_and(|argument| argument == "--maxpower");
    if maxpower {
        args.remove(0);
    }
    if args.len() != 2 {
        return Err(
            "usage: mt6885-apu-vector [--maxpower] DEVICE_OWNED_LIBMDLA_UT.so OUTPUT.vec".into(),
        );
    }
    let mut input = Vec::new();
    File::open(&args[0])
        .map_err(|e| e.to_string())?
        .take(MAX_INPUT + 1)
        .read_to_end(&mut input)
        .map_err(|e| e.to_string())?;
    if input.len() as u64 > MAX_INPUT {
        return Err("input exceeds 32 MiB".into());
    }
    let bytes = vector(&input, maxpower)?;
    let mut output = OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(&args[1])
        .map_err(|e| e.to_string())?;
    output.write_all(&bytes).map_err(|e| e.to_string())?;
    output.sync_all().map_err(|e| e.to_string())?;
    for &(name, size) in layout(maxpower).2 {
        println!("{name} {size} bytes");
    }
    println!("Private vector written. No hardware workload was submitted.");
    Ok(())
}
fn main() -> ExitCode {
    match run() {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            eprintln!("{error}");
            ExitCode::FAILURE
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn range_checks() {
        assert_eq!(span(b"abcd", 1, 2).unwrap(), b"bc");
        assert!(span(b"", u64::MAX, 2).is_err());
        assert!(span(b"abcd", 3, 2).is_err());
    }
    #[test]
    fn truncated_inputs_are_rejected() {
        for length in 0..64 {
            for maxpower in [false, true] {
                assert!(vector(&vec![0; length], maxpower).is_err());
            }
        }
    }
    #[test]
    fn file_and_virtual_offsets_differ() {
        let elf = Elf {
            bytes: b"xxxxabcd",
            loads: vec![(4, 0x1000, 4)],
            sections: vec![],
        };
        assert_eq!(elf.address(0x1001, 2).unwrap(), b"bc");
        assert!(elf.address(0x1000, 5).is_err());
        assert!(elf.address(u64::MAX, 2).is_err());
    }
    #[test]
    fn ambiguous_segments_are_rejected() {
        let elf = Elf {
            bytes: b"abcd",
            loads: vec![(0, 0x1000, 4), (0, 0x1000, 4)],
            sections: vec![],
        };
        assert!(elf.address(0x1000, 1).is_err());
    }
    #[test]
    fn missing_symbols_are_rejected() {
        let elf = Elf {
            bytes: b"",
            loads: vec![],
            sections: vec![],
        };
        assert!(elf.symbol("missing", 1).is_err());
    }
    #[test]
    fn vector_header_size() {
        assert_eq!(8 + PARTS.len() * 4, 32);
        assert_eq!(
            PARTS.iter().map(|(_, size)| size).sum::<usize>() + 32,
            593824
        );
    }
    #[test]
    fn maxpower_header_size() {
        let (magic, prefix, parts) = layout(true);
        assert_eq!(magic, b"MDLAVEC2");
        assert_eq!(prefix, "MaxPower_1");
        assert_eq!(8 + parts.len() * 4, 36);
        assert_eq!(
            parts.iter().map(|(_, size)| size).sum::<usize>() + 36,
            5065828
        );
    }
}
