// SPDX-License-Identifier: GPL-2.0-only
// Read-only inspection of the device-owned MT6885 compiled-network container.

use std::{
    collections::{HashMap, HashSet},
    env,
    fs::File,
    io::{Read, Write},
    ops::Range,
    path::Path,
    process::ExitCode,
};

const MAX_FILE_BYTES: u64 = 64 * 1024 * 1024;
const MAX_ITEMS: usize = 65536;
const MAX_RANK: usize = 32;
const FORMAT: u32 = 0x314af;
const MDLA_COMMAND_BYTES: usize = 448;

mod load;

type Result<T> = std::result::Result<T, String>;

struct Reader<'a> {
    data: &'a [u8],
    offset: usize,
}

impl<'a> Reader<'a> {
    fn take(&mut self, bytes: usize) -> Result<&'a [u8]> {
        let end = self.offset.checked_add(bytes).ok_or("range overflow")?;
        let value = self
            .data
            .get(self.offset..end)
            .ok_or_else(|| format!("truncated model at byte {:#x}", self.offset))?;
        self.offset = end;
        Ok(value)
    }

    fn byte(&mut self) -> Result<u8> {
        Ok(self.take(1)?[0])
    }

    fn word(&mut self) -> Result<u32> {
        Ok(u32::from_le_bytes(self.take(4)?.try_into().unwrap()))
    }

    fn long(&mut self) -> Result<u64> {
        Ok(u64::from_le_bytes(self.take(8)?.try_into().unwrap()))
    }

    fn count(&mut self, minimum_bytes: usize) -> Result<usize> {
        let count = usize::try_from(self.long()?).map_err(|_| "count overflow")?;
        if count > MAX_ITEMS || count > (self.data.len() - self.offset) / minimum_bytes {
            return Err("container count exceeds inspection limits or remaining input".into());
        }
        Ok(count)
    }

    fn dimensions(&mut self) -> Result<Vec<u32>> {
        let count = self.count(4)?;
        if count > MAX_RANK {
            return Err("tensor rank exceeds inspection limit".into());
        }
        (0..count).map(|_| self.word()).collect()
    }

    fn bindings(&mut self) -> Result<Vec<Binding>> {
        let count = self.count(16)?;
        let mut bindings = Vec::with_capacity(count);
        for _ in 0..count {
            let index = self.long()?;
            let entries = self.count(16)?;
            let mut tensors = Vec::with_capacity(entries);
            for _ in 0..entries {
                tensors.push((self.long()?, self.word()?, self.word()?));
            }
            bindings.push(Binding { index, tensors });
        }
        Ok(bindings)
    }

    fn blobs(&mut self) -> Result<Vec<Blob>> {
        let count = self.count(16)?;
        let mut blobs = Vec::with_capacity(count);
        let mut keys = HashSet::new();
        for _ in 0..count {
            let key = self.long()?;
            if !keys.insert(key) {
                return Err("duplicate payload key".into());
            }
            let bytes = usize::try_from(self.long()?).map_err(|_| "payload length overflow")?;
            let start = self.offset;
            self.take(bytes)?;
            blobs.push(Blob {
                key,
                range: start..self.offset,
            });
        }
        Ok(blobs)
    }

    fn section(&mut self) -> Result<Section> {
        let kind = self.long()?;
        let flags = self.long()?;
        let count = self.count(16)?;
        let mut relocations = Vec::with_capacity(count);
        for _ in 0..count {
            relocations.push((self.word()?, self.word()?, self.long()?));
        }
        let count = self.count(15)?;
        let mut buffers = Vec::with_capacity(count);
        for _ in 0..count {
            buffers.push(Buffer {
                id: self.word()?,
                bytes: self.long()?,
                attributes: [self.byte()?, self.byte()?, self.byte()?],
            });
        }
        let count = self.count(62)?;
        let mut tensors = Vec::with_capacity(count);
        for _ in 0..count {
            tensors.push(Tensor {
                id: self.long()?,
                bytes: self.long()?,
                buffer: self.long()?,
                offset: self.long()?,
                metadata: [self.word()?, self.word()?, self.word()?],
                dimensions: self.dimensions()?,
                alternate_dimensions: self.dimensions()?,
                attributes: [self.byte()?, self.byte()?],
            });
        }
        let flag = self.byte()?;
        let inputs = self.bindings()?;
        let outputs = self.bindings()?;
        let command_key = self.long()?;
        let blobs = self.blobs()?;
        let extensions = self.blobs()?;
        let section = Section {
            kind,
            flags,
            relocations,
            buffers,
            tensors,
            flag,
            inputs,
            outputs,
            command_key,
            blobs,
            extensions,
        };
        section.validate()?;
        Ok(section)
    }
}

