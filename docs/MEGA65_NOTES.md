# MEGA65 programming notes

The one reference for MEGA65 machine-code work: memory, boot and KERNAL, MAP, DMA, video, audio,
input, files, maths, Ethernet, Xemu and real hardware, and the toolchain. `.claude/CLAUDE.md`
has the short list of rules; this file has the detail behind them.

Facts are marked when they are not settled:

- **[Xemu]**: seen only in Xemu, not yet confirmed on a real MEGA65.
- **[HW]**: confirmed on real hardware.
- **[?]**: uncertain, inferred, or contradicted between sources.

Book references are to the MEGA65 Compendium (Dec 2024 build) by printed page number. To grep
it, extract its text once with pypdf (`PdfReader(...).pages[i].extract_text()`) into a scratch
file with a marker per page, then search for register names such as `MIXREGSEL`, `CH0CURADDR`,
`hyppo_d81attach0` or `ETRIG`.

| Topic | Book |
|---|---|
| Memory map | Chapter 14 (14-10 to 14-12: chip RAM, attic, reserved areas) |
| Audio DMA | Appendix P, P-18 to P-23 |
| Audio mixer | Appendix V, V-23 to V-26 |
| Hypervisor (HYPPO) calls | Appendix N |
| Memory restrictions | J-5 |

---

## 1. Memory

### Physical layout (28-bit addresses)

| Range | What |
|---|---|
| `$0000000-$005FFFF` | Chip RAM, 384 KB (banks 0-5). The CPU, the DMAgic, the VIC-IV and audio DMA all reach it. |
| `$0020000-$003FFFF` | Banks 2-3: the ROM image (BASIC65, KERNAL, DOS, charsets). Write-protected; hypervisor trap `$70` toggles the protection. Free RAM once the KERNAL is gone for good. |
| `$8000000-$87FFFFF` | Attic RAM (HyperRAM), 8 MB. CPU (32-bit indirect) and DMA only: **the VIC-IV and audio DMA can't read it**. The CPU reaches it more slowly than chip RAM. |
| `$FF80000-$FF87FFF` | Colour RAM, 32 KB |
| `$FFD3000-$FFD3FFF` | VIC-IV and other I/O, as seen at `$D000` |
| `$FFD6E00` | SD card sector buffer |
| `$FFDE800` | Ethernet TX/RX buffer |
| `$FF7E000` | WOM: the character set on real hardware |

### Reserved and free chip RAM

| Range | Status |
|---|---|
| `$00002-$015FF` | KERNAL / BASIC (book). After the takeover `$0200-$15FF` (5 KB) can be the program's if every KERNAL call swaps it: copy the KERNAL's `$0200-$15FF` to attic once after the takeover, then around each call DMA the program's out and the KERNAL's in, and back after; put the KERNAL's back before returning to BASIC. `lib/kstream.asm` does it (`KS_LOWSAVE`, `kst_low_take`). Tested in Xemu: disk jobs and the return to READY with junk written over `$0300-$031F` (the KERNAL's vectors). |
| `$01600-$01EFF` | **Always free** for programs. A good base page (`$1600`) and buffers. |
| `$00600-$007FF` | **Not free**: the C65 keeps sprite shapes there. |
| `$0FF00-$0FFFF` | KERNAL (book) |
| `$10000-$11FFF` | **Reserved**: C65 DOS variables and buffers. Disk I/O overwrites it. Never load here. |
| `$12000-$1F6FF` | BASIC arrays and strings: free once BASIC isn't used. Bank-1 data usually starts at `$12000`. |
| `$1F700-$1F7FF` | Reserved (book) |
| `$1F800-$1FFFF` | First 2 KB of colour RAM (a window). A buffer that reaches it garbles the top character rows. |
| `$40000-$5FFFF` | Free after the takeover; the usual place for framebuffers and boot staging. BASIC65's bitplane graphics live here, and loading through bank 5 overwrites whatever is there (for example sprite shapes at `$5FA00`). |

- Banks 2 and 3 hold the ROM, so a program that keeps BASIC65 resident has chip banks 0, 1, 4 and 5 plus attic.
- A 320x200 FCM framebuffer is 64000 bytes and fits one bank. 640x200x8 fits in `$40000-$5F3FF`; 640x400x8 (256 KB) doesn't fit in banks 4-5.
- Real hardware doesn't clear RAM at power-on; Xemu does. Clear the base page and every uninitialised variable at boot. Test with Xemu `-initattic <8 MB random file>`.

### Colour RAM windows

Colour RAM appears three times:

- `$D800` (first 1 KB, only while I/O is banked in);
- `$1F800` (first 2 KB);
- `$FF80000` (all 32 KB).

Use `$FF80000` (32-bit pointer bytes `$00,$00,$F8,$0F`). COLPTR (`$D064-$D065`) moves where the
VIC-IV starts reading colour RAM. Push it 1-2 KB on to free `$D800`/`$1F800` as plain RAM at the
cost of that much colour RAM; the windows themselves don't move.

### Base page (zero page)

- BASIC owns `$02-$8F` while BASIC code runs. The KERNAL owns `$90-$FA` (some sources say up to `$FB`/`$FF`); `$FB-$FF` is free even with BASIC. During boot, use `$02-$8F` only.
- The KERNAL screen editor's line input (CHRIN from the keyboard) writes `$F7-$FE`. CHROUT, GETIN and file CHRIN don't.
- `TAB` moves the base page anywhere (B register). Put B back to `$00` before calling the KERNAL; the KERNAL's IRQ handler preserves a custom B.
- After a full takeover the whole page is yours.

### Example layouts that worked

- **Full takeover game:**
  - program `$2001`-`~$A000`;
  - screen RAMs at `$0800`, `$1000`;
  - sprites `$20000-$3FFFF` (ROM area, unprotected);
  - framebuffers `$40000`, `$50000` (also boot staging);
  - bank-1 data `$12000-$1F7FF`;
  - attic: sprite sheets, per-level sets, background caches.
- **KERNAL kept, ROMs banked out:**
  - base page `$1600`, line buffer `$1700`, stack `$1800-$1DFF`, file-name buffer `$1E00`;
  - code `$2001-$7DFF`;
  - overlay window `$8000-$CFFF`;
  - data `$E000-$EFFF`, code `$F000-$FEFF`.
- Lay the map out in one document and update it whenever a region moves. Guard every section with `.cerror * > $XXXX`.

---

## 2. Boot, KERNAL and loading

### Boot order (each step is where it is for a reason)

```
cld
cli                          ; pristine IRQ state for the boot LOADs
(capture $01, $D030, CHARPTR $D068-$D06B, IRQ/NMI vectors)
(short raster settle: a cold autoload races the drive)
(all KERNAL disk I/O)        ; here and nowhere else
sei
lda #65 / sta $00            ; 40 MHz
(MAP / takeover)
(re-pin CIA DDRs: $DC02 = $FF, $DC03 = 0)   ; the speed switch can disturb them
(screen mode, IRQ install)
```

Every reordering of this that has been tried broke something.

### KERNAL LOAD

- Works only in the pristine BASIC65 state: before `sei`, before the 40 MHz switch, before any MAP. 40 MHz itself is fine for LOAD/SAVE; it's the environment that breaks it.
- Call `SETBNK` (A = data bank, X = 0) before every `SETLFS`/`SETNAM`/`LOAD`/`SAVE`, or the data goes to whatever bank was set last.
- The 2-byte PRG header is part of the load: with secondary address 1 a load to `$07FE` puts the body at `$0800`. Secondary address 0 loads to X/Y and skips the header.
- Load big files to a chip-RAM staging buffer (bank 5, `$50000`) and DMA them up to attic. Files over one bank: split them at build time.
- [?] A SETBNK 5 load failed to land in bank 5 when called from a BASIC-resident runtime (not the boot state); reading the file byte by byte through the DOS data channel worked there. From the pristine boot state, staging at `$50000` works.
- Bound the retry loop for a missing file (3 attempts, then a visible error, for example a border colour). An unbounded retry hangs on hardware.
- A FILE NOT FOUND at start can look like a hang: blue screen, blinking drive LED, PC cycling in the C65 editor at `$E3xx-$EBxx`.
- About 160 KB packed takes a few seconds; 2.5 MB through the KERNAL takes a long time. `hyppo_loadfile_attic` for files on the SD card is a faster option [?, untested].

### BASIC stubs and autoboot

