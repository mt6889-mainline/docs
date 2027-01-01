// SPDX-License-Identifier: GPL-2.0-only
// Native synchronous I/O for two validated MT6885 model command streams.

use std::{
    env,
    ffi::{OsString, c_int, c_ulong},
    fs::{File, OpenOptions},
    io::{Read, Write},
    mem::size_of,
    os::{fd::AsRawFd, unix::fs::OpenOptionsExt},
    path::Path,
    process::ExitCode,
};

const INPUT_BYTES: usize = 256 * 256 * 4;
const RGB_BYTES: usize = 256 * 256 * 3;
const OUTPUT_BYTES: usize = 90 * 120 * 22;
const GET_INFO: c_ulong = 0x8040_b700;
const RUN_FIXED_MODEL: c_ulong = 0xc040_b705;
const CAP_FIXED_MODEL: u32 = 1 << 6;

#[repr(C)]
#[derive(Default, Debug)]
struct ModelRun {
    model_id: u32,
    flags: u32,
    input: u64,
    output: u64,
    input_bytes: u32,
    output_bytes: u32,
    elapsed_ns: u64,
    completed_id: u32,
    interrupts: u32,
    reserved: [u32; 4],
}

unsafe extern "C" {
    fn ioctl(fd: c_int, request: c_ulong, ...) -> c_int;
}

type Result<T> = std::result::Result<T, String>;

fn model_id(name: &str) -> Result<u32> {
    match name {
        "portrait" => Ok(1),
        "landscape" => Ok(2),
        _ => Err("model must be portrait or landscape".into()),
    }
}

fn pack_input(data: &[u8], packed: bool) -> Result<Vec<u8>> {
    if packed {
        if data.len() != INPUT_BYTES {
            return Err(format!(
                "packed input must have exactly {INPUT_BYTES} bytes"
            ));
        }
        return Ok(data.to_vec());
    }
    if data.len() != RGB_BYTES {
        return Err(format!(
            "three-channel input must have exactly {RGB_BYTES} bytes"
        ));
    }
    let mut result = vec![0; INPUT_BYTES];
    for (source, destination) in data.chunks_exact(3).zip(result.chunks_exact_mut(4)) {
        destination[..3].copy_from_slice(source);
    }
    Ok(result)
}

fn verify_response(request: &ModelRun, id: u32, input: u64, output: u64) -> Result<()> {
    if request.model_id != id
        || request.flags != 0
        || request.input != input
        || request.output != output
        || request.input_bytes != INPUT_BYTES as u32
        || request.output_bytes != OUTPUT_BYTES as u32
        || request.elapsed_ns == 0
        || request.completed_id != 73
        || request.interrupts != 1
        || request.reserved.iter().any(|&word| word != 0)
    {
        return Err("invalid fixed-model completion response".into());
    }
    Ok(())
}

fn execute(id: u32, input_path: &Path, output_path: &Path, packed: bool) -> Result<()> {
    let mut data = Vec::new();
    File::open(input_path)
        .map_err(|error| error.to_string())?
        .take(INPUT_BYTES as u64 + 1)
        .read_to_end(&mut data)
        .map_err(|error| error.to_string())?;
    let input = pack_input(&data, packed)?;
    let mut output = vec![0; OUTPUT_BYTES];
    let device = File::open("/dev/apusys").map_err(|error| error.to_string())?;
    let mut info = [0u32; 16];
    // SAFETY: GET_INFO writes one initialized 64-byte array with the native ABI layout.
    if unsafe { ioctl(device.as_raw_fd(), GET_INFO, info.as_mut_ptr()) } < 0 {
        return Err(std::io::Error::last_os_error().to_string());
    }
    if info[0] != 1
        || info[1] != 6885
        || info[2] != 0x0105
        || info[5] != 448
        || info[7] & CAP_FIXED_MODEL == 0
        || info[9..].iter().any(|&value| value != 0)
    {
        return Err("kernel does not advertise the native fixed-model interface".into());
    }
    let input_pointer = input.as_ptr() as u64;
    let output_pointer = output.as_mut_ptr() as u64;
    let mut request = ModelRun {
        model_id: id,
        input: input_pointer,
        output: output_pointer,
        input_bytes: INPUT_BYTES as u32,
        output_bytes: OUTPUT_BYTES as u32,
        ..ModelRun::default()
    };
    // SAFETY: request is a 64-byte repr(C) structure. Its two buffers have the
    // declared extents and stay allocated for this synchronous ioctl.
    if unsafe {
        ioctl(
            device.as_raw_fd(),
            RUN_FIXED_MODEL,
            &mut request as *mut ModelRun,
        )
    } < 0
    {
        return Err(std::io::Error::last_os_error().to_string());
    }
    verify_response(&request, id, input_pointer, output_pointer)?;
    let mut file = OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(output_path)
        .map_err(|error| error.to_string())?;
    file.write_all(&output)
        .and_then(|()| file.sync_all())
        .map_err(|error| error.to_string())?;
    println!(
        "MDLA completed {} commands in {:.3} ms, {} output bytes",
        request.completed_id,
        request.elapsed_ns as f64 / 1_000_000.0,
        output.len()
    );
    println!("Output is a raw byte tensor. Model numerical accuracy remains unverified.");
    Ok(())
}