#[derive(Debug)]
struct Blob {
    key: u64,
    range: Range<usize>,
}

#[derive(Debug)]
struct Buffer {
    id: u32,
    bytes: u64,
    attributes: [u8; 3],
}

#[derive(Debug)]
struct Tensor {
    id: u64,
    bytes: u64,
    buffer: u64,
    offset: u64,
    metadata: [u32; 3],
    dimensions: Vec<u32>,
    alternate_dimensions: Vec<u32>,
    attributes: [u8; 2],
}

#[derive(Debug)]
struct Binding {
    index: u64,
    tensors: Vec<(u64, u32, u32)>,
}

#[derive(Debug)]
struct Section {
    kind: u64,
    flags: u64,
    relocations: Vec<(u32, u32, u64)>,
    buffers: Vec<Buffer>,
    tensors: Vec<Tensor>,
    flag: u8,
    inputs: Vec<Binding>,
    outputs: Vec<Binding>,
    command_key: u64,
    blobs: Vec<Blob>,
    extensions: Vec<Blob>,
}

impl Section {
    fn validate(&self) -> Result<()> {
        let mut buffers = HashMap::new();
        for buffer in &self.buffers {
            if buffers.insert(u64::from(buffer.id), buffer).is_some() {
                return Err("duplicate buffer ID".into());
            }
        }
        let mut tensors = HashSet::new();
        for tensor in &self.tensors {
            if !tensors.insert(tensor.id) {
                return Err("duplicate tensor ID".into());
            }
            let buffer = buffers
                .get(&tensor.buffer)
                .ok_or("tensor references an unknown buffer")?;
            if tensor
                .offset
                .checked_add(tensor.bytes)
                .is_none_or(|end| end > buffer.bytes)
            {
                return Err("tensor range exceeds its buffer".into());
            }
        }
        self.buffer_bytes()?;
        Ok(())
    }

    fn relocation_audit(&self) -> RelocationAudit {
        let extents: HashMap<_, _> = self
            .blobs
            .iter()
            .map(|blob| (blob.key, blob.range.len() as u64))
            .chain(self.tensors.iter().map(|tensor| (tensor.id, tensor.bytes)))
            .collect();
        let command_bytes = self
            .blobs
            .iter()
            .find(|blob| blob.key == self.command_key)
            .map(|blob| blob.range.len() as u64);
        let mut offsets = HashSet::new();
        let mut audit = RelocationAudit::default();
        for &(offset, field, token) in &self.relocations {
            if !offsets.insert(offset) {
                audit.duplicate_offsets += 1;
            }
            if offset % 4 != 0 || command_bytes.is_none_or(|bytes| u64::from(offset) + 4 > bytes) {
                audit.invalid_offsets += 1;
            }
            if token & 7 != 2 {
                audit.other_tags += 1;
                continue;
            }
            if let Some(&bytes) = extents.get(&(token >> 3)) {
                audit.resolved += 1;
                if u64::from(field) >= bytes {
                    audit.outside_targets += 1;
                }
            } else {
                audit.unresolved += 1;
            }
        }
        audit
    }

