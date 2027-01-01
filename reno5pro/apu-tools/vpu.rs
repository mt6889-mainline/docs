// SPDX-License-Identifier: GPL-2.0-only
// Offline staging of the MT6885 Xtensa boot images. No hardware access.

use super::{Image, MTK_HEADER_SIZE, bounded_range, word};

type Result<T> = std::result::Result<T, String>;
const RESET_BASES: [u32; 3] = [0x7da00000, 0x7e300000, 0x7ec00000];

pub(super) struct Region {
    pub name: &'static str,
    pub address: u32,
    pub bytes: Vec<u8>,
}

pub(super) struct CoreImage {
    pub core: usize,
    pub entry: u32,
    pub regions: Vec<Region>,
    pub load_segments: usize,
    pub zero_fill_bytes: usize,
}

#[derive(Clone, Debug, Eq, Ord, PartialEq, PartialOrd)]
struct Segment {
    source: usize,
    address: u32,
    memory: u32,
    file: u32,
}

fn half(data: &[u8], offset: usize) -> Result<u16> {
    let bytes = data
        .get(offset..offset.checked_add(2).ok_or("halfword overflow")?)
        .ok_or("truncated ELF halfword")?;
    Ok(u16::from_le_bytes(bytes.try_into().unwrap()))
}

fn region(name: &'static str, address: u32, size: usize) -> Result<Region> {
    let mut bytes = Vec::new();
    bytes
        .try_reserve_exact(size)
        .map_err(|_| "could not allocate VPU staging memory")?;
    bytes.resize(size, 0);
    Ok(Region {
        name,
        address,
        bytes,
    })
}

fn stage_core(
    image: &[u8],
    base: usize,
    core: usize,
    mut metadata: Vec<Segment>,
) -> Result<CoreImage> {
    let elf = image.get(base..).ok_or("ELF offset outside code data")?;
    if elf.get(..7) != Some(b"\x7fELF\x01\x01\x01".as_slice())
        || half(elf, 16)? != 2
        || half(elf, 18)? != 94
        || word(elf, 20)? != 1
        || half(elf, 40)? != 52
        || half(elf, 42)? != 32
    {
        return Err("unsupported VPU boot ELF class, machine or header".into());
    }
    let entry = word(elf, 24)?;
    if entry != RESET_BASES[core] {
        return Err("unexpected VPU reset entry".into());
    }
    let count = half(elf, 44)? as usize;
    if count == 0 || count > 64 {
        return Err("invalid VPU program-header count".into());
    }
    let table = word(elf, 28)? as usize;
    if table < 52 {
        return Err("VPU program table overlaps the ELF header".into());
    }
    bounded_range(table, count * 32, elf.len())?;
    let reset = RESET_BASES[core];
    let mut result = CoreImage {
        core,
        entry,
        regions: vec![
            region("reset", reset, 0x100000)?,
            region("main", reset + 0x100000, 0x300000)?,
            region("dmem", 0x7ff00000, 0x40000)?,
            region("imem", 0x7ff40000, 0x30000)?,
        ],
        load_segments: 0,
        zero_fill_bytes: 0,
    };
    let mut initialized = Vec::new();
    let mut destinations = Vec::new();
    let mut executable_entry = false;
    for index in 0..count {
        let header = table + index * 32;
        if word(elf, header)? != 1 {
            continue;
        }
        let offset = word(elf, header + 4)? as usize;
        let address = word(elf, header + 8)?;
        let physical = word(elf, header + 12)?;
        let file = word(elf, header + 16)?;
        let memory = word(elf, header + 20)?;
        let flags = word(elf, header + 24)?;
        if file > memory || physical != address {
            return Err("VPU ELF has an invalid load extent or split address".into());
        }
        bounded_range(offset, file as usize, elf.len())?;
        if memory == 0 {
            continue;
        }
        let end = address.checked_add(memory).ok_or("VPU address overflow")?;
        if destinations
            .iter()
            .any(|&(start, stop)| address < stop && start < end)
        {
            return Err("overlapping VPU load segments".into());
        }
        destinations.push((address, end));
        let destination = result
            .regions
            .iter_mut()
            .find(|region| {
                address >= region.address
                    && u64::from(end) <= u64::from(region.address) + region.bytes.len() as u64
            })
            .ok_or("VPU load segment is outside the supported memory banks")?;
        let start = (address - destination.address) as usize;
        destination.bytes[start..start + file as usize]
            .copy_from_slice(&elf[offset..offset + file as usize]);
        result.load_segments += 1;
        result.zero_fill_bytes += (memory - file) as usize;
        executable_entry |= entry >= address && entry < address + file && flags & 1 != 0;
        if file != 0 {
            initialized.push(Segment {
                source: base + offset,
                address,
                memory,
                file,
            });
        }
    }
    initialized.sort();
    metadata.sort();
    if !executable_entry || initialized != metadata {
        return Err("VPU ELF load segments disagree with the partition metadata or entry".into());
    }
    Ok(result)
}