- `BANK 0 : SYS 8210` puts the entry at `$2012` (the template's stub).
- `AUTOBOOT.C65` on the disk starts on reset. Make it the disk's first file and a one-line BASIC program
  `10 RUN "NAME"` (the template's `tools/autoboot.py` writes it; `$8A` is RUN's token): Xemu's
  `-autoload` runs the first file, so both start the game, and the game is on the disk once instead
  of twice.
- Tokenised BASIC PRG: load address, then lines of (next-line pointer, binary line number, tokens, `$00`), ending with a `$0000` pointer. BASIC65 extended tokens are two bytes, `CE xx` / `FE xx`.
- `DLOAD` of a PRG writes bank-0 RAM from `$2001` and can load contiguously up to `$F6FF`. [?] Bytes past `$C000` in a loaded PRG don't chain-load reliably; clear `$C000-$CFFF` at start.

### Calling the KERNAL after the takeover

Needs a trampoline that rebuilds the boot environment for one call and then puts the game back:

- It runs below `$2000`, so the boot MAP doesn't unmap it. It can be kept in attic and DMAd down only while file I/O runs.
- Restore:
  - the boot MAP (MAPLO `$E300`, MAPHI `$B300`; the SYS map is MAPH `$8300` with `$E000` from `$30000`);
  - the captured `$01` and `$D030` (don't hardcode them);
  - B = 0;
  - the stack on page 1;
  - the KERNAL's IRQ/NMI vectors;
  - then `cli`.
- Mask the VIC IRQ while it runs; put the game's MAP, `$01`, `$D030`, B, stack and IRQ back afterwards.
- The KERNAL changes the VIC-IV screen and charset pointers (`$D060-$D063`, `$D068-$D06A`), and writing `$D031` resets the sprite pointer (`$D06C-$D06E`). Save and restore them around every call. A LOAD of a missing file resets CHARPTR to `$021800`.
- The data must be in bank 1+ or below `$2000`. Code that runs a CHKIN/CHRIN or CHKOUT/CHROUT loop must sit below `$8000`, because the DOS maps itself in above that.
- The C65 DOS lives in the `$8000`/`$A000`/`$C000` ROMs: if the program banked them out, bank them back in before every channel or file call.
- **[Xemu]** In-game OPEN/CHKOUT/CHROUT/CLOSE worked in Xemu without a custom MAP. On hardware the same calls from a custom MAP hang HYPPO. Test disk I/O on hardware every time.
- The DOS maps the ROM away from `$E000`, so a BRK or interrupt during disk work reads its vector from RAM at `$FFFA-$FFFF`. A program's own IRQ vector there runs in the DOS's map and never gets acknowledged: put the boot RAM values back for the call (`lib/kstream.asm`). [Xemu]
- Keep interrupts off between KERNAL calls at boot if the trampoline ends with no MAP. The KERNAL's raster IRQ stays armed, and with no MAP its vector comes from RAM, so the IRQ lands on zeros and loops through BRK. It only struck when a bigger file made the copying loop long enough, so it looked like a timing fluke. [Xemu]
- Don't clear base page `$90-$FF` at boot if the KERNAL is called later. Clearing it sends the DOS through a zero pointer, into BRKs at address 0. Clear only your own variables. [Xemu]
- `lib/kstream.asm` does block-at-a-time SEQ/PRG I/O and directories this way.

### IRQ vectors with the KERNAL running

Poking `$0314`/`$0315` crashes: the MEGA65 KERNAL's RAM vector table isn't there. Use KERNAL
`VECTOR` (`$FF8D`): SEC with X/Y = a buffer reads the table, patch the IRQ word, CLC writes it
back, and chain with `jmp (oldvec)`.

### Returning to BASIC

- Save CHARPTR (all 4 bytes, `$D068-$D06B`, including the megabyte byte) at boot. Write it back after CINT (`$FF81`): CINT's hot-register writes recompute the pointer and undo an earlier restore. A hardcoded `$02D000` works in Xemu and garbles the font on hardware, where the font is in WOM (`$FF7E000`). [HW]
- Set `$01 = $37` before CINT/IOINIT.
- A warm `JMP ($FFFC)` reloads the default palette, but it's a reset: with `AUTOBOOT.C65` on the disk, the program just starts again.
- To reach READY without a reset, return from the SYS: at entry save SP and pages 0 and 1; to leave, restore the boot MAP, `$01` and `$D030`, call IOINIT and CINT, restore CHARPTR, base page `$02-$8F` and page 1, set SP, `cli`, `rts`. `kst_to_basic` in `lib/kstream.asm` does it. [Xemu]

### Calling code in other banks from BASIC

- `JSRFAR` (`$FF6E`) can enter another bank only in the window `X.$2000-X.$7FFF`; bank-5 code must load at `$52000` or higher.
- `BLOAD "name",P($52000)` loads to a 28-bit address. `BLOAD "x",P($42000),R` loads machine code into bank 4, 2 KB past the bank start to respect BASIC's MAP.
- `SYS addr,a,x,y,z` passes registers in; `RREG A,X,Y,Z` reads them back.

---

## 3. Taking over the machine

```
sei
lda #65 / sta $00                 ; 40 MHz
lda #$47 / sta $D02F              ; VIC-IV unlock
lda #$53 / sta $D02F
lda #0 / tax / tay / taz / map / eom   ; no MAP: plain RAM
lda #$35 / sta $01                ; RAM everywhere except I/O
lda #4 / sta $D030                ; RAM palette
txs
tab                               ; base page = $00
lda #$ff / sta $DC02              ; re-pin the CIA data directions
lda #0 / sta $DC03
```

Then install your own `$FFFE` IRQ. An all-zero MAP while the KERNAL's IRQ is still live removes
its vectors: a BRK storm with PC = `$0000`. `sei` first.

`$C000-$CFFF` becomes usable RAM once the character ROM is mapped out. Until `$D030` banks the
ROMs out, CPU **reads** at `$C000-$CFFF` see the C64 KERNAL ROM shadow (`$2C000`) although writes go
to RAM (symptom: a screenful of pi characters from walking ROM `$FF` padding). One bank-out mask:
`$D030 & %11000111`. Data read before the bank-out must be below `$C000` (DMA reads RAM, so
a DMA copy of data above `$C000` at boot is fine). This bites when a
program grows: MegaNet's asset manifest (included at the end) passed `$C000`, every boot
`LOAD` then got ROM bytes for its file name and failed, and the logo silently vanished. Include
boot-time data early and `.cerror` its end against `$C000`.

**Reusing boot-only data's bytes for variables.** Data needed only once (MegaNet's 768-byte
art palette) can go last in the PRG, be DMA'd to bank 1 right after the takeover, and the
uninitialised variables placed over it with `.virtual palette_rgb` / `.dsection bss` /
`.endv`: the PRG is unchanged, and the variables cost no extra bytes. Nothing may write a
variable before the copy, and `.cerror` the variables' end, not `*`.

**A 16-colour hardware sprite from 640-wide art.** In H640 a sprite pixel is two screen
pixels, so a 16-colour sprite (16 pixels) covers 32 screen pixels. Art drawn with every
pixel doubled across becomes a sprite of every second byte, at full detail. Give the sprites
their own palette bank (`$D070` bits 2-3) and copy the pointer's colours into it, or the
sprite's colours (entries n*16+c) overwrite the screen's. Seen in Xemu (MegaNet's flying cards).

MSEdit keeps its line buffers at `$C000`, uninitialised and not in the PRG. In Xemu, KERNAL disk jobs
(open, read, write, directory, DOS commands) left `$C400-$CFFF` untouched. Not yet checked on hardware.

---

## 4. MAP

Most programs don't need MAP. DMA and 32-bit indirect addressing (`lda [ptr],z`) reach all of
memory. Use MAP for fast repeated access to a window, or for banking code.

Dan Sanderson's recommended default model:

- Leave `$00/$01` and `$D030` at their defaults and launch from BASIC with SYS, assuming the SYS MAP.
- Reach above bank 0 with DMA and 32-bit indirect addressing.
- If you need MAP, design its use early and stick to it. Prefer MAPLO, and leave `$0000-$1FFF` alone.
- If you don't need the KERNAL, ditch it and install your own interrupt handlers.

### How it works

- The 64 KB CPU space is eight 8 KB blocks. MAPLO covers `$0000-$7FFF`, MAPHI `$8000-$FFFF`. Each half has **one shared offset** and four enable bits.
- `actual address = CPU address + offset`. The offset is in 256-byte units, and it is an offset, not a destination: `$2000` with offset `$45200` is `$47200`.
- Registers: MAPLO = X:A, MAPHI = Z:Y. X/Z high nibble = block enables, low nibble = offset bits 16-19; A/Y = offset bits 8-15.

  | Enable bit | MAPLO (X) | MAPHI (Z) |
  |---|---|---|
  | 7 | `$6000-$7FFF` | `$E000-$FFFF` |
  | 6 | `$4000-$5FFF` | `$C000-$DFFF` |
  | 5 | `$2000-$3FFF` | `$A000-$BFFF` |
  | 4 | `$0000-$1FFF` | `$8000-$9FFF` |

  Example: `lda #$52 / ldx #$24 / ldy #$00 / ldz #$B3 / map / eom` maps `$2000-$3FFF` with
  offset `$45200`, and `$8000-$BFFF` plus `$E000-$FFFF` with offset `$30000`.
- MAP freezes IRQ and NMI until EOM (the I flag is untouched). Always finish with EOM, and only after the last MAP of a sequence. Never run MAP code from a block the new map removes.
- **Unmapped is not offset 0.** An unmapped block falls through to the legacy banking (`$00/$01`, `$D030`, ROMs, I/O). A block mapped with offset 0 is plain RAM, ignoring all of that: even `$0000/$0001` become RAM.
- **Beyond 1 MB:** issue MAP twice. The first MAP, with X = `$0F` / Z = `$0F`, sets the megabyte byte from A (MAPLO) / Y (MAPHI). The second MAP sets the enables and the offset. The megabyte takes effect right after the first MAP, so the running code must not disappear in between. For example, `$FF80000` to `$4000`: `lda #$FF / ldx #$0F / ldy #$FF / ldz #$0F / map / lda #$C0 / ldx #$C7 / ldy #$C0 / ldz #$17 / map / eom`.
- You can't read MAP back with an instruction: use the hypervisor `hyppo_get_mapping` or the Matrix Mode monitor. The BASIC `MONITOR` shows the CPU's mapped view; the Matrix monitor shows real memory.

### The boot map

| Range | At boot |
|---|---|
| `$0000-$1FFF` | Unmapped: bank 0 RAM |
| `$2000-$BFFF` | Mapped to ROM in bank 3 (MAPLO `$E300`, MAPHI `$B300`) |
| `$C000-$CFFF` | Unmapped, then ROM from bank 2 via `$D030` (a ROM-like mapping independent of MAP) |
| `$D000-$DFFF` | Unmapped, then I/O via `$01` |
| `$E000-$FFFF` | Mapped to the KERNAL in bank 3 |

- The KERNAL's IRQ handlers live at `$E000-$FFFF` through MAPHI. While KERNAL interrupts run, keep `$E000-$FFFF` mapped to `3.E000`.
- The SYS map is MAPH `$8300`, MAPL `$E000`: the KERNAL stays at `$E000`, and `$0000-$1FFF` and `$C000-$DFFF` are unmapped.
- Because each half shares one offset, the KERNAL can't stay mapped next to a movable `$8000` window. One alternative is a DMA swap, about 1 ms with IRQs still running: stash `$8000-$BFFF` to spare RAM, DMA the code in, `jmp ($8000,x)`, then copy it back if it holds state and restore the stash.
- The DOS maps itself in at `$8000`: DOS RAM (8 KB at `$10000`) and its ROM at `$8000 + $18000 = $20000`.

---

## 5. 45GS02 CPU and 64tass

### CPU

- `.cpu "45gs02"` at the top of every file (or `64tass --m45gs02`), or you don't get map/eom/bra/ldz/Q ops.
- **`STZ` stores the Z register, not zero.** Use `lda #0 / sta`. Code that assumes otherwise "works" while Z happens to be 0 and fails intermittently. [HW] Xemu accepted `stz $D063` while real hardware left the screen-pointer megabyte nonzero: never use STZ on VIC-IV registers. Grep for `stz` when something is subtly wrong.
- **Pulls set the flags, stores don't.** `lda src,x / plx / sta dst,x / beq done` tests X from the `plx`, not the byte just copied. A copy loop like that ran until X wrapped to 0 and wrote 256 bytes over the GUI's gadget tables (MegaNet's text-area line join). Put `cmp #0` (or the load) right before the branch.
- `inw`/`dew`/`asw` work on the base page only.
- There is no `lda abs,z`, `cpx abs,x`, `cpy abs,x` or `ldx abs,x`.
- **A difference of two labels stays a 16-bit address in 64tass.** `OVL_ATTIC + (lab - OVL_BASE)`
  wraps to a small number (with "memory location address overflow" only in some forms). Multiply
  by 1 to make it a plain number first: `OVL_ATTIC + (lab - OVL_BASE) * 1`. 64tass also writes
  computed constants to the `.lbl` file in decimal, not `$hex`; a tool reading it must take both.
- Z moves only through A (`taz` / `tza`): there is no `tyz` or `txz`. 64tass takes an unknown
  word at the start of a line as a **label**, so `tyz` silently defines a global label, ends
  the scope of the `_local` labels around it, and the error shows up as "not defined symbol
  '_loop'" a few lines away.
- 32-bit indirect: `lda [zp],z` / `sta [zp],z` with a 28-bit address in 4 base-page bytes reaches all chip RAM and attic. Set Z (`ldz #0`) before each one. Keep IRQs off if an IRQ handler might change Z [?].
- `ldx #n-1 / ... / dex / bpl` handles at most 128 bytes. Count up (`inx / cpx #n / bne`) for longer blocks.
- An `asl`/`tax` index wraps past 127 entries: use separate lo/hi tables.
- Multi-byte `adc`/`sbc`/`rol`/`ror` loops: count with `dey`/`dex`, never a compare, which changes carry.
- Never keep a loop counter in A/X/Y (or a library `tmp`) across a `jsr` you don't control: use memory or `phx`/`plx`. Make helpers preserve the caller's registers on every path, including the miss path.
- BCD decimal mode works (handy for scores).
- `bra` (2 bytes) can replace a `jmp` (3 bytes) when patching code in place.
- The CPU stack can be 16-bit and outside page 1. Put it back on page 1 for KERNAL calls.
- A 320-pixel screen needs 16-bit X everywhere. Clip tests must be true 16-bit compares: high byte first, then the low byte only when the high bytes are equal.

### Hardware maths

| What | Registers |
|---|---|
| Multiply | MULTINA `$D770` (32-bit) Ã— MULTINB `$D774` (32-bit) = `$D778` (64-bit, immediate). The multiplier and the divider share the inputs: don't interleave unrelated maths. |
| Divide | Results at `$D768-$D76F`, 32.32 fixed point: `+0..+3` is the fraction, `$D76C` (+4) the integer part. Wait while `$D70F` bit 7 is set. |
| Random | `$D7EF`. `$D7FE` bit 7 set means it's **not** ready: bound the wait. |

Code that touches the `$D7xx` registers must not run from a window mapped over I/O.

- The multiplier is **unsigned**. For a signed 32x32 product, take the unsigned one and subtract B from bits 32-63 if A < 0, and A if B < 0. For 16.16 fixed point the result is bytes `+2..+5`, so only the top 16 bits need the correction (`src/fix.asm` `fmul` in Lightsource). [Xemu, bit-exact against a Python model over a whole ray-traced image]
- The divider is unsigned and exact in Xemu: `DIVOUT` = floor(A * 2^32 / B). For 16.16, `(|a| << 16) / |b|` is bytes `+2..+5` of `|a| / |b|`. An integer square root by Newton iteration on the divider (`g' = (g + N/g) / 2` from a power of two above the root, stop when it stops falling) gives the exact floor in a few iterations. [Xemu]

The multiplier's output is live: `MULTOUT` changes as soon as an input does. To feed a product into the divider, read all its bytes into registers or temporaries first. `lda MULTOUT / sta MULTINA / lda MULTOUT+1 / sta MULTINA+1` reads the second byte from a different product.

### 64tass

- **Q-register (32-bit) instructions in 64tass 1.60:** `ldq stq adq sbq cpq anq orq eoq btq inq deq`, with zero-page, absolute and indirect forms; there is no indexed Q form. The shifts (`asl/lsr/rol/ror/asr` on Q) have no mnemonic: emit the `$42 $42` prefix and the 8-bit opcode as bytes (`.byte $42,$42,$0a` = ASLQ Q, `$4a` LSRQ, `$43` ASRQ; `$0e lo hi` = ASLQ abs). `aslq` alone assembles as a label. Q loads and arithmetic set N from bit 31; test for zero with `lda v / ora v+1 / ...` to be safe. [Xemu]
- 64tass's prefix operators `<`, `>` and `` ` `` apply to the whole expression after them:
  `` #`ADDR & $0f `` is the bank byte of `ADDR & $0f` (0), not the bank's low nibble, and
  `.cerror <ADDR != 0` tests `<(ADDR != 0)`. Write `#(ADDR >> 16) & $0f` and
  `(ADDR & $ff) != 0`. A DMA from attic then read `$FF`s from the wrong bank.
- 64tass emits the 45GS02's 16-bit relative branches by itself when a branch is out of range, and labels inside a `.macro` are local to each expansion: big unrolled macros are fine.
- A bare word on a line is a label, so a mistyped or non-existent no-operand instruction assembles without complaint and does nothing. `tzx` isn't a 45GS02 instruction (use `tza` / `tax`), and the only symptom was wrong behaviour at run time.

- Symbols are **case-insensitive by default** (`tool_fill` clashes with `TOOL_FILL`). `-C` makes them case-sensitive.
- `_local` labels are scoped between global labels: a global label in the middle of a routine breaks them. Anonymous `+`/`-` resolve to the next one and cause bugs in branchy code; prefer named labels. `--` can't be a label.
- Macro parameters need defaults to be optional: `NAME .macro a, b="", c=""`.
- `.null "a", "b"` makes one string `"ab"`.
- Data included before `* = $2001` makes the PRG load at `$0000` (`?SYNTAX ERROR`). Include generated data at the end.
- `range()`, `.for x in list`, `sin()` work; list comprehensions don't.
- `.weak` / `.endweak` gives overridable defaults. `.logical` assembles code at one run address while placing it elsewhere in the image (overlay segments).
- `-D NAME=value` sets build-time constants (test builds). A separate PRG can import another build's symbols by `.include`-ing its label file.
- To see by how much something overflows, temporarily turn the `.cerror` guard into `.warn format("...$%04x", *)`.
- The CPU name `45gs02` is case-sensitive. Source typed on the MEGA65 may come out upper-case, so pass `--m45gs02` instead of `.cpu`.

---

## 6. DMA (F018B, enhanced)

- The list is `$0B` (F018B), then options: `$80 mb` / `$81 mb` source/destination megabyte, then `$00`. Then the job: cmd, count (2), source (3), destination (3), sub-command, modulo (2). Trigger by writing the list MSB to `$D701` (and bank to `$D702`), then the LSB to `$D705`.
- Useful options:

  | Option | Effect |
  |---|---|
  | `$83 n` | Source step (whole bytes) |
  | `$85 n` | Destination step (whole bytes) |
  | `$07` + `$86 v` | Transparency on, transparent value v |

  Destination step 8 writes one FCM pixel column. Destination step 21 transposes rows into column-major 24x21 sprites.
- **The DMAgic wraps inside a 1 MB megabyte.** A copy that crosses a megabyte boundary on either side silently wraps. Split it (the library's `dma_copy_far` does).
- DMA doesn't care about the MAP state: once data is in attic, the CPU map can be anything.
- Inline DMA lists (`sta $D707` followed by the list) can't be re-run; use static lists via `$D701`/`$D705` for parameterised jobs.
- About 4 KB moves in microseconds at 40 MHz. Swapping a 20-24 KB overlay takes about 1-2 ms. A DMA fill clears a whole attic region in one job.
- Audio DMA keeps running and steals cycles during other DMA jobs.

---

## 7. Video (VIC-IV)

### General

- Unlock with `$47`, `$53` to `$D02F`. Turn hot registers off (`$D05D` bit 7) so C64-style writes (`$D011`, `$D016`, `$D018`) don't undo your layout.
- `$D012` holds raster bits 0-7; bit 8 is `$D011` bit 7. **Never copy `$D011` bit 7 back**: reading it gives the beam's bit 8, but writing it sets the raster-compare bit 8. A read-modify-write (even TSB/TRB) while the beam is below line 256 moves the IRQ to a line that doesn't exist, and it never fires again. Mask bit 7 and OR in `(>IRQ_LINE) << 7`.
- `TEXTXPOS` and the side border are in H640 units (2 per H320 pixel). A black line at the top: TEXTYPOS hardcoded while TBDRPOS differed; copy TBDRPOS into TEXTYPOS.
- `$D031` holds the column/row mode. Writing it resets the sprite pointer (`$D06C-$D06E`).
- Screen RAM pointer `$D060-$D063`, CHARPTR `$D068-$D06B`, COLPTR `$D064-$D065`.
- The VIC-IV can't fetch from attic: DMA anything shown into chip RAM.
- A 256-line display needs PAL. 60 Hz logic on 50 Hz PAL: 6 logic ticks every 5 frames.
- **[Xemu]** Xemu ignores mid-frame `TEXTXPOS` and side-border changes, so raster splits for scrolling don't work there. Bake fine scroll into the framebuffer instead.

### Palette

- `$D100`/`$D200`/`$D300` = red/green/blue for 256 entries, **nibble-swapped**: write `(v & 15) << 4 | v >> 4`. `$D030` bit 2 selects the RAM palette. `$D070` picks the banks that are edited and shown (screen, sprites, alt).
- Reserve fixed entries (UI colours, cycling logos) and quantise the art around them at build time.
- Palette-only effects (dimming, cycling, night) cost no redraw.

### Full Colour Mode (FCM) framebuffer

- CHR16 + FCLRHI (`$D054` bits 0 and 2): 16-bit char numbers, one byte per pixel, 64 bytes per char. Char number = address / 64. Glyphs above `$3FC0` need char numbers above 255, so 8-bit char code silently truncates.
- Give each cell its own char and lay chars out **column by column**: offset = `(x>>3) * rows * 64 + y*8 + (x&7)` (for 32 rows that's `(x>>3)*$800`). Row-major also works: `((y>>3)*cols + (x>>3))*64 + (y&7)*8 + (x&7)`.
- Clearing colour RAM leaves the per-char NCM bit off, so chars render as FCM.
- **A pixel of `$00` shows the background colour `$D021`, not palette entry 0** (and `$FF` shows the cell's colour-RAM colour). Showing a full-screen picture with its own palette, keep `$D021` = 0 and colour the border with `$D020` only: MegaNet set `$D021` to the picture's darkest colour and every colour-0 pixel turned that colour (seen in Xemu).
- Double-buffer by flipping `$D060-$D063` in a raster IRQ in the bottom border. The same IRQ can feed the music.
- Game-loop pattern: logic is plain sequential code that calls `frame` whenever it waits. `frame` draws into the back buffer, flips at the next vertical blank, and reads the controls.
- Sync heavy redraws to vertical blank; poll input before the wait so the blank is all drawing time.
- **Filling rectangles by DMA:** inside one 8-pixel band of rows, a cell's rows are contiguous (`rows * 8` bytes from `row*8`): one DMA fill per cell. In a row-major layout a whole band of whole cells is one block. A part cell (the rectangle's ends) is one fill per pixel column with a destination step of 8 (`$85 8`). `lib/draw640.asm` `d6_fill` took Lightsource's empty modeller redraw from 216 ms to 51 ms.
- **Measure before speeding up the pixels:** Lightsource's wireframes average 3 pixels a line, so a faster per-pixel loop gained nothing until the per-line set-up (clip tests, the address) was made cheap too. Time a run with the routine stubbed out (`rts`), then with the loop stubbed out, to see which half costs.

- **640x200, 256 colours:** FCM with H640 (`$D031` bit 7), 80 chars a row (`$D05E` = 80, LINESTEP 160), 4000-byte screen RAM and 4000 bytes of colour RAM cleared. A framebuffer is 128,000 bytes: `$40000-$5F3FF`, and a second one fits in `$20000-$3F3FF` after `rom_unprotect`. `lib/fcm640.asm` lays the cells out row by row. Xemu shows a pixel 1 wide and 2 tall; on a 4:3 PAL display it is about 1.875 times taller than wide. [Xemu]

- **A colour for every cell's foreground and background:** text modes have one background colour for the whole screen. In FCM, pixel value `$FF` draws in the cell's colour-RAM colour (book, Q-28). So render the font once per background with foreground pixels at `$FF`: the character number picks glyph and background, colour RAM picks the foreground. 256 glyphs x 8 backgrounds = 128 KB, which fills banks 4-5. Works at 80 columns (H640) in Xemu. `src/lib/tui/tui_screen.asm`.

### Software sprites and scrolling in a framebuffer

- DMA blitter: one transparent F018B job per sprite pixel column (destination step 8, colour 0 transparent). No count or multiplexing limit. Store sprites column-major with per-sprite bounding boxes, so empty columns and rows cost nothing; the boxes double as hit boxes. Mirror horizontally by reversing the column order. The hardware multiplier computes offsets.
- Restore what sprites covered from a clean background copy in attic (dirty 8-pixel columns, or a whole-scene cache with one DMA a frame).
- Pixel-exact collision (overlap of two masks inside their boxes) behaves like the C64's hardware sprite collisions. Box tests were measurably different.
- **Fine scroll baked in:** prerender the level into attic column by column. When the scroll crosses a char column, DMA 41 columns into a chip-RAM stage. Every frame, copy the stage into the back buffer with 320 one-pixel-column jobs shifted by the fine scroll. Identical in Xemu and on hardware. **[Xemu]** The throughput on hardware (51 KB stage + 320 jobs a frame) is unmeasured.
- **Cheap 2-pixel scroll:** build the back buffer as the shown buffer moved 2 px left (8 DMA jobs, one per pixel phase, step 8), then DMA 2 new pixel columns from attic. 50 fps = 100 px/s.
- **Menus:** prebuild one full screen per selection and DMA the right one into the back buffer; draw only the changing text.
- **Split screen:** in one FCM screen, rows 0-19 as the double-buffered playfield and rows 20-24 as a static HUD (DMA digit cells into it).
- Draw a playfield that overlaps UI first and the UI on top, or give them separate cells.

### Text and NCM

- Text attributes reverse, underline, blink and bold are "colours 16-31" (VIC-III).
- ROM font A has the ASCII glyphs `{ } [ ] _ | \ ~`. The C64 upper-case font is at `$29000` in the ROM image, lower case at `$29800`.
- BASIC65's default sprite pointer table is at screen + `$7F8`.
- NCM (16 colours per char, 16 px wide chars): coarse and fine scroll work. Circles in 640-wide modes aren't aspect-corrected (the book).

### RRB (raster rewrite buffer) soft sprites

- 40-column screen with CHR16 + FCLRLO + FCLRHI (`$D054`). Each cell is 2 screen bytes + 2 colour bytes.
- Each row: the background cells, then overlay cells. Each soft-sprite row is `GOTOX x` (with the transparent-overlay flag) followed by its tiles. End every row with `GOTOX right edge` plus a blank tile.
- The visible 2 KB colour window limits a row to 80 bytes (6 sprite rows plus the terminator in a 40-column layout).
- Restore each row before appending overlays every frame.

### Hardware sprites

- Coordinates are VIC sprite coordinates: in H320, the top-left visible pixel is X = 24, Y = 50. X low bytes `$D000+2n`, Y `$D001+2n`; the 9th X bit in `$D010`, more MSBs in `$D05F`/`$D077`/`$D078` (read-modify-write to keep other sprites' bits).
- **In H320, real hardware shows sprites 16 px further left than Xemu.** Detect real hardware with `$D60F` bit 5 and correct for it. **In H640 (`$D031` bit 7) they agree: don't correct.** Lightsource's 640-wide GUI applied the +16 and the pointer sat 16 px right of the clicks on hardware, so it couldn't reach the left edge. `lib/hwsprite.asm` `hws_place` skips the correction at H640.
- 16-bit sprite pointers: `$D06E` bit 7 (so `$80`) enables; the table base is `$D06C/$D06D`; each entry = data address / 64 (64-byte aligned).
- `$D01B` priority: bit clear = in front of the characters. `$D01D` X-expand. A 24-px sprite shows 16 px by leaving the third byte 0.
- `$D06B` is the 16-colour sprite enable (despite some code calling it a charset register). 16-colour sprites are 16 px wide, 8 bytes a row, high nibble = left pixel. The transparent nibble is `$D027+n`, so set it to 0. Colour c of sprite n is entry n*16+c of the sprite palette bank (`$D070` bits 2-3). After the takeover the screen used bank 3 (`$D070` = `$FF`), so bank 1 is free for sprites.
- Tall sprites: `$D055` enables, `$D056` is the one shared height.
- Two 16-colour sprites side by side make a 32x32 overlay (512 bytes a frame, 15 colours each). Four of them use all 8 sprites and cost no framebuffer drawing.

---

## 8. Audio

### Audio DMA

- Four channels at `$D720`, `$D730`, `$D740`, `$D750` (16 bytes each). Write `$80` to `$D711` (AUDEN) first. Other `$D711` bits: 4 NOMIX (bypass the mixer, full volume, other sources muted), 5 block writes, 6/2-0 debug.
- Per channel (offsets from the base):

  | Offset | What |
  |---|---|
  | +0 | Control |
  | +1..+3 | BADDR (loop start, 24-bit) |
  | +4..+6 | FREQ (24-bit) |
  | +7..+8 | TADDR (end, **16 bits compared**) |
  | +9 | Volume (own side) |
  | +A..+C | CURADDR (start / current, 24-bit) |
  | +D..+F | Timing counter |

- Control bits:
  - 7: enable;
  - 6: loop;
  - 5: **1 = unsigned, 0 = signed** [HW];
  - 4: built-in sine;
  - 3: stopped (set by the hardware at the end);
  - 1-0: width (`11` 16-bit, `10` 8-bit, `01` high nibble, `00` low nibble).

  So `$E2` = unsigned looping 8-bit, `$A2` unsigned one-shot, `$C2` signed looping, `$82` signed one-shot. Silence is `$00` for signed data and `$80` for unsigned.
- Write the start to CURADDR and BADDR, the end to TADDR, the rate, the volumes, and the control byte **last**.
- FREQ = rate Ã— 2^24 / 40.5 MHz:

  | Rate | FREQ |
  |---|---|
  | 8000 Hz | `$000CF2` |
  | 10947 Hz | 4535 |
  | 11025 Hz | `$0011D7` |
  | 20417 Hz | `$00210A` |
  | 22050 Hz | `$0023AE` |
  | 40834 Hz | `$004214` |
  | 44100 Hz | `$00475D` |

  Rate and volume can change while a sample plays.
- Channels 0-1 feed the left output, 2-3 the right. `$D71C-$D71F` set each channel's volume on the opposite side (panning). `$D712` bit 0: saturate instead of wrapping when summing.
- **Chip RAM only** (24-bit addresses). Only the low 16 bits of the end are compared, so a sample is at most 64 KB. The ROM area `$20000-$3FFFF`, unprotected with trap `$70` once the KERNAL is gone, is a good place for samples.
- **The CPU must run at 40 MHz and execute memory reads in its wait loops.** Audio DMA uses the wait state of memory-operand reads; `loop: jmp loop` starves it. Put an `lda abs` in idle loops.
- The C64 trick of writing 4-bit samples to `$D418` depends on ~1 MHz timing and plays 40Ã— too fast at 40 MHz. Use audio DMA.
- The book says audio DMA can't raise interrupts, although IRQ registers exist at `$D713-$D717` [?]: poll.

### Streaming long audio

- Keep the data in attic. Loop a chip-RAM ring buffer (for example 8-16 KB, loop mode with top = ring size) and refill it every frame from attic. Use CURADDR (`$D72A/$D72B`) as the read position. It updates live, but read it hi/lo/hi until stable (the book says it isn't latched). The writer stops when it would reach the read position, which throttles it to real time. A 16 KB prebuffer at ~40.8 kHz gives 0.4 s of cushion.
- Packed audio: 4-bit samples or nibble-packed patterns can be expanded into the ring by the frame IRQ.
- **Stopping a looping channel [HW]:** clearing the enable bit and clearing `$D711` both failed to stop it on hardware. Instead, wait until the read position is within 32 samples of the write position, set TADDR to the write offset, and rewrite the control byte without the loop bit; the hardware stops at TADDR and sets bit 3. Compute the gap as signed (write - read), not masked by the ring size, or it misfires at the wrap. Or play the remaining data as one-shot segments.
- About 50 s of 11 kHz 8-bit mono fits on a D81 beside a few 320x200 pictures.

### Mixer

- Write `$80` to `$D711`, then set coefficients through `$D6F4` (select) / `$D6F5` (data). Wait at least 32 cycles between selects, or a write is lost.
- 128 coefficients of 16 bits, LSB first. Register = `output*32 + source*2`.
  - **Sources:** digital audio L/R = sources 8 and 9 (the DMA channels while AUDEN is on, else `$D6F8-$D6FB`); source `$F` is each output's master volume.
  - **Outputs:** 0/1 speakers (HDMI), 6/7 headphones; 2-5 are MEGAphone only.
- Values that work: `$10,$11,$12,$13,$30,$31,$32,$33,$D0,$D1,$F2,$F3` â† `$FF,$BF,$FF,$3F,$FF,$3F,$FF,$BF,$FF,$BF,$FF,$BF`. Master volumes: `$1E/$1F`, `$3E/$3F`, `$DE/$DF`, `$FE/$FF`.
- The boot defaults for the digital inputs aren't documented. Set them, or use NOMIX (`$90` to `$D711`, which mutes SID). [?] NOMIX may be silent on some cores.

### SID

- SID registers are write-only (peeks read `$FF`).
- Frequency tables must be computed for the PAL clock.
- **Which SIDs are where** (book, I/O map and appendix V): `$D400` and `$D420` are the **right** SIDs, `$D440` and `$D460` the **left** ones (mirrored again at `$D480`-`$D4FF`). The mixer has one source for each pair: source 0 = left SIDs, source 1 = right SIDs. So mirroring SID 1 to SID 2 doesn't give stereo by itself: both are right SIDs. Route the pair to both outputs in the mixer instead (registers `0*32+2`, `1*32+2`, `6*32+2`, `7*32+2` for the right pair), or mirror a right SID to a left one.
- **Two things at once:** keep music on one pair and sound effects on the other (MegaNet: a C64 tune on the right SIDs, its own sounds on the left), then each can be paused or muted on its own: a source's coefficients at 0 mute that pair without touching its registers, so a paused tune carries on exactly where it stopped.
- **Running a C64 SID tune (PSID) on the 45GS02:** give it its own memory with MAP (MegaNet's `client-src/sidplay.asm`: tune `$0000`-`$7FFF` -> `$52000`, `$8000`-`$BFFF` and `$E000`-`$FFFF` -> `$48000`/`$4E000`; block 6 unmapped so the I/O and a call routine at `$CFxx` stay put), set `$01 = $35` before every call as a PSID player does, and put the CIA interrupt masks back after. The 6502's undocumented opcodes are other instructions on the 45GS02 (`$5C` is MAP, `$03` SEE), so check tunes first: `server-src/meganet/sidcheck.py` runs one in a legal-opcodes 6502 and refuses anything else. `JMP ($xxFF)` differs too: the 65CE02 doesn't wrap within the page.

---

## 9. Input

- The CIA reverses the ports: `$DC00` = port 2, `$DC01` = port 1. Bits (active low): 0 up, 1 down, 2 left, 3 right, 4 fire.
- The keyboard matrix needs `$DC02 = $FF`, `$DC03 = 0` after the 40 MHz switch, or it returns the last row written.
- `$D610` is the hardware key queue (ASCII-like): 0 = empty; skip `$FF`; write anything to dequeue. It gives `{ } [ ] _ | \ ~` as printed. Function keys are `$F1/$F3/$F5/$F7` (not C64 PETSCII `$85-$88`).
- `$D619` injects a PETSCII key (automation from tests or BASIC) [Xemu].
- `$D611` is the modifiers held now: bit 0 right shift, 1 left shift, 2 CTRL, 3 MEGA, 4 ALT, 5 NO SCROLL, 6 CAPS LOCK. `$D60A` bits 0-6 are the same for the event at the top of the queue. (Book, appendix F.)
- The CTRL combinations collide with other keys in `$D610`: CTRL+C = RUN/STOP `$03`, CTRL+S = HOME `$13`, CTRL+T = DEL `$14`, CTRL+Q = cursor down `$11`, CTRL+I = TAB `$09`. Tell them apart with the modifiers.
- CTRL+cursor right and down send `$9D` and `$91`, the same as cursor left and up.
- The cursor left and up keys are cursor right and down with a shift applied: the right shift on the MEGA65 (book), but the **left** shift in Xemu. So don't work out which key it was from the shift bits. `$D60F` bit 0 = left key down, bit 1 = up key down, in both. On `$9D`/`$91`: with that bit, it is the left or up key; without it, SHIFT or CTRL + right or down. In Xemu SHIFT+up with the left shift shows only the one shift, so it can't be told from plain up (the right shift works).
- To test key mapping in Xemu with real keys, post WM_KEYDOWN/WM_KEYUP to its SDL window (`private/tools/edit_keyprobe.py`): no focus needed. A test queue that injects the codes you expect only tests your expectations.
- MEGA+letter sends `$C0 | letter` (`$C1`-`$DA`), which makes clean shortcuts. ALT+letter is a Latin-1 table with gaps: ALT+F sends nothing, so an ALT+letter menu scheme can't work from the queue. Detect ALT tapped alone with `$D611` instead.
- Mouse (1351): pots at `$D620/$D621` (port 1) and `$D622/$D623` (port 2). Re-read until two samples agree, but cap the retries and fall back to the last sample, or the loop can spin forever inside `sei`.
- **Xemu puts the 1351's buttons on its joystick-emulation port** (port 2 unless toggled), not on the mouse's port: the pointer moves but a port-1-only button read never sees a click. `lib/mouse.asm` reads the buttons on both ports (`MOUSE_BUTTONS_BOTH`). Source: Xemu `c64_get_joy_state()`. Headless tests that poke click flags don't catch this.
- Printing `$0E` switches the KERNAL screen to upper/lower case.

---

## 10. Files, disks and the DOS

### Disk images and file names

- c1541 stores lower-case ASCII names as PETSCII `$41-$5A` (shown upper case) and upper-case ASCII as shifted `$C1-$DA`. DOS matches bytes exactly. So write files with **lower-case** names in c1541, and name them in the program with **upper-case** bytes (`$41-$5A`; 64tass `.text "NAME"` with the default or `none` encoding).
- Put all D81s of a multi-disk game in the same SD-card directory. Mount another D81 from the program:
  1. Copy the name to a page-aligned buffer below `$7E00` (`$1E00` works).
  2. Call `HYPPO_SETNAME` (`$2E` â†’ `$D640`, then `CLV`).
  3. Call `$40` (d81attach0). Carry is set on success.

  Fall back to "insert disk N (freezer), press RETURN".
- Hypervisor trap `$70` toggles the ROM write protection on `$20000-$3FFFF`; test before and after.

### SD card files through HYPPO (`client-src/storage.asm`)

- **Xemu's default config fakes these calls.** `mega65-default.cfg` has `hdosvirt = true`:
  Xemu then answers HYPPO's file calls (`opendir`, `readdir`, `readfile`...) itself, from its
  `hdos/` folder on the PC, and never touches the SD card image. To test against the real
  HYPPO and a card, start Xemu with `-skipconfigfile` (it must be the first option) and
  `-sdimg card.img`. `private/tools/fat32img.py` makes a small FAT32 card image, puts files
  on it, lists it and checks it (both FATs equal, chains, lost clusters, FSInfo). Xemu warns
  that the card has no Xemu signature and carries on. [Xemu]
- **The end of a file (the real HYPPO):** after the last sector, `readfile` answered carry
  clear with A = 0 (the book says A = `$FF`, or carry set with no bytes; Xemu's imitation
  did those). Read the size from the directory entry and stop there. [Xemu, real HYPPO]

- **Listing a folder:** `cdrootdir` (`$3C`, X = `getdefaultdrive` `$02`), then per folder
  `opendir` (`$12`), `readdir` (`$14`, X = descriptor, Y = a page below `$7E00`) until the
  wanted entry, `chdir` (`$0C`) while the folder is still open, then `closedir` (`$16`). The
  entry has the long name (asciiz) at `+$00`, the 8.3 name (space-padded, no dot) at `+$41`,
  the size at `+$52` and the attributes at `+$56` (bit 4 folder, bit 3 volume label). The
  long name's length is at `+$40`: end the string there rather than trusting the zero.
  [Compendium, Appendix N]
  Matching on the 8.3 name finds files whatever case their long name is in; `findfile` only
  finds upper-case long names. [Xemu]
- **Reading a file:** `readdir` to it, `openfile` (`$18`), then `readfile` (`$1A`) a sector at a
  time (Y:X bytes). The last sector comes whole, so stop at the directory entry's size: a
  D64 (174,848 bytes) ends half-way through its last sector, and counting what `readfile`
  gave makes it 175,104. **Keep the folder's descriptor open until the file is read:** closing it
  right after `openfile` leaves no current file, and `readfile` fails with `$89`. [Xemu's
  hdosvirt imitation; with the real HYPPO the same code (folder kept open) works too]
- **The sector buffer at `$FFD6E00` is two buffers.** `$D689` bit 7 (BUFSEL) picks which one
  that address shows: 0 (as it was after `readfile`) the floppy controller's, 1 the SD card's.
  Set it for the DMA copy out of the buffer, and put it back. With it clear, every "sector"
  read the same 512 bytes. [Xemu's hdosvirt imitation; set it with the real HYPPO too]
- HYPPO can't write files: `mkfile`, `writefile`, `rmfile`, `rename`, `seekfile` and `mkdir`
  are all documented as not implemented. Writing needs raw sector writes and your own FAT32
  code: `client-src/sdwrite.asm` (new files only; a contiguous run of clusters, so HYPPO can
  mount an image; both FATs; the 8.3 entry; FSInfo's free count marked unknown; every
  metadata sector read back and compared). The folder's first cluster comes from the
  `readdir` entry walked through (`+$4E`).
- **Raw sectors:** the sector number in `$D681-$D684`, then `$D680`: `$02` reads into the
  buffer; `$57` (the write gate) followed at once by `$03` writes it. Wait while `$D680` bits
  0-1 are set; bit 6 is an error. The buffer is `$FFD6E00` with BUFSEL set. A D81 written
  this way in Xemu was byte-identical, and HYPPO listed it straight away in the same
  session (no stale directory). [Xemu, real HYPPO]
- **Before writing a FAT32 card yourself, check the boot sector:** FATSz16 (offset 22) is 0
  on FAT32; ExtFlags (offset 40) bit 7 set means the FATs aren't mirrored and only the one
  in bits 0-3 is live (free clusters read from FAT 1 would then be wrong); the FAT has room
  for every cluster (128 entries a sector); and the root and every chain's clusters are
  below the last cluster. `client-src/sdwrite.asm` refuses the card otherwise. Allow the
  card a couple of seconds' busy time on a write: SDXC cards can take half a second.

### Reading and writing files

- SEQ names: `name,s,r` read, `@0:name,s,w` write (replace), `name,s,a` append. `,P,W` writes a PRG. KERNAL SAVE replaces a file with the `@:` prefix.
- Status comes from channel 15: 62 = file not found, 26 = write protect on.
- **Closing the command channel closes every file on the unit.** Check DS only while no data file is open.
- `S0:name` scratches (reply `01, FILES SCRATCHED,nn`; nn = 0 means no such file). `R0:new=old` renames. Load `$` for the directory and pick out the quoted names.
- An open file can't be scratched (the drive says no such file). A file being written is only complete once closed.
- Safe save: write a temporary file, and only when it's complete scratch the target and rename the temporary file. (Scratching the target first, as this used to say, loses it if the write fails.)
- Does a file exist? Rename it to its own name, `R0:NAME=NAME`: it changes nothing and needs no file type. The reply is `00,OK` if it's there and 62 if not. (CBM DOS generally might say 63 FILE EXISTS, so accept either.) [Xemu]
- A write that fails, such as `72,DISK FULL`, leaves an unclosed "splat" file (`*SEQ`) even after CLOSE. The DOS won't scratch it, and creating that name again then fails with 63. `V0:` (validate) removes it. In a test with a full D81 the block map and other files stayed correct. [Xemu]
- **Subdirectories come in two kinds.** The MEGA65's own drives (CBDOS: the internal floppy and D81 images) list them as type `CBM`: `/0:NAME` enters (reply `02,SELECTED PARTITION`), `/` goes to the root, and there's no command for one level up. `CD:NAME` is `30,SYNTAX ERROR` there. Tested in Xemu, on a D81 made with BASIC's `MKDIR`, which also shows BASIC's `CHDIR` isn't simply `CD:`. CMD native partitions and sd2iec list them as `DIR` (filetype 6): `CD:NAME` enters and `CD` + left arrow (`$5F`) goes up (CMD HD manual, section 9). sd2iec also takes `CD:_`. [DIR side not tested]
- **Is a drive there?** LISTEN + SECOND with `$FF`, check status bit 7, UNLISTEN, opening nothing (Todd Elliott, "Providing Multiple Drive Support via Machine Language"). Worth doing first: if CHKIN fails, CHRIN reads the keyboard and waits forever. The same article identifies drives with `M-R` of ROM addresses.
- Internal floppy and managed D81s can be unit 8 or 10, and the second managed drive 9 or 11 (book, chapter 6), so a unit number doesn't say what kind of drive it is.
- Refuse `* ? , : =` and quotes in names: the DOS reads them as patterns or commands.
- **Room under the KERNAL:** with `$01 = $35`, bank 0's `$E000-$FFF9` is RAM the program can
  use while it calls the KERNAL through a trampoline (the KERNAL runs with its ROM mapped
  there and leaves the RAM alone). MegaNet keeps its frame buffers (`$E000-$EAFF`) and the
  GUI's gadget texts (`$EB00-$FEFF`, `GUI_TBUF`) there: about 8 KB out of the program. [Xemu]
- **A framebuffer in the ROM area breaks every disk call.** The DOS (`$20000`), the interface
  ROM (`$2C000`), BASIC and the KERNAL (`$3E000`) live in `$20000-$3FFFF`. A program that
  unprotects it and draws there (MegaNet's 640x200 FCM screen) must put the ROM image back
  (saved to attic at boot) before any KERNAL disk call, and its framebuffer afterwards:
  `client-src/exit.asm` `disk_begin` / `disk_end`, about 384 KB of DMA with the display
  blanked. Without it the first call to the drive (even the status channel or a LISTEN)
  spins in the `$C000` ROM area for ever. [Xemu]
- Block I/O: move up to 255 bytes with the whole CHKIN/CHRIN loop inside one KERNAL session, and close as soon as EOF arrives with an empty buffer. A recipe that worked: lfn 4, device 8, secondary 4, CHRIN into a page buffer, no zero-page pointer live across KERNAL calls, then copy each 256-byte chunk far.

---

## 11. Overlays

- **The library has one scheme ready:** `lib/overlay.asm` (from Lightsource), with `OVERLAYS=` in `build.bat`, `private/tools/ovl_check.py` and the test `private/examples/ovldemo.asm`. It's one assembly with a section per overlay (`--output-section`, then `tools/cut.py`), all overlays in attic from boot, one window, `ovl_load`, and `#FAR` calls between overlays that keep both sides' variables. See `src/lib/README.md`, "Overlays". The notes below cover that scheme and the older ones it came from.
- Load every overlay PRG once at boot (staged in bank 5, header skipped), DMA it into an attic slot, and keep a "ready" flag per overlay so the caller can degrade gracefully if one was missing.
- To call one, DMA its slot into a fixed window and `JMP` (not `JSR`) to the window base; the overlay's `RTS` returns to the caller's caller.
- Two window classes work well:
  - **modal**: loaded per call, forgotten after RTS;
  - **mode**: stays loaded for a whole session, with a fixed `jmp` entry table at its base. Resident code calls only those offsets.
- Keep all changing state resident. The window is overwritten on every swap, so a swap is one inbound DMA. If a swapped tail must keep state, write it back only while one of its routines is mid-call.
- Each overlay is its own PRG: `.cpu "45gs02"`, `.include` the resident label file, `* = window`. Rebuild every overlay after the resident code changes. End each with a `.cerror` size guard.
- IRQ-resident code (sound engines) can't be swapped out while hooked.
- Re-DMAing a 4 KB overlay per keystroke is cheap. One-time init code can live in an overlay.
- [?] An attic mirror path (`$801xxxx`) written back with enhanced DMA corrupted memory once; a CPU copy loop worked.
- **Two overlays that call each other** (Lightsource's modeller, overlays 4 and 6): a resident `ovl_far` reads its target from the bytes after the `jsr` (`jsr ovl_far / .byte overlay / .word routine`, a `FAR` macro), pushes the caller's overlay number, swaps, calls, swaps back and returns past the bytes. The swap writes the window back to its attic slot before it copies the other in, so both keep their variables and calls can nest (4 -> 6 -> 4 -> 6 works). Keep A, X, Y and the flags going through both ways, and use fixed DMA lists, not the base-page pointers a copy routine uses, so the callee's arguments survive. Don't write back after disk work that may have used the window: reload fresh from attic. A swap is two 20 KB DMA copies, which didn't show in a redraw's timing.
- With one assembly (shared labels), data both overlays use has to be resident, and a script that lists identifiers in one overlay's files naming labels defined in the other's (Lightsource's `private/tools/ovl_check.py`) catches what the assembler can't; the template's `private/tools/ovl_check.py` reads the layout from `main.asm` and checks every pair of overlays. Resident routines the second overlay calls mustn't use the first's labels either (`ovl_check.py --resident` lists those references to read by hand).
- **One overlay alone saves nothing:** the window is as big as the overlay. The saving is every
  overlay but the biggest, so group rarely-used code that never runs at the same time
  (MegaNet: the File Library's disk work, 5.7 KB, and the Art Gallery's, 2.1 KB, share one
  window). Code that reads another module's variables directly has to share its overlay.
- **Per-frame calls into an overlay:** keep the flag that says "anything to do" resident and
  test it before the `#FAR`, so an idle frame costs nothing (each `#FAR` from the resident part
  is two window-sized DMA copies; about 0.3 ms for 6 KB, fine per message or per frame).
- **Pointers the resident part keeps** (a GUI hook, a callback) must point at resident `#FAR`
  stubs, never into the overlay: the hook runs when another overlay, or none, is in the window.
- **A test harness peeking an overlay's variable** by its label reads whatever is in the window.
  Every `#FAR` writes the overlay back, so its attic copy is current between calls: give the
  harness `at_name = OVL_ATTIC + n * $10000 + (name - OVL_BASE) * 1` aliases.
- **An overlay's variables don't survive a plain reload.** When resident code loads another overlay and then reloads the caller's fresh from attic (no write-back), every variable the caller changed since its image was last stored is back to its old value. Keep anything needed across such a call resident.
- **`ldq` loads X and Y too** (Q is A, X, Y, Z), so a `#MOVQ`-style macro between setting an index register and using it destroys it: set X and Y after the Q moves.
- **Text past the window's end:** an overlay's file can go on past the window (`.fill OVL_END - *` then the data, or a `.section` in the source collected there by `.dsection`). `ovl_load` copies only the window, so the rest stays in attic, and the overlay DMAs the piece it needs into a small buffer. Lightsource's modeller help lines and parser error messages (about 1.2 KB) live this way; keep the pointer table in the window, pointing at the logical addresses past `OVL_END`, and subtract `OVL_BASE` for the attic offset.

---

## 12. Clocks

- RTC at `$FFD7110`: all BCD, except **[Xemu]** Xemu returns the month in binary. Hour byte: bit 7 = 24-hour mode, otherwise bit 5 = PM. It keeps local time with no time zone.
- CIA 1 time-of-day works as a monotonic 0.1 s timer: read hours first (latches) and tenths last (unlatches). It's a 12-hour clock with a PM bit. C65 `RDTIM` returns the TOD in BCD h/m/s, not a C64 jiffy count.
- `$D7FA` counts frames.

---

## 13. Ethernet

| Register | Use |
|---|---|
| `$D6E0` | CTRL1. Reset: write `$00`, wait 100 ms, write `$03`, wait 100 ms. Bit 7 = TX ready. |
| `$D6E1` | CTRL2. Pulse the TX state machine reset with `$03`, `$00`. Bit 5 = a frame is waiting. RX rotate (next frame): `$01` then `$03`. |
| `$D6E2/$D6E3` | TX length LSB/MSB |
| `$D6E4` | Command: `$01` = transmit |
| `$D6E5` | CTRL3: bit 0 NOPROM (1 = not promiscuous), bit 4 broadcast (keep on for ARP), bit 5 multicast, bits 2-3 TX phase, bits 6-7 RX phase delay [?] |
| `$D6E9` | MAC address |
| `$FFDE800` | TX/RX buffer |

- Transmit: wait for `$D6E0` bit 7, write the length, make sure `$D6E0` = `$03`, write `$01` to `$D6E4`.
- Receive buffer: +0 = length LSB; +1 bits 0-3 = length MSB, bit 4 multicast, bit 5 broadcast, bit 6 unicast to us, bit 7 CRC error. The frame starts at `$FFDE802`.
- **Rotate first, then read** (weather65). When RXQ (`$D6E1` bit 5) is set, write `$01` then `$03` to `$D6E1`, and only then read the frame. The CPU sees the last buffer until the rotate. Reading first shows no error: each frame is simply handled when the next one arrives, which looks like a very slow network. weather65's copy of mega-ip has this fix in `ETH_RCV`.

**Using mega-ip after a takeover** (weather65 `src/net.asm`) [HW]:
- **Calling it:** the library normally runs from BASIC through KERNAL JSRFAR, but it needs nothing from the KERNAL, only bank 4 at `$2000-$7FFF`.
  - Load `eth.bin` to `$42000`.
  - Call it through a trampoline below `$2000` (weather65 uses `$1900`) that does `A=$00, X=$E4, Y=0, Z=0, MAP, EOM`, calls the routine and undoes the MAP.
  - Interrupts stay off while the program is mapped away.
  - Registers pass straight through.
  - It worked on real hardware: DHCP, ARP, DNS, TCP and HTTP.
- **Memory:** the receive ring and the out-of-order buffer take `$50000-$515FF`. That collides with `video_fcm`'s default framebuffers and with a 640x200 buffer at `$40000`. `$20000-$3FFFF` is free once `rom_unprotect` has run; MegaNet's 640x200 framebuffer is there.
- **Pace the polling at several polls a frame.** `ARP_RETRY_TICK` and `ARP_CACHE_PURGE` count polls, so a flat-out loop at 40 MHz gives up on ARP within milliseconds. DNS, TCP and connect timers watch for the raster wrapping, so one poll a frame at a fixed line may never tick them. weather65's `net_pace` waits for `$D012 & $C0` to change: about 5 polls a frame.
- **Zero window:** some servers send `Win=0` in their SYN-ACK. mega-ip doesn't read the peer's window, so wait about 200 ms before sending to such a host.
- **Limits:**
  - one TCP connection, stop-and-wait (one segment of at most 235 bytes in flight);
  - it advertises at most 1 KB and sends no MSS option;
  - no TLS;
  - `ETH_TCP_SEND_BYTE` queues up to 255 bytes: when it returns 0, poll and try again.
- **Xemu (Windows) has no network:** its ethertap backend is Linux-only (Xemu wiki, "Xemu Mega65 ethertap"). Test networked code with a replay or mock transport in Xemu (weather65 `-D MOCK_NET=1`) and on hardware.

---

## 14. Xemu, real hardware and testing

### Where Xemu and hardware differ

- **Disk I/O:** KERNAL I/O from a custom MAP works in Xemu and hangs HYPPO on hardware. Test disk I/O on hardware.
- **Timing:** IRQ races on cold autoload and some CIA edge cases differ.
- **Sprite X:** about 16 px in H320, none in H640; see `$D60F` bit 5.
- **CHARPTR at boot**, and the font in WOM on hardware.
- **STZ on VIC-IV registers.**
- **RAM at power-on:** random on hardware, zero in Xemu.
- **Mid-frame TEXTXPOS changes:** Xemu ignores them.
- **Writes to unmapped addresses:** Xemu logs "Unhandled memory write" with the address and PC; hardware silently loses them.

When something works in Xemu and not on hardware, suspect the environment (MAP, `$01`, `$D030`, IRQ state, hardcoded boot values) before the logic. Save and restore boot state rather than hardcoding it.

### Xemu tools

- Headless run: `-headless -sleepless -besure -uartmon :4510 -screenshot shot.png`. Look at the screenshot: screen RAM can be right while the display is garbage.
- Other options:
  - `-8 disk.d81 -autoload`;
  - `-hdosvirt -hdosdir <dir>` (HYPPO calls find files in `<dir>`);
  - `-prg file` (racy with `-prgexit` while a D81 is mounted);
  - `-importbas file.txt` (types and RUNs a BASIC program);
  - `-dumpscreen f`, `-dumpmem f` (all 384 KB of chip RAM; bank 1 at file offset `$10000`);
  - `-initattic f`;
  - `XEMU_LOG=file`.

  `-silent` isn't an option. Close Xemu gracefully (with `-besure`) rather than killing it, so the exit dumps get written.
- Xemu sometimes stalls at the boot banner: retry up to three times.
- uartmon:
  - `m <28-bit addr>` reads (`m ffd3060` for VIC-IV, `m 8000000` for attic); `r` shows PC and MAP live.
  - The C65 KERNAL image is at `$3E000`.
  - `b` breakpoints didn't stop the CPU, but `t1`/`t` single-stepping from a hold point did.
- `private/tools/xemu_run.py` takes poke bytes and `label+offset` offsets in **bare hex**: `poke:dbg_keys=73,0d`, `peek:buf+40:8` (offset `$40`). `0x73` and `+64` don't mean what they look like. A peek's byte count is decimal (`peek:x:60`). PowerShell's `>` writes the output as UTF-16, so read a redirected log with that encoding. When re-injecting keys through `dbg_keys`, set `dbg_klen` to 0 first, or the old keys play again while the new bytes are written.
- Each poke or peek over the monitor takes about 0.3 s, which is many frames. Give the program a frame-timed input script (pairs of joystick bits and frame counts played into a `dbg_joy` byte) instead of timing pokes. In sleepless mode, idle timers run out within seconds; use real-time mode to catch timed animations.
- Expose `dbg_*` bytes and state bytes to poke and peek. Count the frames actually drawn as well as the frame counter. A per-tick trace buffer (x/y/state per logic tick) helps compare against expected motion. A program can also copy its text output to attic for the harness to read.
- Measure the frame rate in real-time mode by reading a frame counter twice, a few seconds apart.
- **Testing maths-heavy code:** write a bit-exact Python model of the integer arithmetic (the same truncations in the same order), then compare a whole screen at once. Boot headless, poll a `done` byte over uartmon, exit with `-dumpmem f`, and compare the framebuffer bytes in the dump with the model. Lightsource's `private/tools/rt_test.py` does this for 128,000 pixels in seconds, and the model doubles as the spec. Peeks are too slow for bulk data.
- **Profiling:** sample the PC with the uartmon `r` command while the program runs and map each address to the nearest label (`private/tools/pc_prof.py` reads the `.lst`, so it names overlay code correctly; `--ovl K` picks the overlay, `--callers` adds who called; send `r` raw and read until the register line, about 5 ms a sample instead of 0.3 s). Trust timings over samples:
  - **In sleepless mode the samples follow host time, not emulated time.** A DMA costs Xemu far more host time than emulated time, so code right after a DMA trigger showed 25% of the samples while the copy really cost 5%. Real-time mode is closer but still over-weighted it about 4x.
  - **Xemu doesn't make attic RAM slower than chip RAM:** moving a hot copy from attic to chip RAM changed nothing in Xemu (it should help on hardware).
  - Reliable measures: the frame counter around a whole render (`ticks`), an experiment build that does one thing twice (or not at all) to price it, and call counters in a debug build (a `php`/`inc`/`plp` macro).
- **An anonymous `+` that disappears moves every branch to it.** A script edit dropped the `+` from `+ lda tmp0`; the `bra ++` above it then went on to a `+` inside the next routine, entered without a `jsr`, and its `rts` returned into the middle of a loop. The symptom (a loop counter going past its end) was far from the cause. Check that labels survive edits, and prefer named labels across more than a few lines.
- **`cpy`/`cpx` in a multi-byte add loop overwrite the carry** between bytes (`lda a,x / adc b,y / sta a,x / inx / iny / cpy #4 / bne -` loses it). Unroll the bytes, or add through the Q register.
- Don't test "has a new frame started?" in two places. A tight idle loop can phase-lock with the raster, so the IRQ lands between the two tests on every frame and one of them never fires. It looked like a hang, and appeared only after an unrelated change moved the code. Act on a new frame in one place.
- c1541 `-read` needs the type for a SEQ file (`name,s`), and fails on an output path containing `C:` ("invalid filename"): use a relative path.

### Hardware debugging

- Write a different colour to `$D020` at each suspect stage: the colour it freezes on names the stage that hung.
- On a hang, capture PC, A/X/Y/Z, MAPHI/MAPLO and a dump of the buffer that should have been written (monitor `m`, `d`, `r`).
- Keep a known-good tag to diff against when something breaks on hardware.

---

## 15. Build environment (Windows)

- Running `cmd.exe /c build.bat` from git-bash does nothing silently: MSYS rewrites `/c`, and the exit code 0 misleads. `cmd //c` can hang. Run batch files from PowerShell; if the batch calls tools by bare name, put the repo root on PATH first: `$env:PATH = "$PWD;$env:PATH"; .\build.bat`.
- VICE `petcat` doesn't know the newer BASIC65 tokens (WPOKE, WPEEK, DECBIN, STRBIN$, CHDIR, HASBIT, RPT$). Patch them into the tokenised output, padding to keep lengths. It accepts lower-case keywords only and doesn't sort line numbers.

---

## 16. BASIC65 ROM notes (for tools that compile or test BASIC)

- `/` always gives a float. Floats are 5-byte CBM MFLP:
  - byte 0: exponent, excess 128 (`$00` = zero);
  - byte 1: mantissa MSB, with the sign in bit 7 (the leading 1 is implied);
  - bytes 2-4: the rest of the mantissa, big-endian.

  About 9 digits. `USR` passes its value in the FAC.
- Variable names are significant to 2 characters. `DT$` and `TI$` give the date and time.
- V920413 rejects FOREGROUND/COLOR values of 16 and above (the book says 0-31). `COLLISION` isn't implemented. MOVSPR motion carries over between RUNs. No space is allowed before the `(` of extended functions. The MOUSE position-pair form is rejected. Out-of-range graphics coordinates, WINDOW coordinates or GCOPY sizes give ILLEGAL QUANTITY.