    fn buffer_bytes(&self) -> Result<u64> {
        self.buffers.iter().try_fold(0u64, |sum, buffer| {
            sum.checked_add(buffer.bytes)
                .ok_or_else(|| "buffer byte total overflow".into())
        })
    }

    fn describe_bindings(&self, label: &str, bindings: &[Binding]) {
        let tensors: HashMap<_, _> = self
            .tensors
            .iter()
            .map(|tensor| (tensor.id, tensor))
            .collect();
        for binding in bindings {
            for &(id, first, second) in &binding.tensors {
                if let Some(tensor) = tensors.get(&id) {
                    println!(
                        "    {label} {} tensor {id:#x}, shape {:?}, alternate {:?}, {} bytes, buffer {}, offset {}, metadata {:?}, attributes {:?}, binding fields [{first}, {second}]",
                        binding.index,
                        tensor.dimensions,
                        tensor.alternate_dimensions,
                        tensor.bytes,
                        tensor.buffer,
                        tensor.offset,
                        tensor.metadata,
                        tensor.attributes,
                    );
                } else {
                    println!("    {label} {} unresolved tensor {id:#x}", binding.index);
                }
            }
        }
    }
}

#[derive(Debug, Default)]
struct RelocationAudit {
    resolved: usize,
    unresolved: usize,
    other_tags: usize,
    outside_targets: usize,
    duplicate_offsets: usize,
    invalid_offsets: usize,
}

#[derive(Debug, Default, PartialEq)]
struct CommandAudit {
    records: usize,
    sequential_ids: usize,
    interrupt_records: usize,
    last_interrupt: bool,
}

fn command_audit(data: &[u8]) -> Option<CommandAudit> {
    if data.is_empty() || data.len() % MDLA_COMMAND_BYTES != 0 {
        return None;
    }
    let mut audit = CommandAudit {
        records: data.len() / MDLA_COMMAND_BYTES,
        ..Default::default()
    };
    for (index, record) in data.chunks_exact(MDLA_COMMAND_BYTES).enumerate() {
        let id = u32::from_le_bytes(record[0x150..0x154].try_into().unwrap());
        let interrupt = u32::from_le_bytes(record[0x154..0x158].try_into().unwrap());
        audit.sequential_ids += usize::from(id as usize == index + 1);
        let enabled = interrupt & (1 << 24) != 0;
        audit.interrupt_records += usize::from(enabled);
        if index + 1 == audit.records {
            audit.last_interrupt = enabled;
        }
    }
    Some(audit)
}

#[derive(Debug)]
struct Graph {
    sections: Vec<Section>,
    inputs: Vec<Binding>,
    outputs: Vec<Binding>,
}

#[derive(Debug)]
struct Model {
    header_flags: u32,
    graphs: Vec<Graph>,
}

fn parse(data: &[u8]) -> Result<Model> {
    if data.len() as u64 > MAX_FILE_BYTES {
        return Err("model exceeds the 64 MiB inspection limit".into());
    }
    let mut reader = Reader { data, offset: 0 };
    let header = reader.long()?;
    if header & 0xfff != 0xd1a {
        return Err("unrecognized DLA magic".into());
    }
    if (header >> 12) & 0xfffff != u64::from(FORMAT) {
        return Err("unsupported DLA format version".into());
    }
    let count = reader.count(8)?;
    if count == 0 || count > 64 {
        return Err("graph count outside inspection limits".into());
    }
    let mut graphs = Vec::with_capacity(count);
    for _ in 0..count {
        let count = reader.count(65)?;
        let mut sections = Vec::with_capacity(count);
        for _ in 0..count {
            sections.push(reader.section()?);
        }
        graphs.push(Graph {
            sections,
            inputs: reader.bindings()?,
            outputs: reader.bindings()?,
        });
    }
    if reader.offset != data.len() {
        return Err("trailing bytes after compiled network".into());
    }
    Ok(Model {
        header_flags: (header >> 32) as u32,
        graphs,
    })
}

