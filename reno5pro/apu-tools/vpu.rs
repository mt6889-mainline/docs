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
    pub local_image: Vec<u8>,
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

struct LocalSegment {
    address: u32,
    memory: u32,
    data: Vec<u8>,
}

fn local_bundle(segments: &[LocalSegment]) -> Result<Vec<u8>> {
    if segments.is_empty() || segments.len() > 64 {
        return Err("invalid VPU local-memory segment count".into());
    }
    let mut ranges = Vec::new();
    for segment in segments {
        let end = segment
            .address
            .checked_add(segment.memory)
            .ok_or("VPU local address overflow")?;
        if !((segment.address >= 0x7ff00000 && end <= 0x7ff40000)
            || (segment.address >= 0x7ff40000 && end <= 0x7ff70000))
            || ranges
                .iter()
                .any(|&(start, stop)| segment.address < stop && start < end)
        {
            return Err("VPU local-memory extent is outside a bank or overlapping".into());
        }
        ranges.push((segment.address, end));
    }
    let header = 4 + segments.len() * 12;
    let bytes = segments.iter().try_fold(header, |total, segment| {
        if segment.memory == 0
            || (!segment.data.is_empty() && segment.data.len() != segment.memory as usize)
        {
            return Err("invalid VPU local-memory extent");
        }
        total
            .checked_add(segment.data.len())
            .ok_or("VPU local-memory total overflow")
    })?;
    let padded = bytes
        .checked_add(4095)
        .ok_or("VPU local-memory padding overflow")?
        & !4095;
    if padded > 0x71000 {
        return Err("VPU local-memory bundle exceeds the bank limit".into());
    }
    let mut image = vec![0; padded];
    image[..4].copy_from_slice(&(segments.len() as u32).to_le_bytes());
    let mut offset = header;
    for (index, segment) in segments.iter().enumerate() {
        let source = if segment.data.is_empty() {
            u32::MAX
        } else {
            offset as u32
        };
        for (word, value) in [source, segment.address, segment.memory]
            .into_iter()
            .enumerate()
        {
            let start = 4 + index * 12 + word * 4;
            image[start..start + 4].copy_from_slice(&value.to_le_bytes());
        }
        image[offset..offset + segment.data.len()].copy_from_slice(&segment.data);
        offset += segment.data.len();
    }
    Ok(image)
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
        local_image: Vec::new(),
    };
    let mut initialized = Vec::new();
    let mut local_segments = Vec::new();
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
        if matches!(destination.name, "dmem" | "imem") {
            if file != 0 {
                local_segments.push(LocalSegment {
                    address,
                    memory: file,
                    data: elf[offset..offset + file as usize].to_vec(),
                });
            }
            if memory > file {
                local_segments.push(LocalSegment {
                    address: address + file,
                    memory: memory - file,
                    data: Vec::new(),
                });
            }
        }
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
    // The boot mailbox receiver copies source offsets literally. ELF startup
    // clears BSS before ready, so replay only initialized local segments here.
    // Zero-fill records belong to the separate preloaded-algorithm format.
    local_segments.retain(|segment| !segment.data.is_empty());
    result.local_image = local_bundle(&local_segments)?;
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

// An internal, digest-checked diagnostic image. Never distribute proprietary bytes.
pub(super) fn boot_test_image(data: &[u8], parsed: &Image) -> Result<Vec<u8>> {
    if parsed.name != "cam_vpu1" {
        return Err("VPU boot export requires the cam_vpu1 partition".into());
    }
    let core = prepare(data, parsed)?
        .into_iter()
        .find(|core| core.core == 0)
        .ok_or("partition has no VPU0 boot image")?;
    if core.local_image.len() != 4096 {
        return Err("VPU0 local image exceeds the fixed diagnostic layout".into());
    }
    let mut image = Vec::with_capacity(0x401000);
    for (name, address, length) in [
        ("reset", 0x7da00000, 0x100000),
        ("main", 0x7db00000, 0x300000),
    ] {
        let region = core
            .regions
            .iter()
            .find(|region| region.name == name)
            .ok_or("missing VPU0 program bank")?;
        if region.address != address || region.bytes.len() != length {
            return Err("unexpected VPU0 bank layout".into());
        }
        image.extend_from_slice(&region.bytes);
    }
    image.extend_from_slice(&core.local_image);
    Ok(image)
}

