// SPDX-License-Identifier: GPL-2.0-only
// Native Linux interface for the MT6885 APU bring-up driver.

use std::{
    env,
    ffi::{c_int, c_ulong},
    fs::{self, File},
    io,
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
         Model execution {}\n",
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
            ]
            .contains(&argument.as_str()) =>
        {
            argument.as_str()
        }
        [argument] if argument == "--power-test" => "power-test",
        _ => {
            eprintln!(
                "usage mt6885-apu [spec | power-test | dma-test | selftest | selftest-maxpower | edma-copy-test | chain-test]"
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
        assert!(text.contains("Model execution unavailable"));
        assert!(text.contains("MDLA revision unverified"));
        assert!(text.contains("fuse availability unverified"));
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
