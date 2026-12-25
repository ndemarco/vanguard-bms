# Ghidra

- Project: vanguard-bms
- Programs: `/DSPIC33EP128GS806.bin` (disassembled and analyzed)

## Image

`drive/DSPIC33EP128GS806.hex` is the source. Ghidra reads an Intel HEX file as plain text for this
processor, so the program is a raw binary of the program flash only: hex byte addresses 0x0 to
0x2AFFF, loaded at `rom:000000` with language `dsPIC33E:LE:24:default`. The 264 bytes at
0x1001F00 to 0x1002007 are left out. Server copy: `/srv/ghidra/intake/DSPIC33EP128GS806.bin`.

`rom` addresses are program word addresses, the same as `FUN_rom_*` in `analysis/`.

## Current question

Do the findings in `analysis/` hold against this disassembly?

## Next steps

1. Check the addresses in `analysis/NOTES.md`. FUN_rom_00de28 (CAN1 init, registers at 0x480) is
   confirmed; check FUN_rom_00ecae (CAN2 init) next.
2. Trace the contactor outputs and current sensing, which are not traced yet.
