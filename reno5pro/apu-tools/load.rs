// SPDX-License-Identifier: GPL-2.0-only
// Native, offline preparation of the fixed-shape MT6885 MDLA container.

use super::{Binding, MDLA_COMMAND_BYTES, Model, Result, Tensor, command_audit};
use std::{collections::HashMap, ops::Range};

const PAGE_BYTES: u64 = 4096;
const MAX_ARENA_BYTES: u64 = 128 * 1024 * 1024;
const MAX_COMMANDS: usize = 1024;
const APERTURE: u64 = 3;

pub(super) struct PreparedModel {
    pub arena: Vec<u8>,
    pub commands: Range<usize>,
    pub inputs: Vec<Range<usize>>,
    pub outputs: Vec<Range<usize>>,
    pub relocations: usize,
    pub relocation_offsets: Vec<usize>,
}

fn align_page(value: u64) -> Result<u64> {
    value
        .checked_add(PAGE_BYTES - 1)
        .map(|value| value & !(PAGE_BYTES - 1))
        .ok_or_else(|| "page alignment overflow".into())
}

fn tensor_range(tensor: &Tensor, buffers: &HashMap<u64, Range<usize>>) -> Result<Range<usize>> {
    let buffer = buffers
        .get(&tensor.buffer)
        .ok_or("tensor references an unknown staged buffer")?;
    let start = buffer
        .start
        .checked_add(usize::try_from(tensor.offset).map_err(|_| "tensor offset overflow")?)
        .ok_or("tensor start overflow")?;
    let end = start
        .checked_add(usize::try_from(tensor.bytes).map_err(|_| "tensor size overflow")?)
        .ok_or("tensor end overflow")?;
    if start == end || end > buffer.end {
        return Err("empty tensor or range outside staged buffer".into());
    }
    Ok(start..end)
}

fn views(
    bindings: &[Binding],
    classes: &HashMap<u64, u8>,
    tensors: &HashMap<u64, &Tensor>,
    buffers: &HashMap<u64, Range<usize>>,
    kind: u8,
) -> Result<Vec<Range<usize>>> {
    let mut indices = std::collections::HashSet::new();
    let mut result = Vec::new();
    for binding in bindings {
        if !indices.insert(binding.index) || binding.tensors.is_empty() {
            return Err("duplicate or empty I/O binding group".into());
        }
        for &(id, first, second) in &binding.tensors {
            if first != 0 || second != 0 {
                return Err("unsupported I/O binding fields".into());
            }
            let tensor = tensors.get(&id).ok_or("unknown I/O tensor")?;
            if classes.get(&tensor.buffer) != Some(&kind) {
                return Err("I/O binding does not match its buffer class".into());
            }
            result.push(tensor_range(tensor, buffers)?);
        }
    }
    if result.is_empty() {
        return Err("model has no I/O views".into());
    }
    Ok(result)
}