fn inspect(path: &Path, check_load: bool) -> Result<()> {
    let mut data = Vec::new();
    File::open(path)
        .map_err(|error| error.to_string())?
        .take(MAX_FILE_BYTES + 1)
        .read_to_end(&mut data)
        .map_err(|error| error.to_string())?;
    let model = parse(&data)?;
    println!(
        "DLA format {FORMAT:#x}, header flags {:#x}, {} graphs, {} file bytes",
        model.header_flags,
        model.graphs.len(),
        data.len()
    );
    for (graph_index, graph) in model.graphs.iter().enumerate() {
        println!(
            "Graph {graph_index}, {} sections, {} input groups, {} output groups",
            graph.sections.len(),
            graph.inputs.len(),
            graph.outputs.len()
        );
        for (section_index, section) in graph.sections.iter().enumerate() {
            println!(
                "  Section {section_index}, type {:#x}, flags {:#x}, trailing flag {}",
                section.kind, section.flags, section.flag
            );
            println!(
                "    {} buffers, {} declared bytes, {} tensors, {} relocation records",
                section.buffers.len(),
                section.buffer_bytes()?,
                section.tensors.len(),
                section.relocations.len()
            );
            let attributes: HashSet<_> = section
                .buffers
                .iter()
                .map(|buffer| buffer.attributes)
                .collect();
            let mut attributes: Vec<_> = attributes.into_iter().collect();
            attributes.sort();
            println!("    Buffer attribute sets {attributes:?}");
            println!(
                "    {} payloads, {} extensions",
                section.blobs.len(),
                section.extensions.len()
            );
            let relocations = section.relocation_audit();
            println!(
                "    Tag-2 reference audit, {} known shifted IDs, {} unknown IDs, {} other tags",
                relocations.resolved, relocations.unresolved, relocations.other_tags
            );
            println!(
                "    Offset audit, {} invalid command locations, {} duplicate locations, {} second fields outside target lengths",
                relocations.invalid_offsets,
                relocations.duplicate_offsets,
                relocations.outside_targets
            );

            if let Some(blob) = section
                .blobs
                .iter()
                .find(|blob| blob.key == section.command_key)
            {
                println!(
                    "    Command payload {:#x}, {} bytes at file offset {:#x}",
                    blob.key,
                    blob.range.len(),
                    blob.range.start
                );
                if blob.range.len() != 0 && blob.range.len() % MDLA_COMMAND_BYTES == 0 {
                    println!(
                        "    Length matches {} records of the 448-byte MDLA format, execution unverified",
                        blob.range.len() / MDLA_COMMAND_BYTES
                    );
                    let audit = command_audit(&data[blob.range.clone()]).unwrap();
                    println!(
                        "    MDLA-layout audit, {}/{} sequential IDs, {} completion-enabled records, final completion {}",
                        audit.sequential_ids,
                        audit.records,
                        audit.interrupt_records,
                        audit.last_interrupt
                    );
                }
            } else {
                println!(
                    "    Command payload key {:#x} has no local blob",
                    section.command_key
                );
            }
            section.describe_bindings("Input", &section.inputs);
            section.describe_bindings("Output", &section.outputs);
        }
    }
    if check_load {
        let prepared = load::prepare(&model, &data, 0x300000000)?;
        println!(
            "Native load check, {} staged bytes, {} relocated words, {} commands, {} input views, {} output views",
            prepared.arena.len(),
            prepared.relocations,
            prepared.commands.len() / MDLA_COMMAND_BYTES,
            prepared.inputs.len(),
            prepared.outputs.len(),
        );
        println!("Addresses use an offline test layout. No DMA memory is allocated.");
    }
    println!("No hardware access or model execution.");
    Ok(())
}