fn run(arguments: &[OsString]) -> Result<()> {
    let (packed, args) = if arguments.first().is_some_and(|arg| arg == "--packed") {
        (true, &arguments[1..])
    } else {
        (false, arguments)
    };
    if args.len() != 3 {
        return Err(
            "usage mt6885-apu-run [--packed] portrait|landscape INPUT.raw NEW_OUTPUT.raw".into(),
        );
    }
    let id = model_id(args[0].to_str().ok_or("invalid model name")?)?;
    execute(id, Path::new(&args[1]), Path::new(&args[2]), packed)
}

fn main() -> ExitCode {
    if size_of::<ModelRun>() != 64 {
        eprintln!("unsupported native ABI structure layout");
        return ExitCode::FAILURE;
    }
    match run(&env::args_os().skip(1).collect::<Vec<_>>()) {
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
    use std::mem::offset_of;

    #[test]
    fn abi_layout_matches_native_header() {
        assert_eq!(size_of::<ModelRun>(), 64);
        assert_eq!(offset_of!(ModelRun, input), 8);
        assert_eq!(offset_of!(ModelRun, output), 16);
        assert_eq!(offset_of!(ModelRun, elapsed_ns), 32);
        assert_eq!(offset_of!(ModelRun, reserved), 48);
        assert_eq!(RUN_FIXED_MODEL, 0xc000_0000 | 64 << 16 | 0xb7 << 8 | 5);
    }
    #[test]
    fn three_channels_pack_with_zero_padding() {
        let data: Vec<_> = (0..RGB_BYTES).map(|i| i as u8).collect();
        let packed = pack_input(&data, false).unwrap();
        assert_eq!(packed.len(), INPUT_BYTES);
        for (pixel, input) in packed.chunks_exact(4).zip(data.chunks_exact(3)) {
            assert_eq!(&pixel[..3], input);
            assert_eq!(pixel[3], 0);
        }
    }
    #[test]
    fn prepacked_input_is_unchanged() {
        let input = vec![0xa7; INPUT_BYTES];
        assert_eq!(pack_input(&input, true).unwrap(), input);
    }
    #[test]
    fn input_sizes_are_exact() {
        for packed in [false, true] {
            let length = if packed { INPUT_BYTES } else { RGB_BYTES };
            for bytes in [0, length - 1, length + 1] {
                assert!(pack_input(&vec![0; bytes], packed).is_err());
            }
        }
    }
    #[test]
    fn known_model_names_only() {
        assert_eq!(model_id("portrait").unwrap(), 1);
        assert_eq!(model_id("landscape").unwrap(), 2);
        assert!(model_id("arbitrary").is_err());
    }
    #[test]
    fn response_requires_all_commands_and_intact_fields() {
        let mut value = ModelRun {
            model_id: 1,
            input: 0x1234,
            output: 0x5678,
            input_bytes: INPUT_BYTES as u32,
            output_bytes: OUTPUT_BYTES as u32,
            elapsed_ns: 123,
            completed_id: 73,
            interrupts: 1,
            ..ModelRun::default()
        };
        assert!(verify_response(&value, 1, 0x1234, 0x5678).is_ok());
        value.completed_id = 72;
        assert!(verify_response(&value, 1, 0x1234, 0x5678).is_err());
        value.completed_id = 73;
        value.reserved[3] = 1;
        assert!(verify_response(&value, 1, 0x1234, 0x5678).is_err());
        value.reserved[3] = 0;
        value.output += 1;
        assert!(verify_response(&value, 1, 0x1234, 0x5678).is_err());
    }
}
