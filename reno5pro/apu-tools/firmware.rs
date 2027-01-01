// SPDX-License-Identifier: GPL-2.0-only
// Inspect the device-owned MT6885 VPU partition headers without loading code.

use std::{
    env,
    fs::File,
    io::{Read, Write},
    ops::Range,
    path::Path,
    process::ExitCode,
};

mod vpu;

const MTK_HEADER_SIZE: usize = 512;
const VPU_HEADER_SIZE: usize = 100;
const MAX_IMAGE_SIZE: u64 = 32 * 1024 * 1024;

#[derive(Debug, PartialEq)]
struct Image {
    name: String,
    version: u32,
    build: u32,
    header_size: usize,
    image_size: usize,
    memory_size: u32,
    code_count: usize,
    preload_names: Vec<String>,
    algorithm_names: Vec<String>,
}

fn word(data: &[u8], offset: usize) -> Result<u32, String> {
    let bytes = data.get(offset..offset + 4).ok_or("truncated word")?;
    Ok(u32::from_le_bytes(bytes.try_into().unwrap()))
}

fn bounded_range(start: usize, length: usize, limit: usize) -> Result<Range<usize>, String> {
    let end = start.checked_add(length).ok_or("range overflow")?;
    if end > limit {
        return Err("range exceeds the image".into());
    }
    Ok(start..end)
}

fn table(
    data: &[u8],
    count_offset: usize,
    pointer_offset: usize,
    stride: usize,
    header_size: usize,
) -> Result<Range<usize>, String> {
    let count = word(data, count_offset)? as usize;
    let start = word(data, pointer_offset)? as usize;
    if count > 50 {
        return Err("table exceeds the MT6885 entry limit".into());
    }
    if count == 0 {
        return Ok(0..0);
    }
    if start < VPU_HEADER_SIZE {
        return Err("table overlaps the fixed header".into());
    }
    let length = count.checked_mul(stride).ok_or("table overflow")?;
    bounded_range(start, length, header_size)
}

fn name(data: &[u8]) -> Result<String, String> {
    let end = data
        .iter()
        .position(|&value| value == 0)
        .unwrap_or(data.len());
    let value = &data[..end];
    if value.is_empty() || !value.iter().all(|byte| byte.is_ascii_graphic()) {
        return Err("invalid image or algorithm name".into());
    }
    Ok(String::from_utf8(value.to_vec()).unwrap())
}

fn parse(data: &[u8]) -> Result<Image, String> {
    if data.len() < MTK_HEADER_SIZE + VPU_HEADER_SIZE {
        return Err("truncated partition header".into());
    }
    if word(data, 0)? != 0x5888_1688 || word(data, 0x30)? != 0x5889_1689 {
        return Err("unexpected MediaTek partition magic".into());
    }
    if word(data, 0x34)? as usize != MTK_HEADER_SIZE || word(data, 0x38)? != 1 {
        return Err("unsupported MediaTek partition header".into());
    }
    if word(data, 0x48)? != 0 {
        return Err("64-bit partition payload sizes are unsupported".into());
    }
    let partition_name = name(&data[8..40])?;
    if !matches!(
        partition_name.as_str(),
        "cam_vpu1" | "cam_vpu2" | "cam_vpu3"
    ) {
        return Err("expected an MT6885 cam_vpu partition".into());
    }
    let payload = bounded_range(MTK_HEADER_SIZE, word(data, 4)? as usize, data.len())?;
    let payload = &data[payload];
    if word(payload, 0)? != 0x2100_5000 {
        return Err("unsupported VPU firmware metadata version".into());
    }
    let header_size = word(payload, 40)? as usize;
    let image_size = word(payload, 44)? as usize;
    if header_size < VPU_HEADER_SIZE || image_size == 0 {
        return Err("invalid VPU header or image size".into());
    }
    bounded_range(header_size, image_size, payload.len())?;
    let code = table(payload, 52, 56, 20, header_size)?;
    let preload = table(payload, 64, 68, 64, header_size)?;
    let algorithms = table(payload, 76, 80, 44, header_size)?;
    let ranges = [&code, &preload, &algorithms];
    for (index, left) in ranges.iter().enumerate() {
        for right in &ranges[index + 1..] {
            if !left.is_empty()
                && !right.is_empty()
                && left.start < right.end
                && right.start < left.end
            {
                return Err("overlapping metadata tables".into());
            }
        }
    }
    let mut preload_names = Vec::new();
    for entry in payload[preload].chunks_exact(64) {
        preload_names.push(name(&entry[32..64])?);
    }
    let mut algorithm_names = Vec::new();
    for entry in payload[algorithms].chunks_exact(44) {
        algorithm_names.push(name(&entry[12..44])?);
    }
    Ok(Image {
        name: partition_name,
        version: word(payload, 0)?,
        build: word(payload, 4)?,
        header_size,
        image_size,
        memory_size: word(payload, 48)?,
        code_count: code.len() / 20,
        preload_names,
        algorithm_names,
    })
}

