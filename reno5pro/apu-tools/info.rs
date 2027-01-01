// SPDX-License-Identifier: GPL-2.0-only
// Native Linux interface for the MT6885 APU bring-up driver.

use std::{
    env,
    ffi::{c_int, c_ulong},
    fs::{self, File},
    io::{self, Read},
    mem::size_of,
    os::fd::AsRawFd,
    path::Path,
    process::ExitCode,
};

const ABI_VERSION: u32 = 1;
const CAP_INFO: u32 = 1 << 0;
const CAP_POWER_TEST: u32 = 1 << 1;
const CAP_INFERENCE: u32 = 1 << 2;
const CAP_HW_REVISION: u32 = 1 << 3;
const CAP_DMA_TEST: u32 = 1 << 4;
const CAP_SELFTEST: u32 = 1 << 5;
const CAP_FIXED_MODEL: u32 = 1 << 6;

#[repr(C)]
#[derive(Default, Debug, Clone, Copy)]
struct Info {
    abi_version: u32,
    soc_id: u32,
    mdla_version: u32,
    mdla_cores: u32,
    vpu_cores: u32,
    command_bytes: u32,
    mdla_mask: u32,
    capabilities: u32,
    hw_revision: u32,
    reserved: [u32; 7],
}

#[repr(C)]
#[derive(Default)]
struct PowerTest {
    hw_revision: u32,
    reserved: [u32; 3],
}

#[repr(C)]
#[derive(Default)]
struct DmaTest {
    iova: u64,
    bytes: u32,
    pages: u32,
}
#[repr(C)]
#[derive(Default)]
struct SelfTest {
    elapsed_ns: u64,
    completed_id: u32,
    interrupts: u32,
    compared_bytes: u32,
    mismatched_bytes: u32,
    reserved: [u32; 2],
}

const fn read_ioctl(bytes: usize, number: u8) -> c_ulong {
    (0x8000_0000 | (bytes as u32) << 16 | 0xb7 << 8 | number as u32) as c_ulong
}
const GET_INFO: c_ulong = read_ioctl(size_of::<Info>(), 0);
const POWER_TEST: c_ulong = read_ioctl(size_of::<PowerTest>(), 1);
const DMA_TEST: c_ulong = read_ioctl(size_of::<DmaTest>(), 2);
const SELFTEST: c_ulong = read_ioctl(size_of::<SelfTest>(), 3);
const SELFTEST_MAXPOWER: c_ulong = read_ioctl(size_of::<SelfTest>(), 4);

unsafe extern "C" {
    fn ioctl(fd: c_int, request: c_ulong, ...) -> c_int;
}

fn query<T: Default>(file: &File, request: c_ulong) -> io::Result<T> {
    let mut value = T::default();
    // SAFETY: callers pair each read-only ioctl with its fixed repr(C) type.
    // The allocation is initialized and remains alive for the synchronous call.
    let result = unsafe { ioctl(file.as_raw_fd(), request, &mut value as *mut T) };
    if result < 0 {
        return Err(io::Error::last_os_error());
    }
    Ok(value)
}

fn validate(info: &Info) -> Result<(), String> {
    if info.abi_version != ABI_VERSION {
        return Err(format!("unsupported APU ABI {}", info.abi_version));
    }
    if info.soc_id != 6885 || info.mdla_version != 0x0105 || info.command_bytes != 448 {
        return Err("unexpected APU hardware description".into());
    }
    if !(1..=32).contains(&info.mdla_cores) || info.vpu_cores > 32 {
        return Err("invalid engine counts".into());
    }
    let mask = u32::MAX >> (32 - info.mdla_cores);
    if info.mdla_mask == 0 || info.mdla_mask & !mask != 0 {
        return Err("invalid exposed MDLA mask".into());
    }
    if info.reserved.iter().any(|&word| word != 0) {
        return Err("nonzero reserved APU ABI fields".into());
    }
    if info.capabilities & CAP_INFO == 0 {
        return Err("driver does not advertise specification queries".into());
    }
    Ok(())
}