pub(super) fn prepare(model: &Model, data: &[u8], base: u64) -> Result<PreparedModel> {
    if model.header_flags != 0 || model.graphs.len() != 1 || model.graphs[0].sections.len() != 1 {
        return Err(
            "load check requires one fixed-shape graph and section without header flags".into(),
        );
    }
    let graph = &model.graphs[0];
    let section = &graph.sections[0];
    if section.kind != 201
        || section.flags != 0
        || section.flag != 1
        || !section.extensions.is_empty()
    {
        return Err("unsupported MDLA section or extension metadata".into());
    }
    section.validate()?;
    if base % PAGE_BYTES != 0 || base >> 32 != APERTURE {
        return Err("offline base must be page aligned in the APU aperture".into());
    }

    let tensors: HashMap<_, _> = section
        .tensors
        .iter()
        .map(|tensor| (tensor.id, tensor))
        .collect();
    let mut buffers = HashMap::new();
    let mut classes = HashMap::new();
    let mut bytes = 0u64;
    for buffer in &section.buffers {
        if !matches!(buffer.attributes, [1..=4, 3, 1] | [5, 0, 1]) || buffer.bytes == 0 {
            return Err("unsupported buffer attributes or empty buffer".into());
        }
        let start = align_page(bytes)?;
        bytes = start
            .checked_add(buffer.bytes)
            .ok_or("staged buffer total overflow")?;
        if bytes > MAX_ARENA_BYTES {
            return Err("staged buffers exceed the 128 MiB load-check limit".into());
        }
        buffers.insert(u64::from(buffer.id), start as usize..bytes as usize);
        classes.insert(u64::from(buffer.id), buffer.attributes[0]);
    }
    bytes = align_page(bytes)?;
    if bytes == 0
        || base
            .checked_add(bytes - 1)
            .is_none_or(|last| last >> 32 != APERTURE)
    {
        return Err("staged arena crosses the APU aperture".into());
    }
    for tensor in &section.tensors {
        tensor_range(tensor, &buffers)?;
    }
    let command_tensor = tensors
        .get(&section.command_key)
        .ok_or("command tensor is missing")?;
    if classes.get(&command_tensor.buffer) != Some(&5) {
        return Err("command tensor does not use the command buffer class".into());
    }
    let commands = tensor_range(command_tensor, &buffers)?;
    if commands.start % 64 != 0 {
        return Err("command address is not aligned to 64 bytes".into());
    }
    let mut initialized = Vec::<Range<usize>>::new();
    let mut copies = Vec::new();
    for blob in &section.blobs {
        let tensor = tensors
            .get(&blob.key)
            .ok_or("payload references an unknown tensor")?;
        let destination = tensor_range(tensor, &buffers)?;
        if blob.range.len() != destination.len() || data.get(blob.range.clone()).is_none() {
            return Err("payload size does not match its tensor".into());
        }
        let class = classes[&tensor.buffer];
        if class != 4 && (class != 5 || blob.key != section.command_key) {
            return Err("initial payload has an unsupported buffer class".into());
        }
        initialized.push(destination.clone());
        copies.push((blob.range.clone(), destination));
    }
    initialized.sort_by_key(|range| range.start);
    if initialized
        .windows(2)
        .any(|pair| pair[1].start < pair[0].end)
    {
        return Err("initial payloads overlap in a shared buffer".into());
    }
    for buffer in &section.buffers {
        if buffer.attributes[0] < 4 {
            continue;
        }
        let range = &buffers[&u64::from(buffer.id)];
        let mut end = range.start;
        let first = initialized.partition_point(|part| part.start < range.start);
        for part in initialized[first..]
            .iter()
            .take_while(|part| part.end <= range.end)
        {
            if part.start != end {
                return Err("constant or command buffer has uninitialized bytes".into());
            }
            end = part.end;
        }
        if end != range.end {
            return Err("constant or command buffer has no complete initial payload".into());
        }
    }
    let inputs = views(&section.inputs, &classes, &tensors, &buffers, 1)?;
    let outputs = views(&section.outputs, &classes, &tensors, &buffers, 2)?;
    if views(&graph.inputs, &classes, &tensors, &buffers, 1)? != inputs
        || views(&graph.outputs, &classes, &tensors, &buffers, 2)? != outputs
    {
        return Err("graph and section I/O views differ".into());
    }

    let mut patches = Vec::new();
    let mut offsets = std::collections::HashSet::new();
    for &(offset, field, token) in &section.relocations {
        // The runtime copies 1 << (token & 7) bytes. MDLA 1.5 addresses use four.
        if token & 7 != 2 || offset % 4 != 0 || !offsets.insert(offset) {
            return Err("unsupported relocation width, alignment or duplicate location".into());
        }
        let local = offset as usize;
        if !matches!(
            local % MDLA_COMMAND_BYTES,
            0 | 4 | 8 | 0x54 | 0xb4 | 0xd4 | 0xd8
        ) || local.checked_add(4).is_none_or(|end| end > commands.len())
        {
            return Err("relocation is outside a known MDLA address field".into());
        }
        let tensor = tensors
            .get(&(token >> 3))
            .ok_or("relocation references an unknown tensor")?;
        let buffer = &buffers[&tensor.buffer];
        let position = tensor
            .offset
            .checked_add_signed(i64::from(field as i32))
            .ok_or("signed relocation addend overflows its buffer")?;
        if position >= buffer.len() as u64 || tensor.buffer == command_tensor.buffer {
            return Err("relocation target is outside its data buffer".into());
        }
        let address = base + buffer.start as u64 + position;
        patches.push((commands.start + local, address as u32));
    }
    let mut arena = Vec::new();
    arena
        .try_reserve_exact(bytes as usize)
        .map_err(|_| "could not allocate offline staging memory")?;
    arena.resize(bytes as usize, 0);
    for (source, destination) in copies {
        arena[destination].copy_from_slice(&data[source]);
    }
    let audit = command_audit(&arena[commands.clone()]).ok_or("invalid MDLA command length")?;
    if audit.records > MAX_COMMANDS
        || audit.sequential_ids != audit.records
        || audit.interrupt_records != 1
        || !audit.last_interrupt
    {
        return Err("unsupported MDLA command identifiers or completion signalling".into());
    }
    for &(offset, value) in &patches {
        arena[offset..offset + 4].copy_from_slice(&value.to_le_bytes());
    }
    Ok(PreparedModel {
        arena,
        commands,
        inputs,
        outputs,
        relocations: patches.len(),
        relocation_offsets: patches.iter().map(|&(offset, _)| offset).collect(),
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{Blob, Buffer, Graph, Section};

    const BASE: u64 = 0x300000000;
    fn binding(id: u64) -> Vec<Binding> {
        vec![Binding {
            index: 0,
            tensors: vec![(id, 0, 0)],
        }]
    }
    fn fixture() -> (Model, Vec<u8>) {
        let mut data = vec![0x37; 16];
        data.resize(16 + MDLA_COMMAND_BYTES, 0);
        data[16 + 0x150..16 + 0x154].copy_from_slice(&1u32.to_le_bytes());
        data[16 + 0x154..16 + 0x158].copy_from_slice(&(1u32 << 24).to_le_bytes());
        let mut tensors = Vec::new();
        let buffers = [16, 16, 64, 16, MDLA_COMMAND_BYTES as u64]
            .into_iter()
            .enumerate()
            .map(|(index, bytes)| {
                let (class, memory) = match index {
                    0 => (1, 3),
                    1 => (2, 3),
                    2 => (3, 3),
                    3 => (4, 3),
                    _ => (5, 0),
                };
                tensors.push(Tensor {
                    id: (index as u64 + 1) << 8,
                    bytes: if index == 2 { 16 } else { bytes },
                    buffer: index as u64,
                    offset: if index == 2 { 8 } else { 0 },
                    metadata: [0; 3],
                    dimensions: vec![bytes as u32],
                    alternate_dimensions: vec![bytes as u32],
                    attributes: [0; 2],
                });
                Buffer {
                    id: index as u32,
                    bytes,
                    attributes: [class, memory, 1],
                }
            })
            .collect();
        let section = Section {
            kind: 201,
            flags: 0,
            flag: 1,
            buffers,
            tensors,
            relocations: vec![
                (0, 0, 0x802),
                (4, 0, 0x2002),
                (8, 0, 0x1002),
                (0x54, 0, 0x1802),
            ],
            inputs: binding(0x100),
            outputs: binding(0x200),
            command_key: 0x500,
            blobs: vec![
                Blob {
                    key: 0x400,
                    range: 0..16,
                },
                Blob {
                    key: 0x500,
                    range: 16..16 + MDLA_COMMAND_BYTES,
                },
            ],
            extensions: vec![],
        };
        (
            Model {
                header_flags: 0,
                graphs: vec![Graph {
                    sections: vec![section],
                    inputs: binding(0x100),
                    outputs: binding(0x200),
                }],
            },
            data,
        )
    }
    #[test]
    fn complete_staging_matches_independent_fixture() {
        let (model, data) = fixture();
        let original = data.clone();
        let plan = prepare(&model, &data, BASE).unwrap();
        assert_eq!(plan.commands, 0x4000..0x41c0);
        assert_eq!(plan.inputs, vec![0..16]);
        assert_eq!(plan.outputs, vec![0x1000..0x1010]);
        assert_eq!(plan.relocations, 4);
        let mut expected = vec![0u8; 0x5000];
        expected[0x3000..0x3010].fill(0x37);
        expected[0x4000..0x41c0].copy_from_slice(&original[16..]);
        for (offset, address) in [(0, 0u32), (4, 0x3000), (8, 0x1000), (0x54, 0x2008)] {
            expected[0x4000 + offset..0x4004 + offset].copy_from_slice(&address.to_le_bytes());
        }
        assert_eq!(plan.arena, expected);
        assert_eq!(data, original);
    }
    #[test]
    fn relocation_uses_allocation_base() {
        let (model, data) = fixture();
        let plan = prepare(&model, &data, BASE + 0x10000000).unwrap();
        assert_eq!(&plan.arena[0x4004..0x4008], &0x10003000u32.to_le_bytes());
    }
    #[test]
    fn signed_addends_stay_in_the_backing_buffer() {
        let (mut model, data) = fixture();
        model.graphs[0].sections[0].relocations[3].1 = (-4i32) as u32;
        let plan = prepare(&model, &data, BASE).unwrap();
        assert_eq!(&plan.arena[0x4054..0x4058], &0x2004u32.to_le_bytes());
        for addend in [(-9i32) as u32, i32::MIN as u32, 56, u32::MAX - 8] {
            model.graphs[0].sections[0].relocations[3].1 = addend;
            assert!(prepare(&model, &data, BASE).is_err());
        }
    }
    #[test]
    fn offline_aperture_and_size_limits_are_checked() {
        let (mut model, data) = fixture();
        for base in [0, BASE + 1, 0x3fffff000, u64::MAX] {
            assert!(prepare(&model, &data, base).is_err());
        }
        model.graphs[0].sections[0].buffers[2].bytes = MAX_ARENA_BYTES;
        assert!(prepare(&model, &data, BASE).is_err());
        assert!(align_page(u64::MAX).is_err());
    }
    #[test]
    fn unknown_metadata_is_rejected() {
        let (mut model, data) = fixture();
        model.header_flags = 1;
        assert!(prepare(&model, &data, BASE).is_err());
        model.header_flags = 0;
        model.graphs[0].sections[0].kind = 202;
        assert!(prepare(&model, &data, BASE).is_err());
        model.graphs[0].sections[0].kind = 201;
        model.graphs[0].sections[0].buffers[0].attributes[1] = 2;
        assert!(prepare(&model, &data, BASE).is_err());
    }
    #[test]
    fn bad_patch_width_alignment_and_duplicates_are_rejected() {
        for relocation in [
            (0, 0, 0x803),
            (1, 0, 0x802),
            (0x150, 0, 0x802),
            (448, 0, 0x802),
        ] {
            let (mut model, data) = fixture();
            model.graphs[0].sections[0].relocations[0] = relocation;
            assert!(prepare(&model, &data, BASE).is_err());
        }
        let (mut model, data) = fixture();
        model.graphs[0].sections[0].relocations.push((0, 0, 0x802));
        assert!(prepare(&model, &data, BASE).is_err());
    }
    #[test]
    fn unknown_and_command_targets_are_rejected() {
        let (mut model, data) = fixture();
        for token in [0x99902, (0x500 << 3) | 2] {
            model.graphs[0].sections[0].relocations[0].2 = token;
            assert!(prepare(&model, &data, BASE).is_err());
        }
    }
    #[test]
    fn unknown_and_mis_sized_payloads_are_rejected() {
        let (mut model, data) = fixture();
        model.graphs[0].sections[0].blobs[0].key = 0x999;
        assert!(prepare(&model, &data, BASE).is_err());
        model.graphs[0].sections[0].blobs[0].key = 0x400;
        model.graphs[0].sections[0].blobs[0].range.end = 15;
        assert!(prepare(&model, &data, BASE).is_err());
    }
    #[test]
    fn overlapping_initial_payloads_are_rejected() {
        let (mut model, data) = fixture();
        model.graphs[0].sections[0].blobs.push(Blob {
            key: 0x400,
            range: 0..16,
        });
        assert!(prepare(&model, &data, BASE).is_err());
    }
    #[test]
    fn constants_require_complete_initialization() {
        let (mut model, data) = fixture();
        model.graphs[0].sections[0].blobs.remove(0);
        assert!(prepare(&model, &data, BASE).is_err());
        let (mut model, data) = fixture();
        model.graphs[0].sections[0].buffers[3].bytes += 1;
        assert!(prepare(&model, &data, BASE).is_err());
    }
    #[test]
    fn io_views_must_resolve_and_match() {
        let (mut model, data) = fixture();
        model.graphs[0].inputs[0].tensors[0].0 = 0x999;
        assert!(prepare(&model, &data, BASE).is_err());
        let (mut model, data) = fixture();
        model.graphs[0].outputs[0].tensors[0].0 = 0x100;
        assert!(prepare(&model, &data, BASE).is_err());
        let (mut model, data) = fixture();
        model.graphs[0].sections[0].inputs[0].tensors[0].1 = 1;
        assert!(prepare(&model, &data, BASE).is_err());
    }
    #[test]
    fn invalid_ids_and_interrupt_signals_are_rejected() {
        for offset in [16 + 0x150, 16 + 0x157] {
            let (model, mut data) = fixture();
            data[offset] = 0;
            assert!(prepare(&model, &data, BASE).is_err());
        }
    }
    #[test]
    fn all_model_truncations_fail_without_panicking() {
        let (model, data) = fixture();
        for end in 0..data.len() {
            assert!(prepare(&model, &data[..end], BASE).is_err(), "length {end}");
        }
    }
}
