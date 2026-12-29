/* Flash at 0x08000000, stack at the top of the 128 KiB SRAM. */
MEMORY { FLASH (rx) : ORIGIN = 0x08000000, LENGTH = 512K  RAM (rwx) : ORIGIN = 0x20000000, LENGTH = 128K }
SECTIONS {
  .text : { KEEP(*(.vectors)) *(.text*) *(.rodata*) } > FLASH
  _stack_top = ORIGIN(RAM) + LENGTH(RAM);
}