// The diagnostic file contains private model bytes. It is never part of a package.
fn diagnostic_image(prepared: &load::PreparedModel) -> Result<Vec<u8>> {
    if prepared.inputs.len() != 1 || prepared.outputs.len() != 1 {
        return Err("diagnostic export requires exactly one input and output".into());
    }
    let table_end = 64usize
        .checked_add(
            prepared
                .relocation_offsets
                .len()
                .checked_mul(4)
                .ok_or("table overflow")?,
        )
        .ok_or("table overflow")?;
    let payload = table_end.checked_add(4095).ok_or("alignment overflow")? & !4095;
    let mut output = vec![
        0;
        payload
            .checked_add(prepared.arena.len())
            .ok_or("file overflow")?
    ];
    output[..8].copy_from_slice(b"MTKMDL15");
    let input = &prepared.inputs[0];
    let result = &prepared.outputs[0];
    for (i, value) in [
        1,
        prepared.arena.len(),
        prepared.commands.start,
        prepared.commands.len(),
        input.start,
        input.len(),
        result.start,
        result.len(),
        prepared.relocation_offsets.len(),
        payload,
    ]
    .into_iter()
    .enumerate()
    {
        output[8 + i * 4..12 + i * 4].copy_from_slice(
            &u32::try_from(value)
                .map_err(|_| "diagnostic field overflow")?
                .to_le_bytes(),
        );
    }
    for (i, &offset) in prepared.relocation_offsets.iter().enumerate() {
        output[64 + i * 4..68 + i * 4].copy_from_slice(
            &u32::try_from(offset)
                .map_err(|_| "patch offset overflow")?
                .to_le_bytes(),
        );
    }
    output[payload..].copy_from_slice(&prepared.arena);
    Ok(output)
}

fn export_diagnostic(source: &Path, destination: &Path) -> Result<()> {
    use std::os::unix::fs::OpenOptionsExt;
    let file = File::open(source).map_err(|error| error.to_string())?;
    if file.metadata().map_err(|error| error.to_string())?.len() > MAX_FILE_BYTES {
        return Err("model exceeds the 64 MiB inspection limit".into());
    }
    let mut data = Vec::new();
    file.take(MAX_FILE_BYTES + 1)
        .read_to_end(&mut data)
        .map_err(|error| error.to_string())?;
    if data.len() as u64 > MAX_FILE_BYTES {
        return Err("model exceeds the 64 MiB inspection limit".into());
    }
    let model = parse(&data)?;
    let prepared = load::prepare(&model, &data, 0x300000000)?;
    let image = diagnostic_image(&prepared)?;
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
        "Exported {} private diagnostic bytes. No hardware access.",
        image.len()
    );
    Ok(())
}

fn main() -> ExitCode {
    let mut arguments: Vec<_> = env::args_os().skip(1).collect();
    if arguments.first().is_some_and(|arg| arg == "--prepare-test") {
        if arguments.len() != 3 {
            eprintln!("usage mt6885-apu-model --prepare-test PRIVATE_MODEL.dla NEW_PRIVATE.diag");
            return ExitCode::FAILURE;
        }
        return match export_diagnostic(Path::new(&arguments[1]), Path::new(&arguments[2])) {
            Ok(()) => ExitCode::SUCCESS,
            Err(error) => {
                eprintln!("diagnostic export failed — {error}");
                ExitCode::FAILURE
            }
        };
    }
    let check_load = arguments.first().is_some_and(|arg| arg == "--check-load");
    if check_load {
        arguments.remove(0);
    }
    if arguments.is_empty() {
        eprintln!("usage mt6885-apu-model [--check-load] DEVICE_OWNED_MODEL.dla ...");
        return ExitCode::FAILURE;
    }
    for argument in arguments {
        if let Err(error) = inspect(Path::new(&argument), check_load) {
            eprintln!(
                "model inspection failed for {} — {error}",
                Path::new(&argument).display()
            );
            return ExitCode::FAILURE;
        }
    }
    ExitCode::SUCCESS
}