fn report(info: &Info) -> Result<String, String> {
    validate(info)?;
    let revision = if info.capabilities & CAP_HW_REVISION != 0 {
        format!("{:#010x} (hardware read)", info.hw_revision)
    } else {
        "unverified, no successful power test cached".into()
    };
    Ok(format!(
        "Device /dev/apusys\n\
         Native Linux ABI {}\n\
         Platform MT6885 / MT6889\n\
         Architecture MediaTek APU 3.0 (vendor source)\n\
         MDLA command format {}.{} (device runtime)\n\
         Physical layout {} MDLA engines, {} VPU cores (vendor source, fuse availability unverified)\n\
         MDLA command size {} bytes (vendor source)\n\
         Driver-exposed MDLA mask {:#x}\n\
         MDLA revision {}\n\
         Power test {}\n\
         Fixed model I/O {}\n\
         General model execution {}\n",
        info.abi_version,
        info.mdla_version >> 8,
        info.mdla_version & 0xff,
        info.mdla_cores,
        info.vpu_cores,
        info.command_bytes,
        info.mdla_mask,
        revision,
        if info.capabilities & CAP_POWER_TEST != 0 {
            "available on explicit request"
        } else {
            "unavailable"
        },
        if info.capabilities & CAP_FIXED_MODEL != 0 {
            "two device-owned models, root-only"
        } else {
            "unavailable"
        },
        if info.capabilities & CAP_INFERENCE != 0 {
            "driver advertised, workload validation required"
        } else {
            "unavailable"
        },
    ))
}

fn verify_selftest(test: &SelfTest, expected_bytes: u32) -> Result<(), String> {
    if test.completed_id != 1
        || test.interrupts == 0
        || test.elapsed_ns == 0
        || test.compared_bytes != expected_bytes
        || test.mismatched_bytes != 0
        || test.reserved.iter().any(|&value| value != 0)
    {
        return Err("MDLA self-test output verification failed".into());
    }
    Ok(())
}

fn verify_diagnostic_bytes(text: &str, expected: u64) -> Result<(), String> {
    if text.trim() != expected.to_string() {
        return Err("hardware diagnostic byte count does not match".into());
    }
    Ok(())
}

fn verify_model_diagnostic(text: &str) -> Result<(), String> {
    let lines: Vec<_> = text.lines().collect();
    if lines.len() != 4 {
        return Err("incomplete fixed-model diagnostic".into());
    }
    let mut hashes = Vec::new();
    for (pass, line) in lines[..3].iter().enumerate() {
        let words: Vec<_> = line.split_whitespace().collect();
        if words.len() != 5
            || words[0] != format!("pass={pass}")
            || words[1] != "commands=73"
            || words[2] != "interrupts=1"
            || words[3]
                .strip_prefix("elapsed_ns=")
                .and_then(|n| n.parse::<u64>().ok())
                .is_none_or(|value| value == 0)
        {
            return Err("invalid fixed-model completion report".into());
        }
        let hash = words[4]
            .strip_prefix("sha256=")
            .ok_or("missing output digest")?;
        if hash.len() != 64
            || !hash
                .bytes()
                .all(|byte| byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte))
        {
            return Err("invalid model output digest".into());
        }
        hashes.push(hash);
    }
    let words: Vec<_> = lines[3].split_whitespace().collect();
    if words.len() != 3
        || words[0] != "output_bytes=237600"
        || words[2] != "repeated_output=identical"
        || words[1]
            .strip_prefix("changed_by_input=")
            .and_then(|n| n.parse::<u32>().ok())
            .is_none_or(|value| !(1..=237600).contains(&value))
        || hashes[0] != hashes[2]
        || hashes[0] == hashes[1]
    {
        return Err("fixed-model determinism or input-dependence check failed".into());
    }
    Ok(())
}

fn verify_vpu_boot(text: &str) -> Result<u64, String> {
    let fields: Vec<_> = text.split_whitespace().collect();
    if fields.len() != 4
        || fields[0] != "state=0x10100"
        || fields[1] != "status=0x1"
        || fields[2] != "interrupts=1"
    {
        return Err("invalid VPU0 ready state or interrupt count".into());
    }
    let elapsed = fields[3]
        .strip_prefix("elapsed_ns=")
        .filter(|value| !value.is_empty() && value.bytes().all(|byte| byte.is_ascii_digit()))
        .and_then(|value| value.parse::<u64>().ok())
        .filter(|&value| value > 0 && value <= 2_000_000_000)
        .ok_or("invalid VPU0 boot duration")?;
    Ok(elapsed)
}