pub(super) fn prepare(data: &[u8], parsed: &Image) -> Result<Vec<CoreImage>> {
    if parsed.code_count == 0 {
        return Err("this partition has no VPU boot code".into());
    }
    let payload = &data[MTK_HEADER_SIZE..];
    let code_bytes = word(payload, 60)? as usize;
    if code_bytes == 0 || code_bytes > parsed.image_size {
        return Err("invalid boot-code data size".into());
    }
    let image = &payload[bounded_range(parsed.header_size, code_bytes, payload.len())?];
    let mut metadata = [Vec::new(), Vec::new(), Vec::new()];
    let table = word(payload, 56)? as usize;
    for index in 0..parsed.code_count {
        let header = table + index * 20;
        let mask = word(payload, header)? & 0xf;
        if !matches!(mask, 1 | 2 | 4) {
            return Err("unsupported VPU code core mask".into());
        }
        metadata[mask.trailing_zeros() as usize].push(Segment {
            source: word(payload, header + 4)? as usize,
            address: word(payload, header + 8)?,
            memory: word(payload, header + 12)?,
            file: word(payload, header + 16)?,
        });
    }
    let mut cores = Vec::new();
    for (core, entries) in metadata.into_iter().enumerate() {
        if entries.is_empty() {
            continue;
        }
        let candidates: Vec<_> = image
            .windows(4)
            .enumerate()
            .filter(|&(offset, magic)| {
                magic == b"\x7fELF" && word(image, offset + 24).ok() == Some(RESET_BASES[core])
            })
            .map(|(offset, _)| offset)
            .take(2)
            .collect();
        if candidates.len() != 1 {
            return Err("VPU boot ELF is missing or ambiguous".into());
        }
        cores.push(stage_core(image, candidates[0], core, entries)?);
    }
    Ok(cores)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{parse, tests::put};

    fn fixture() -> Vec<u8> {
        let mut data = vec![0; 512 + 160 + 512];
        put(&mut data, 0, 0x58881688);
        put(&mut data, 4, 160 + 512);
        data[8..16].copy_from_slice(b"cam_vpu1");
        put(&mut data, 0x30, 0x58891689);
        put(&mut data, 0x34, 512);
        put(&mut data, 0x38, 1);
        let p = &mut data[512..];
        put(p, 0, 0x21005000);
        put(p, 40, 160);
        put(p, 44, 512);
        put(p, 52, 3);
        put(p, 56, 100);
        put(p, 60, 512);
        for (i, fields) in [
            [0x61, 256, 0x7da00000, 4, 4],
            [0x61, 260, 0x7db00000, 8, 4],
            [0x61, 264, 0x7ff40000, 2, 2],
        ]
        .into_iter()
        .enumerate()
        {
            for (j, value) in fields.into_iter().enumerate() {
                put(p, 100 + i * 20 + j * 4, value);
            }
        }
        let e = &mut p[160..];
        e[..7].copy_from_slice(b"\x7fELF\x01\x01\x01");
        e[16..20].copy_from_slice(&[2, 0, 94, 0]);
        put(e, 20, 1);
        put(e, 24, 0x7da00000);
        put(e, 28, 52);
        e[40..46].copy_from_slice(&[52, 0, 32, 0, 4, 0]);
        for (i, fields) in [
            [1, 256, 0x7da00000, 0x7da00000, 4, 4, 5, 1],
            [1, 260, 0x7db00000, 0x7db00000, 4, 8, 6, 1],
            [1, 264, 0x7ff40000, 0x7ff40000, 2, 2, 5, 1],
            [1, 266, 0x7ff00000, 0x7ff00000, 0, 8, 6, 1],
        ]
        .into_iter()
        .enumerate()
        {
            for (j, value) in fields.into_iter().enumerate() {
                put(e, 52 + i * 32 + j * 4, value);
            }
        }
        e[256..266].copy_from_slice(&[1, 2, 3, 4, 5, 6, 7, 8, 9, 10]);
        data
    }
    fn check(data: &[u8]) -> Result<Vec<CoreImage>> {
        prepare(data, &parse(data)?)
    }
    #[test]
    fn boot_segments_and_zero_fill_match_independent_fixture() {
        let result = check(&fixture()).unwrap();
        assert_eq!(result.len(), 1);
        let core = &result[0];
        assert_eq!(
            (
                core.core,
                core.entry,
                core.load_segments,
                core.zero_fill_bytes
            ),
            (0, 0x7da00000, 4, 12)
        );
        assert_eq!(&core.regions[0].bytes[..4], &[1, 2, 3, 4]);
        assert_eq!(&core.regions[1].bytes[..8], &[5, 6, 7, 8, 0, 0, 0, 0]);
        assert_eq!(&core.regions[3].bytes[..2], &[9, 10]);
        assert!(core.regions[2].bytes.iter().all(|&byte| byte == 0));
    }
    #[test]
    fn all_boot_container_truncations_fail() {
        let data = fixture();
        for end in 0..data.len() {
            assert!(check(&data[..end]).is_err(), "{end}");
        }
    }
    #[test]
    fn unsupported_elf_header_and_missing_entry_fail() {
        let original = fixture();
        for offset in [4, 5, 6, 16, 18, 20, 24, 40, 42, 44] {
            let mut data = original.clone();
            data[512 + 160 + offset] ^= 0xff;
            assert!(check(&data).is_err(), "{offset}");
        }
    }
    #[test]
    fn invalid_segment_extents_fail() {
        for (offset, value) in [(4, u32::MAX), (16, 5), (20, u32::MAX), (12, 0x7da00004)] {
            let mut data = fixture();
            put(&mut data, 512 + 160 + 52 + offset, value);
            assert!(check(&data).is_err(), "{offset}");
        }
    }
    #[test]
    fn unknown_core_masks_and_metadata_disagreement_fail() {
        for (offset, value) in [
            (100, 0x68),
            (104, 257),
            (108, 0x7da00004),
            (112, 5),
            (116, 3),
            (60, 0),
        ] {
            let mut data = fixture();
            put(&mut data, 512 + offset, value);
            assert!(check(&data).is_err(), "{offset}");
        }
    }
    #[test]
    fn overlapping_loads_and_nonexecutable_entry_fail() {
        let mut data = fixture();
        for offset in [
            512 + 160 + 52 + 32 + 8,
            512 + 160 + 52 + 32 + 12,
            512 + 100 + 20 + 8,
        ] {
            put(&mut data, offset, 0x7da00002);
        }
        assert!(check(&data).is_err());
        data = fixture();
        put(&mut data, 512 + 160 + 52 + 24, 4);
        assert!(check(&data).is_err());
    }
    #[test]
    fn load_outside_known_banks_fails() {
        let mut data = fixture();
        for offset in [
            512 + 160 + 52 + 32 + 8,
            512 + 160 + 52 + 32 + 12,
            512 + 100 + 20 + 8,
        ] {
            put(&mut data, offset, 0x60000000);
        }
        assert!(check(&data).is_err());
    }
    #[test]
    fn duplicate_boot_elf_is_ambiguous() {
        let mut data = fixture();
        let copy = data[672..].to_vec();
        data.extend_from_slice(&copy);
        put(&mut data, 4, 160 + 1024);
        put(&mut data, 512 + 44, 1024);
        put(&mut data, 512 + 60, 1024);
        assert!(check(&data).is_err());
    }
}