#[cfg(test)]
mod tests {
    use super::*;
    fn long(data: &mut Vec<u8>, value: u64) {
        data.extend_from_slice(&value.to_le_bytes());
    }
    fn minimal() -> Vec<u8> {
        let mut data = Vec::new();
        for value in [0x314afd1a, 1, 1, 201, 0, 0, 0, 0] {
            long(&mut data, value);
        }
        data.push(1);
        for value in [0, 0, 0x123, 1, 0x123, 4] {
            long(&mut data, value);
        }
        data.extend_from_slice(&[1, 2, 3, 4]);
        for _ in 0..3 {
            long(&mut data, 0);
        }
        data
    }
    #[test]
    fn diagnostic_header_and_relocation_table() {
        let prepared = load::PreparedModel {
            arena: vec![0x5a; 16384],
            commands: 4096..4544,
            inputs: vec![0..64],
            outputs: vec![8192..8256],
            relocations: 2,
            relocation_offsets: vec![4096, 4104],
        };
        let image = diagnostic_image(&prepared).unwrap();
        assert_eq!(&image[..8], b"MTKMDL15");
        let words: Vec<_> = image[8..48]
            .chunks_exact(4)
            .map(|word| u32::from_le_bytes(word.try_into().unwrap()))
            .collect();
        assert_eq!(words, [1, 16384, 4096, 448, 0, 64, 8192, 64, 2, 4096]);
        assert_eq!(&image[64..72], &[0, 16, 0, 0, 8, 16, 0, 0]);
        assert!(
            image[48..64]
                .iter()
                .chain(&image[72..4096])
                .all(|&byte| byte == 0)
        );
        assert_eq!(&image[4096..], &prepared.arena);
    }
    #[test]
    fn diagnostic_export_requires_single_io() {
        let mut prepared = load::PreparedModel {
            arena: vec![0; 4096],
            commands: 0..448,
            inputs: vec![],
            outputs: vec![1024..1032],
            relocations: 0,
            relocation_offsets: vec![],
        };
        assert!(diagnostic_image(&prepared).is_err());
        prepared.inputs = vec![512..520, 520..528];
        assert!(diagnostic_image(&prepared).is_err());
    }
    #[test]
    fn valid_container() {
        let data = minimal();
        let model = parse(&data).unwrap();
        assert_eq!(model.graphs.len(), 1);
        let section = &model.graphs[0].sections[0];
        assert_eq!(section.command_key, 0x123);
        assert_eq!(&data[section.blobs[0].range.clone()], &[1, 2, 3, 4]);
    }
    #[test]
    fn all_truncations_fail() {
        let data = minimal();
        for end in 0..data.len() {
            assert!(parse(&data[..end]).is_err(), "offset {end}");
        }
    }
    #[test]
    fn wrong_magic_and_version_fail() {
        let mut data = minimal();
        data[0] ^= 1;
        assert!(parse(&data).is_err());
        data = minimal();
        data[2] ^= 1;
        assert!(parse(&data).is_err());
    }
    #[test]
    fn trailing_bytes_fail() {
        let mut data = minimal();
        data.push(0);
        assert!(parse(&data).is_err());
    }
    #[test]
    fn huge_counts_fail() {
        for offset in [8, 16, 40, 48, 56, 65, 73, 89] {
            let mut data = minimal();
            data[offset..offset + 8].copy_from_slice(&u64::MAX.to_le_bytes());
            assert!(parse(&data).is_err(), "offset {offset}");
        }
    }
    #[test]
    fn overflowing_payload_range_fails() {
        let mut data = minimal();
        data[105..113].copy_from_slice(&u64::MAX.to_le_bytes());
        assert!(parse(&data).is_err());
    }
    #[test]
    fn oversized_tensor_rank_fails() {
        let mut data = Vec::new();
        long(&mut data, 33);
        data.resize(8 + 33 * 4, 0);
        let mut reader = Reader {
            data: &data,
            offset: 0,
        };
        assert!(reader.dimensions().is_err());
    }
    #[test]
    fn checked_slice_rejects_overflow() {
        let mut reader = Reader {
            data: &[0; 8],
            offset: 1,
        };
        assert!(reader.take(usize::MAX).is_err());
    }
    fn buffer(id: u32, bytes: u64) -> Buffer {
        Buffer {
            id,
            bytes,
            attributes: [0; 3],
        }
    }
    #[test]
    fn duplicate_buffer_ids_fail() {
        let mut model = parse(&minimal()).unwrap();
        let section = &mut model.graphs[0].sections[0];
        section.buffers = vec![buffer(3, 8), buffer(3, 16)];
        assert!(section.validate().is_err());
    }
    #[test]
    fn tensor_ranges_are_checked() {
        let mut model = parse(&minimal()).unwrap();
        let section = &mut model.graphs[0].sections[0];
        section.buffers = vec![buffer(3, 16)];
        section.tensors.push(Tensor {
            id: 1,
            bytes: 8,
            buffer: 3,
            offset: 8,
            metadata: [0; 3],
            dimensions: vec![8],
            alternate_dimensions: vec![8],
            attributes: [0; 2],
        });
        assert!(section.validate().is_ok());
        section.tensors[0].offset = 9;
        assert!(section.validate().is_err());
        section.tensors[0].offset = u64::MAX;
        assert!(section.validate().is_err());
        section.tensors[0].offset = 0;
        section.tensors[0].buffer = 99;
        assert!(section.validate().is_err());
    }
    #[test]
    fn buffer_totals_are_checked() {
        let mut model = parse(&minimal()).unwrap();
        let section = &mut model.graphs[0].sections[0];
        section.buffers = vec![buffer(3, u64::MAX), buffer(4, 1)];
        assert!(section.validate().is_err());
    }
    #[test]
    fn deterministic_mutations_do_not_panic() {
        let original = minimal();
        for offset in 0..original.len() {
            for value in [1, 0x80, 0xff] {
                let mut data = original.clone();
                data[offset] ^= value;
                let _ = parse(&data);
            }
        }
    }
    #[test]
    fn relocation_audit_tracks_candidate_references() {
        let mut model = parse(&minimal()).unwrap();
        let section = &mut model.graphs[0].sections[0];
        section.relocations = vec![(0, 0, (0x123 << 3) | 2)];
        let audit = section.relocation_audit();
        assert_eq!(audit.resolved, 1);
        assert_eq!(audit.invalid_offsets, 0);
        assert_eq!(audit.outside_targets, 0);
        section.relocations.push((0, 4, (0x123 << 3) | 2));
        section.relocations.push((4, 0, (0x999 << 3) | 2));
        section.relocations.push((0, 0, 3));
        let audit = section.relocation_audit();
        assert_eq!(audit.resolved, 2);
        assert_eq!(audit.unresolved, 1);
        assert_eq!(audit.other_tags, 1);
        assert_eq!(audit.outside_targets, 1);
        assert_eq!(audit.duplicate_offsets, 2);
        assert_eq!(audit.invalid_offsets, 1);
    }
    #[test]
    fn command_audit_checks_ids_and_last_interrupt() {
        let mut data = vec![0u8; 2 * MDLA_COMMAND_BYTES];
        for index in 0..2 {
            let base = index * MDLA_COMMAND_BYTES;
            data[base + 0x150..base + 0x154].copy_from_slice(&(index as u32 + 1).to_le_bytes());
        }
        let last = MDLA_COMMAND_BYTES + 0x154;
        data[last..last + 4].copy_from_slice(&(1u32 << 24).to_le_bytes());
        let audit = command_audit(&data).unwrap();
        assert_eq!(
            audit,
            CommandAudit {
                records: 2,
                sequential_ids: 2,
                interrupt_records: 1,
                last_interrupt: true
            }
        );
        data[0x150] = 99;
        assert_eq!(command_audit(&data).unwrap().sequential_ids, 1);
        assert!(command_audit(&[]).is_none());
        assert!(command_audit(&data[..data.len() - 1]).is_none());
    }
}