fn read_image(path: &Path) -> Result<Vec<u8>, String> {
    let mut data = Vec::new();
    File::open(path)
        .map_err(|error| error.to_string())?
        .take(MAX_IMAGE_SIZE + 1)
        .read_to_end(&mut data)
        .map_err(|error| error.to_string())?;
    if data.len() as u64 > MAX_IMAGE_SIZE {
        return Err("input exceeds the 32 MiB inspection limit".into());
    }
    Ok(data)
}

fn inspect(path: &Path, check_load: bool) -> Result<(), String> {
    let data = read_image(path)?;
    let image = parse(&data)?;
    println!(
        "{} version {:#010x}, build {:#010x}",
        image.name, image.version, image.build
    );
    println!(
        "  metadata {} bytes, code/data {} bytes, memory {} bytes",
        image.header_size, image.image_size, image.memory_size
    );
    println!(
        "  {} code segments, {} preload entries, {} algorithms",
        image.code_count,
        image.preload_names.len(),
        image.algorithm_names.len()
    );
    if check_load {
        for core in vpu::prepare(&data, &image)? {
            println!(
                "  Offline VPU{} boot entry {:#010x}, {} load segments, {} ELF zero-fill bytes",
                core.core, core.entry, core.load_segments, core.zero_fill_bytes
            );
            println!(
                "    Local-memory transfer bundle {} bytes",
                core.local_image.len()
            );
            for region in &core.regions {
                println!(
                    "    {} {:#010x}, {} staged bytes",
                    region.name,
                    region.address,
                    region.bytes.len()
                );
            }
        }
        println!("Offline staging only. No IOMMU mapping or firmware execution.");
    }
    for algorithm in &image.preload_names {
        println!("  preload {algorithm}");
    }
    for algorithm in &image.algorithm_names {
        println!("  algorithm {algorithm}");
    }
    Ok(())
}

fn export_test(source: &Path, destination: &Path, loader: bool) -> Result<(), String> {
    use std::os::unix::fs::OpenOptionsExt;

    let data = read_image(source)?;
    let parsed = parse(&data)?;
    let image = if loader {
        vpu::loader_test_image(&data, &parsed)?
    } else {
        vpu::boot_test_image(&data, &parsed)?
    };
    let mut output = std::fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(destination)
        .map_err(|error| error.to_string())?;
    if let Err(error) = output.write_all(&image).and_then(|()| output.sync_all()) {
        drop(output);
        let _ = std::fs::remove_file(destination);
        return Err(error.to_string());
    }
    println!(
        "Exported {} private VPU0 diagnostic bytes. No hardware access.",
        image.len()
    );
    Ok(())
}