fn verify_vpu_mailbox(text: &str, loader: bool) -> Result<(u32, u64, u64), String> {
    let fields: Vec<_> = text.split_whitespace().collect();
    let expected = if loader {
        "state=0x240100"
    } else {
        "state=0x220100"
    };
    if fields.len() != 8
        || fields[1] != expected
        || !matches!(fields[2], "status=0x1" | "status=0x2")
        || fields[3] != "interrupts=1"
        || fields[7]
            != if loader {
                "compared_bytes=79"
            } else {
                "compared_bytes=0"
            }
    {
        return Err("invalid VPU0 command state or code comparison".into());
    }
    let version = fields[0]
        .strip_prefix("version=0x")
        .and_then(|value| u32::from_str_radix(value, 16).ok())
        .filter(|&value| value >= 0x18070300 && value != u32::MAX)
        .ok_or("incompatible VPU firmware protocol version")?;
    let duration = |field: &str, prefix: &str, allow_zero: bool| -> Result<u64, String> {
        field
            .strip_prefix(prefix)
            .filter(|value| !value.is_empty() && value.bytes().all(|byte| byte.is_ascii_digit()))
            .and_then(|value| value.parse::<u64>().ok())
            .filter(|&value| (allow_zero || value > 0) && value <= 2_000_000_000)
            .ok_or_else(|| "invalid VPU0 command duration".into())
    };
    let mailbox_ns = duration(fields[4], "mailbox_ns=", false)?;
    let loader_ns = duration(fields[5], "loader_ns=", !loader)?;
    if !loader && loader_ns != 0 {
        return Err("unexpected VPU0 loader duration".into());
    }
    duration(fields[6], "boot_ns=", false)?;
    Ok((version, mailbox_ns, loader_ns))
}