// Extract one fixed algorithm for the bounded firmware-loader diagnostic.
pub(super) fn loader_test_image(data: &[u8], parsed: &Image) -> Result<Vec<u8>> {
    if parsed.name != "cam_vpu2" {
        return Err("VPU loader export requires the cam_vpu2 partition".into());
    }
    let payload = &data[MTK_HEADER_SIZE..];
    let table = word(payload, 80)? as usize;
    let mut selected = None;
    for index in 0..parsed.algorithm_names.len() {
        let entry = table + index * 44;
        if word(payload, entry)? & 0xf != 1
            || parsed.algorithm_names[index] != "vpu_flo_d2d_kupckuv"
        {
            continue;
        }
        if selected.is_some() {
            return Err("ambiguous VPU0 unpack algorithm".into());
        }
        let offset = word(payload, entry + 4)? as usize;
        let bytes = word(payload, entry + 8)? as usize;
        if bytes == 0 || bytes > 0x40000 {
            return Err("VPU loader image exceeds the diagnostic limit".into());
        }
        let range = bounded_range(offset, bytes, parsed.image_size)?;
        selected = Some(&payload[parsed.header_size + range.start..parsed.header_size + range.end]);
    }
    let elf = selected.ok_or("missing VPU0 unpack algorithm")?;
    if elf.get(..7) != Some(b"\x7fELF\x01\x01\x01".as_slice())
        || half(elf, 16)? != 2
        || half(elf, 18)? != 94
        || word(elf, 20)? != 1
        || half(elf, 40)? != 52
        || half(elf, 42)? != 32
    {
        return Err("unsupported VPU loader ELF header".into());
    }
    let entry = word(elf, 24)?;
    let count = half(elf, 44)? as usize;
    let table = word(elf, 28)? as usize;
    if count == 0 || count > 64 || table < 52 {
        return Err("invalid VPU loader program table".into());
    }
    bounded_range(table, count * 32, elf.len())?;
    let mut ranges = Vec::new();
    let mut entry_found = false;
    for index in 0..count {
        let header = table + index * 32;
        if word(elf, header)? != 1 {
            continue;
        }
        let source = word(elf, header + 4)? as usize;
        let address = word(elf, header + 8)?;
        let physical = word(elf, header + 12)?;
        let file = word(elf, header + 16)?;
        let memory = word(elf, header + 20)?;
        if file > memory || address != physical {
            return Err("invalid VPU loader segment extent".into());
        }
        bounded_range(source, file as usize, elf.len())?;
        if memory == 0 {
            continue;
        }
        let end = address
            .checked_add(memory)
            .ok_or("VPU loader address overflow")?;
        if !((address >= 0x7de00000 && end <= 0x7de10000)
            || (address >= 0x7ff00000 && end <= 0x7ff40000)
            || (address >= 0x7ff40000 && end <= 0x7ff70000))
            || ranges
                .iter()
                .any(|&(start, stop)| address < stop && start < end)
        {
            return Err("VPU loader segment is outside its banks or overlapping".into());
        }
        ranges.push((address, end));
        entry_found |= entry >= 0x7de00000
            && entry >= address
            && entry < address + file
            && word(elf, header + 24)? & 1 != 0;
    }
    if !entry_found {
        return Err("VPU loader entry has no executable file bytes".into());
    }
    Ok(elf.to_vec())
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
    fn boot_test_export_preserves_program_banks_and_local_bundle() {
        let data = fixture();
        let parsed = parse(&data).unwrap();
        let image = boot_test_image(&data, &parsed).unwrap();
        let core = check(&data).unwrap().remove(0);
        assert_eq!(image.len(), 0x401000);
        assert_eq!(&image[..0x100000], &core.regions[0].bytes);
        assert_eq!(&image[0x100000..0x400000], &core.regions[1].bytes);
        assert_eq!(&image[0x400000..], &core.local_image);
        assert_eq!(&image[..4], &[1, 2, 3, 4]);
        assert_eq!(&image[0x100000..0x100008], &[5, 6, 7, 8, 0, 0, 0, 0]);
    }

    #[test]
    fn boot_test_export_rejects_other_partitions_and_invalid_elf() {
        let mut data = fixture();
        data[15] = b'2';
        assert!(boot_test_image(&data, &parse(&data).unwrap()).is_err());
        data = fixture();
        data[672 + 18] = 0;
        assert!(boot_test_image(&data, &parse(&data).unwrap()).is_err());
        data = fixture();
        put(&mut data, 512 + 52, 0);
        assert!(boot_test_image(&data, &parse(&data).unwrap()).is_err());
    }

    fn loader_fixture() -> Vec<u8> {
        let original = fixture();
        let mut data = vec![0; 512 + 144 + 512];
        data[..512].copy_from_slice(&original[..512]);
        data[15] = b'2';
        put(&mut data, 4, 144 + 512);
        let payload = &mut data[512..];
        put(payload, 0, 0x21005000);
        put(payload, 40, 144);
        put(payload, 44, 512);
        put(payload, 76, 1);
        put(payload, 80, 100);
        put(payload, 100, 0x61);
        put(payload, 104, 0);
        put(payload, 108, 512);
        payload[112..131].copy_from_slice(b"vpu_flo_d2d_kupckuv");
        payload[144..].copy_from_slice(&original[672..]);
        let elf = &mut payload[144..];
        put(elf, 24, 0x7de00000);
        for offset in [52 + 8, 52 + 12] {
            put(elf, offset, 0x7de00000);
        }
        for offset in [52 + 32 + 8, 52 + 32 + 12] {
            put(elf, offset, 0x7de038b8);
        }
        data
    }

    #[test]
    fn loader_export_preserves_the_complete_bounded_elf() {
        let data = loader_fixture();
        let elf = loader_test_image(&data, &parse(&data).unwrap()).unwrap();
        assert_eq!(&elf, &data[512 + 144..]);
        assert_eq!(word(&elf, 24).unwrap(), 0x7de00000);
    }

    #[test]
    fn loader_export_rejects_wrong_name_core_and_escaped_source() {
        for (offset, value) in [
            (512 + 100, 0x62),
            (512 + 104, 1),
            (512 + 108, 0x40001),
            (512 + 108, 0),
        ] {
            let mut data = loader_fixture();
            put(&mut data, offset, value);
            assert!(loader_test_image(&data, &parse(&data).unwrap()).is_err());
        }
        let mut data = loader_fixture();
        data[15] = b'1';
        assert!(loader_test_image(&data, &parse(&data).unwrap()).is_err());
        data = loader_fixture();
        data[512 + 112] = b'x';
        assert!(loader_test_image(&data, &parse(&data).unwrap()).is_err());
    }

    #[test]
    fn loader_export_rejects_invalid_machine_entry_and_memory() {
        for (offset, value) in [
            (18, 0),
            (24, 0x7da00000),
            (52 + 8, 0x7da00000),
            (52 + 20, 0x20000),
            (52 + 24, 4),
        ] {
            let mut data = loader_fixture();
            put(&mut data, 512 + 144 + offset, value);
            assert!(loader_test_image(&data, &parse(&data).unwrap()).is_err());
        }
    }

    #[test]
    fn boot_transfer_omits_bss_and_never_emits_zero_fill_sentinels() {
        let core = check(&fixture()).unwrap().remove(0);
        assert_eq!(word(&core.local_image, 0).unwrap(), 1);
        assert_eq!(word(&core.local_image, 4).unwrap(), 16);
        assert_eq!(word(&core.local_image, 8).unwrap(), 0x7ff40000);
        assert_eq!(word(&core.local_image, 12).unwrap(), 2);
        assert_eq!(&core.local_image[16..18], &[9, 10]);
        assert!(core.regions[2].bytes.iter().all(|&byte| byte == 0));
    }

    #[test]
    fn local_memory_header_payload_and_zero_fill_marker() {
        let segments = [
            LocalSegment {
                address: 0x7ff04000,
                memory: 4,
                data: vec![1, 2, 3, 4],
            },
            LocalSegment {
                address: 0x7ff05000,
                memory: 16,
                data: vec![],
            },
            LocalSegment {
                address: 0x7ff40000,
                memory: 2,
                data: vec![5, 6],
            },
        ];
        let image = local_bundle(&segments).unwrap();
        let words: Vec<_> = image[..40]
            .chunks_exact(4)
            .map(|b| u32::from_le_bytes(b.try_into().unwrap()))
            .collect();
        assert_eq!(
            words,
            [
                3,
                40,
                0x7ff04000,
                4,
                u32::MAX,
                0x7ff05000,
                16,
                44,
                0x7ff40000,
                2
            ]
        );
        assert_eq!(&image[40..46], &[1, 2, 3, 4, 5, 6]);
        assert_eq!(image.len(), 4096);
        assert!(image[46..].iter().all(|&byte| byte == 0));
    }
    #[test]
    fn local_memory_extents_are_checked() {
        assert!(local_bundle(&[]).is_err());
        for segment in [
            LocalSegment {
                address: 0x7ff04000,
                memory: 3,
                data: vec![1, 2],
            },
            LocalSegment {
                address: 0x7ff04000,
                memory: 0,
                data: vec![],
            },
            LocalSegment {
                address: 0x7ff04000,
                memory: 0x71000,
                data: vec![1; 0x71000],
            },
        ] {
            assert!(local_bundle(&[segment]).is_err());
        }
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