fn main() -> ExitCode {
    let mut paths = env::args_os().skip(1).collect::<Vec<_>>();
    if paths
        .first()
        .is_some_and(|arg| arg == "--prepare-boot-test" || arg == "--prepare-loader-test")
    {
        let loader = paths[0] == "--prepare-loader-test";
        if paths.len() != 3 {
            eprintln!(
                "usage mt6885-apu-firmware --prepare-boot-test|--prepare-loader-test PRIVATE_PARTITION.img NEW_PRIVATE_FILE"
            );
            return ExitCode::FAILURE;
        }
        return match export_test(Path::new(&paths[1]), Path::new(&paths[2]), loader) {
            Ok(()) => ExitCode::SUCCESS,
            Err(error) => {
                eprintln!("VPU diagnostic export failed — {error}");
                ExitCode::FAILURE
            }
        };
    }
    let check_load = paths.first().is_some_and(|arg| arg == "--check-load");
    if check_load {
        paths.remove(0);
    }
    if paths.is_empty() {
        eprintln!("usage mt6885-apu-firmware [--check-load] FILE.img ...");
        return ExitCode::FAILURE;
    }
    for path in paths {
        if let Err(error) = inspect(Path::new(&path), check_load) {
            eprintln!("{} — {error}", Path::new(&path).display());
            return ExitCode::FAILURE;
        }
    }
    ExitCode::SUCCESS
}

#[cfg(test)]
mod tests {
    use super::*;

    pub(super) fn put(data: &mut [u8], offset: usize, value: u32) {
        data[offset..offset + 4].copy_from_slice(&value.to_le_bytes());
    }

    fn fixture() -> Vec<u8> {
        let mut data = vec![0; 512 + 144 + 32];
        put(&mut data, 0, 0x5888_1688);
        put(&mut data, 4, 144 + 32);
        data[8..16].copy_from_slice(b"cam_vpu3");
        put(&mut data, 0x30, 0x5889_1689);
        put(&mut data, 0x34, 512);
        put(&mut data, 0x38, 1);
        put(&mut data, 512, 0x2100_5000);
        put(&mut data, 512 + 40, 144);
        put(&mut data, 512 + 44, 32);
        put(&mut data, 512 + 76, 1);
        put(&mut data, 512 + 80, 100);
        data[512 + 112..512 + 116].copy_from_slice(b"test");
        data
    }

    #[test]
    fn valid_metadata() {
        let image = parse(&fixture()).unwrap();
        assert_eq!(image.name, "cam_vpu3");
        assert_eq!(image.algorithm_names, ["test"]);
        assert_eq!(image.code_count, 0);
    }

    #[test]
    fn all_truncations_fail() {
        let data = fixture();
        for length in 0..data.len() {
            assert!(parse(&data[..length]).is_err(), "length {length}");
        }
    }

    #[test]
    fn bad_magic_and_unknown_versions_fail() {
        for offset in [0, 0x30, 0x34, 0x38, 512] {
            let mut data = fixture();
            put(&mut data, offset, 0);
            assert!(parse(&data).is_err(), "offset {offset}");
        }
    }

    #[test]
    fn excessive_count_fails() {
        let mut data = fixture();
        put(&mut data, 512 + 76, 51);
        assert!(parse(&data).is_err());
    }

    #[test]
    fn escaped_table_fails() {
        for value in [0, 99, 101, u32::MAX] {
            let mut data = fixture();
            put(&mut data, 512 + 80, value);
            assert!(parse(&data).is_err(), "offset {value}");
        }
    }

    #[test]
    fn overlapping_tables_fail() {
        let mut data = fixture();
        put(&mut data, 512 + 52, 1);
        put(&mut data, 512 + 56, 100);
        assert!(parse(&data).is_err());
    }

    #[test]
    fn oversized_body_fails() {
        let mut data = fixture();
        put(&mut data, 512 + 44, u32::MAX);
        assert!(parse(&data).is_err());
        assert!(bounded_range(usize::MAX, 1, usize::MAX).is_err());
    }

    #[test]
    fn extended_payload_fails() {
        let mut data = fixture();
        put(&mut data, 0x48, 1);
        assert!(parse(&data).is_err());
    }

    #[test]
    fn invalid_names_fail() {
        for offset in [8, 512 + 112] {
            let mut data = fixture();
            data[offset] = 0xff;
            assert!(parse(&data).is_err());
        }
    }
}