fn inspect(command: &str) -> Result<(), String> {
    let file =
        File::open("/dev/apusys").map_err(|error| format!("cannot open /dev/apusys: {error}"))?;
    let info: Info = query(&file, GET_INFO).map_err(|error| error.to_string())?;
    validate(&info)?;
    if command == "power-test" {
        if info.capabilities & CAP_POWER_TEST == 0 {
            return Err("driver does not support the power test".into());
        }
        let test: PowerTest = query(&file, POWER_TEST).map_err(|error| error.to_string())?;
        if test.hw_revision == u32::MAX || test.reserved.iter().any(|&value| value != 0) {
            return Err("invalid hardware test response".into());
        }
        println!("MDLA revision {:#010x}", test.hw_revision);
        let state =
            Path::new("/sys/bus/platform/devices/19036000.accelerator/power/runtime_status");
        let after = fs::read_to_string(state).map_err(|error| error.to_string())?;
        println!("Runtime power after register read {}", after.trim());
        if after.trim() != "suspended" {
            return Err("MDLA did not return to runtime suspend".into());
        }
    }
    if command == "dma-test" {
        if info.capabilities & CAP_DMA_TEST == 0 {
            return Err("driver does not support the DMA mapping test".into());
        }
        let test: DmaTest = query(&file, DMA_TEST).map_err(|error| error.to_string())?;
        if test.iova >> 32 != 3 || test.bytes != 65536 || test.pages == 0 {
            return Err("invalid DMA mapping response".into());
        }
        println!(
            "DMA mapping {:#x}, {} bytes, {} pages checked",
            test.iova, test.bytes, test.pages
        );
        println!("Page-table mappings checked. No hardware workload submitted.");
    }
    if matches!(command, "selftest" | "selftest-maxpower") {
        if info.capabilities & CAP_SELFTEST == 0 {
            return Err("driver does not support the fixed MDLA self-test".into());
        }
        let (request, expected_bytes) = if command == "selftest-maxpower" {
            (SELFTEST_MAXPOWER, 2097152)
        } else {
            (SELFTEST, 31744)
        };
        let test: SelfTest = query(&file, request).map_err(|error| error.to_string())?;
        println!(
            "MDLA execution {:.3} ms, completed ID {}, {} interrupts",
            test.elapsed_ns as f64 / 1_000_000.0,
            test.completed_id,
            test.interrupts
        );
        println!(
            "Output comparison {} bytes, {} mismatches",
            test.compared_bytes, test.mismatched_bytes
        );
        verify_selftest(&test, expected_bytes)?;
    }
    if command == "edma-copy-test" {
        let copied = fs::read_to_string("/sys/kernel/debug/19027000.dma-controller/copy_test")
            .map_err(|error| error.to_string())?;
        verify_diagnostic_bytes(&copied, 65536)?;
        println!("APU EDMA copied and verified 65536 bytes");
    }
    if command == "chain-test" {
        if info.capabilities & CAP_SELFTEST == 0 {
            return Err("driver does not support fixed MDLA diagnostics".into());
        }
        let compared = fs::read_to_string("/sys/kernel/debug/19036000.accelerator/chain_test")
            .map_err(|error| error.to_string())?;
        verify_diagnostic_bytes(&compared, 73 * 31744)?;
        println!("MDLA chain completed 73 commands and verified 2317312 bytes");
    }

    if matches!(command, "model-test" | "model-landscape-test") {
        let name = if command == "model-test" {
            "model_test"
        } else {
            "model_landscape_test"
        };
        let mut text = String::new();
        File::open(format!("/sys/kernel/debug/19036000.accelerator/{name}"))
            .map_err(|error| error.to_string())?
            .take(2049)
            .read_to_string(&mut text)
            .map_err(|error| error.to_string())?;
        if text.len() > 2048 {
            return Err("oversized fixed-model diagnostic".into());
        }
        verify_model_diagnostic(&text)?;
        print!("{text}");
        println!(
            "Fixed-model completion and repeatability pass. Numerical accuracy remains unverified."
        );
    }
    if command == "vpu-boot-test" {
        let mut text = String::new();
        File::open("/sys/kernel/debug/1d100000.dsp/boot_test")
            .map_err(|error| error.to_string())?
            .take(257)
            .read_to_string(&mut text)
            .map_err(|error| error.to_string())?;
        if text.len() > 256 {
            return Err("oversized VPU0 boot report".into());
        }
        let elapsed = verify_vpu_boot(&text)?;
        let state =
            fs::read_to_string("/sys/bus/platform/devices/1d100000.dsp/power/runtime_status")
                .map_err(|error| error.to_string())?;
        if state.trim() != "suspended" {
            return Err("VPU0 did not return to runtime suspend".into());
        }
        println!(
            "VPU0 firmware ready in {:.3} ms, one interrupt, runtime suspended",
            elapsed as f64 / 1_000_000.0
        );
        println!("Firmware boot checked. VPU algorithm execution remains unavailable.");
    }
    if matches!(command, "vpu-mailbox-test" | "vpu-loader-test") {
        let loader = command == "vpu-loader-test";
        let name = if loader {
            "loader_test"
        } else {
            "mailbox_test"
        };
        let mut text = String::new();
        File::open(format!("/sys/kernel/debug/1d100000.dsp/{name}"))
            .map_err(|error| error.to_string())?
            .take(513)
            .read_to_string(&mut text)
            .map_err(|error| error.to_string())?;
        if text.len() > 512 {
            return Err("oversized VPU0 command report".into());
        }
        let (version, mailbox_ns, loader_ns) = verify_vpu_mailbox(&text, loader)?;
        let state =
            fs::read_to_string("/sys/bus/platform/devices/1d100000.dsp/power/runtime_status")
                .map_err(|error| error.to_string())?;
        if state.trim() != "suspended" {
            return Err("VPU0 did not return to runtime suspend".into());
        }
        println!(
            "VPU0 protocol {version:#x}, mailbox {:.3} ms, runtime suspended",
            mailbox_ns as f64 / 1_000_000.0
        );
        if loader {
            println!(
                "Fixed algorithm loaded in {:.3} ms, 79 entry-code bytes verified",
                loader_ns as f64 / 1_000_000.0
            );
        }
        println!("No image or inference request submitted to the algorithm.");
    }
    let info: Info = query(&file, GET_INFO).map_err(|error| error.to_string())?;
    print!("{}", report(&info)?);
    Ok(())
}

