// SPDX-License-Identifier: GPL-2.0-only
// Decompile selected device-runtime functions for APU interface analysis.
// @category APU

import java.nio.file.Files;
import java.nio.file.Path;
import ghidra.app.script.GhidraScript;
import ghidra.app.decompiler.DecompInterface;
import ghidra.app.decompiler.DecompileResults;
import ghidra.program.model.address.Address;
import ghidra.program.model.listing.Function;

public class ApuInterface extends GhidraScript {
    @Override
    public void run() throws Exception {
        String[] args = getScriptArgs();
        if (args.length < 2) {
            throw new IllegalArgumentException("Expected output directory and ELF offsets");
        }
        Path output = Path.of(args[0]);
        Files.createDirectories(output);
        long base = currentProgram.getImageBase().getOffset();
        DecompInterface decompiler = new DecompInterface();
        try {
            decompiler.openProgram(currentProgram);
            for (int i = 1; i < args.length; i++) {
                long offset = Long.decode(args[i]);
                Address entry = toAddr(Math.addExact(base, offset));
                disassemble(entry);
                Function function = getFunctionAt(entry);
                if (function == null) {
                    function = createFunction(entry, "apu_" + Long.toHexString(offset));
                }
                if (function == null) {
                    throw new IllegalStateException("No function at " + entry);
                }
                DecompileResults result = decompiler.decompileFunction(function, 45, monitor);
                if (!result.decompileCompleted()) {
                    throw new IllegalStateException(result.getErrorMessage());
                }
                Files.writeString(output.resolve(Long.toHexString(offset) + ".c"),
                    result.getDecompiledFunction().getC());
                println(function.getName() + " at " + entry);
            }
        } finally {
            decompiler.dispose();
        }
    }
}