fn main() -> ExitCode {
    let args = env::args().skip(1).collect::<Vec<_>>();
    let command = match args.as_slice() {
        [] => "spec",
        [argument]
            if [
                "spec",
                "power-test",
                "dma-test",
                "selftest",
                "selftest-maxpower",
                "edma-copy-test",
                "chain-test",
                "model-test",
                "model-landscape-test",
                "vpu-boot-test",
                "vpu-mailbox-test",
                "vpu-loader-test",
            ]
            .contains(&argument.as_str()) =>
        {
            argument.as_str()
        }
        [argument] if argument == "--power-test" => "power-test",
        _ => {
            eprintln!(
                "usage mt6885-apu [spec | power-test | dma-test | selftest | selftest-maxpower | edma-copy-test | chain-test | model-test | model-landscape-test | vpu-boot-test | vpu-mailbox-test | vpu-loader-test]"
            );
            return ExitCode::FAILURE;
        }
    };
    match inspect(command) {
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
    fn diagnostic_counts_require_the_complete_expected_result() {
        assert!(verify_diagnostic_bytes("2317312\n", 73 * 31744).is_ok());
        for text in [
            "",
            "0",
            "31744",
            "2317313",
            "-2317312",
            "+2317312",
            "2317312 errors",
        ] {
            assert!(verify_diagnostic_bytes(text, 73 * 31744).is_err());
        }
    }

    #[test]
    fn model_report_requires_complete_deterministic_input_dependent_output() {
        let zero = "0".repeat(64);
        let one = "1".repeat(64);
        let valid = format!(
            "pass=0 commands=73 interrupts=1 elapsed_ns=73000000 sha256={zero}\n\
             pass=1 commands=73 interrupts=1 elapsed_ns=73000000 sha256={one}\n\
             pass=2 commands=73 interrupts=1 elapsed_ns=73000000 sha256={zero}\n\
             output_bytes=237600 changed_by_input=230000 repeated_output=identical\n"
        );
        assert!(verify_model_diagnostic(&valid).is_ok());
        for invalid in [
            String::new(),
            valid.lines().take(3).collect::<Vec<_>>().join("\n"),
            valid.replace("commands=73", "commands=72"),
            valid.replace("interrupts=1", "interrupts=0"),
            valid.replace("elapsed_ns=73000000", "elapsed_ns=0"),
            valid.replace("changed_by_input=230000", "changed_by_input=0"),
            valid.replace("changed_by_input=230000", "changed_by_input=237601"),
            valid.replace("output_bytes=237600", "output_bytes=237599"),
            valid.replace("repeated_output=identical", "repeated_output=different"),
            valid.replace(&one, &zero),
            valid.replace(&one, "bad"),
            valid.replacen(&zero, &one, 1),
            format!("{valid}unexpected\n"),
        ] {
            assert!(verify_model_diagnostic(&invalid).is_err(), "{invalid}");
        }
    }

    #[test]
    fn vpu_boot_requires_exact_ready_state_and_bounded_duration() {
        let valid = "state=0x10100 status=0x1 interrupts=1 elapsed_ns=7599923\n";
        assert_eq!(verify_vpu_boot(valid).unwrap(), 7599923);
        for invalid in [
            String::new(),
            valid.replace("0x10100", "0x100"),
            valid.replace("status=0x1", "status=0x2"),
            valid.replace("interrupts=1", "interrupts=0"),
            valid.replace("interrupts=1", "interrupts=2"),
            valid.replace("7599923", "0"),
            valid.replace("7599923", "+7599923"),
            valid.replace("7599923", "2000000001"),
            valid.replace("7599923", "18446744073709551616"),
            format!("{valid}unexpected"),
        ] {
            assert!(verify_vpu_boot(&invalid).is_err(), "{invalid}");
        }
    }

    #[test]
    fn vpu_mailbox_and_loader_reports_require_complete_matching_results() {
        let mailbox = "version=0x18070300 state=0x220100 status=0x1 interrupts=1 mailbox_ns=1000 loader_ns=0 boot_ns=7599923 compared_bytes=0\n";
        let loader = mailbox
            .replace("state=0x220100", "state=0x240100")
            .replace("loader_ns=0", "loader_ns=1000")
            .replace("compared_bytes=0", "compared_bytes=79");
        assert_eq!(
            verify_vpu_mailbox(mailbox, false).unwrap(),
            (0x18070300, 1000, 0)
        );
        assert!(verify_vpu_mailbox(&loader, true).is_ok());
        assert!(verify_vpu_mailbox(&loader.replace("status=0x1", "status=0x2"), true).is_ok());
        assert!(verify_vpu_mailbox(mailbox, true).is_err());
        assert!(verify_vpu_mailbox(&loader, false).is_err());
        for invalid in [
            String::new(),
            loader.replace("0x18070300", "0x180702ff"),
            loader.replace("0x18070300", "0xffffffff"),
            loader.replace("0x240100", "0x10100"),
            loader.replace("status=0x1", "status=0x4"),
            loader.replace("interrupts=1", "interrupts=2"),
            loader.replace("mailbox_ns=1000", "mailbox_ns=0"),
            loader.replace("loader_ns=1000", "loader_ns=0"),
            loader.replace("boot_ns=7599923", "boot_ns=2000000001"),
            loader.replace("compared_bytes=79", "compared_bytes=78"),
            format!("{loader}extra"),
        ] {
            assert!(verify_vpu_mailbox(&invalid, true).is_err(), "{invalid}");
        }
        assert!(verify_vpu_mailbox(&mailbox.replace("loader_ns=0", "loader_ns=1"), false).is_err());
    }

    fn sample() -> Info {
        Info {
            abi_version: ABI_VERSION,
            soc_id: 6885,
            mdla_version: 0x0105,
            mdla_cores: 2,
            vpu_cores: 3,
            command_bytes: 448,
            mdla_mask: 1,
            capabilities: CAP_INFO | CAP_POWER_TEST,
            ..Info::default()
        }
    }

    #[test]
    fn abi_layout() {
        assert_eq!(size_of::<Info>(), 64);
        assert_eq!(size_of::<PowerTest>(), 16);
        assert_eq!(GET_INFO, 0x8040_b700);
        assert_eq!(POWER_TEST, 0x8010_b701);
        assert_eq!(size_of::<DmaTest>(), 16);
        assert_eq!(size_of::<SelfTest>(), 32);
        assert_eq!(DMA_TEST, 0x8010_b702);
        assert_eq!(SELFTEST, 0x8020_b703);
    }

    #[test]
    fn report_does_not_claim_execution_or_measured_revision() {
        let text = report(&sample()).unwrap();
        assert!(text.contains("General model execution unavailable"));
        assert!(text.contains("MDLA revision unverified"));
        assert!(text.contains("fuse availability unverified"));
    }

    #[test]
    fn fixed_model_io_does_not_advertise_general_inference() {
        let mut info = sample();
        info.capabilities |= CAP_FIXED_MODEL;
        let text = report(&info).unwrap();
        assert!(text.contains("Fixed model I/O two device-owned models, root-only"));
        assert!(text.contains("General model execution unavailable"));
    }

    #[test]
    fn measured_revision_report() {
        let mut info = sample();
        info.capabilities |= CAP_HW_REVISION;
        info.hw_revision = 0x210;
        assert!(
            report(&info)
                .unwrap()
                .contains("0x00000210 (hardware read)")
        );
    }

    #[test]
    fn rejects_malformed_responses() {
        for info in [
            Info {
                abi_version: 2,
                ..sample()
            },
            Info {
                mdla_version: 0x500,
                ..sample()
            },
            Info {
                soc_id: 6989,
                ..sample()
            },
            Info {
                mdla_cores: 0,
                ..sample()
            },
            Info {
                mdla_cores: 33,
                ..sample()
            },
            Info {
                mdla_mask: 0,
                ..sample()
            },
            Info {
                mdla_mask: 4,
                ..sample()
            },
            Info {
                command_bytes: 0,
                ..sample()
            },
            Info {
                capabilities: 0,
                ..sample()
            },
            Info {
                reserved: [1; 7],
                ..sample()
            },
        ] {
            assert!(validate(&info).is_err(), "{info:?}");
        }
    }

    #[test]
    fn accepts_largest_valid_mask_without_overflow() {
        assert!(
            validate(&Info {
                mdla_cores: 32,
                mdla_mask: u32::MAX,
                ..sample()
            })
            .is_ok()
        );
    }

    #[test]
    fn wrong_device_is_rejected() {
        let file = File::open("/dev/null").unwrap();
        assert_eq!(
            query::<Info>(&file, GET_INFO).unwrap_err().raw_os_error(),
            Some(25)
        );
    }
    #[test]
    fn selftest_needs_exact_numerical_output() {
        let mut test = SelfTest {
            elapsed_ns: 1000,
            completed_id: 1,
            interrupts: 1,
            compared_bytes: 31744,
            ..SelfTest::default()
        };
        assert!(verify_selftest(&test, 31744).is_ok());
        assert!(verify_selftest(&test, 2097152).is_err());
        test.mismatched_bytes = 1;
        assert!(verify_selftest(&test, 31744).is_err());
        test.mismatched_bytes = 0;
        test.completed_id = 0;
        assert!(verify_selftest(&test, 31744).is_err());
        test.completed_id = 1;
        test.interrupts = 0;
        assert!(verify_selftest(&test, 31744).is_err());
        test.interrupts = 1;
        test.reserved[1] = 1;
        assert!(verify_selftest(&test, 31744).is_err());
    }
}
