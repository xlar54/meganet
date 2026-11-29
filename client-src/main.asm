;=======================================================================================
; MegaNet client: a graphical online-service client for the MEGA65 (see docs/DESIGN.md).
;
; Boot: the packed assets (the logo) into attic, while the KERNAL still works. Then the
; takeover, the 640x200 256-colour screen, the GUI (lib/gui/), the sign-on screen.
;
; Memory:
;   $0200-$15FF  the program's after the takeover (LOW_FREE: 5 KB, nothing there yet): each
;                KERNAL job (lib/kstream.asm) swaps the KERNAL's copy in from attic
;                ($8260000) and the program's out ($8262000), and back after
;   $1600-$18D6  kstream's trampoline (its source is under the variables: boot_only)
;   $2001-       program
;   $12000/$13000  screen RAMs (fcm640)
;   $20000-$3F3FF  the framebuffer (the ROM area, unprotected after the takeover):
;                  mega-ip will take $42000-$47FFF and $50000-$515FF (weather65's layout)
;   $8000000     the logo (attic); $8160000 the off-screen buffer for redraws (GUI_BACK)
;   $8300000     File Library downloads and uploads, staged (storage.asm, 1 MB)
;   $8200000     GUI list / view rows (16 x 8 KB); $8240000 desktop icon pictures (12 x 512)
;   $8250000     grid cells (256 a gadget slot); $8400000 resource slots, 16 x 64 KB: a
;                grid's tiles, sent by the server (lib/gui/grid.asm); the Art Gallery's
;                pictures in slots 2-5 (picture.asm); Paint's picture in slot 6 and its
;                palette swatches in 7 (canvas.asm); chess's pieces in 1, One's cards in 8
;   $8700000     the overlays (overlays.asm), 64 KB each; they run in the window
;                OVL_BASE-$CCFF
;   $CD00-$CF05  the bridge build's rings (Xemu only)
;   $CF10-       sidplay.asm's call routine (it maps a SID tune in: $52000-$59FFF,
;                $48000-$4BFFF and $4E000-$4FFFF are the tune's C64 memory)
;   $14000       the server's sprites (sprites.asm); $15000 the art's palette after boot
;=======================================================================================
        .cpu "45gs02"

        .include "platform.asm"
        .include "lib/zp.asm"
        .include "zp.asm"
        .include "gen/logo.asm"         ; (constants only)
        .include "gen/server.asm"       ; (constants only: DEFAULT_SERVER)
        .include "gen/version.asm"      ; (constants only: CLIENT_BUILD, from client-src/VERSION)
        .include "gen/mipvars.asm"      ; (constants only: mega-ip's variables, for netlog.asm)

        .weak
MOCK_NET        = 0                     ; -D MOCK_NET=1 (build.bat mock FILE): replay build
BRIDGE_NET      = 0                     ; -D BRIDGE_NET=1 (build.bat bridge): Xemu + bridge
DEBUG_NET       = 0                     ; -D DEBUG_NET=1 (build.bat debug): the connection log
        .endweak                        ; (netlog.asm)

F640_BUF0       = $20000
F640_BUF1       = $40000                ; (not used)
MOUSE_MAX_X     = 639
; the GUI's limits (lib/gui/gui.asm's defaults are 8 / 48 / 8): an admin with the User Editor,
; Message Boards, Private Messages and a chat room open needs more than 48 gadgets. The debug
; build has 60: the rest of the texts' space holds the connection log (netlog.asm NL_HI)
GUI_MAXWIN      = 12                    ; windows open at once
GUI_MAXGAD      = DEBUG_NET ? 60 : 80   ; gadgets in all of them (< 128: some loops use bpl)
GUI_MAXBIG      = 16                    ; lists, views, text areas, drop-downs (attic, 8 KB each)
GUI_NSLOTS      = 9                     ; menu-bar icons: link.asm's, then the server's 0-7
                                        ; (7: the SID tune playing, sidplay.asm)
GUI_BACK        = $8160000              ; full redraws are drawn here, then copied to the
                                        ; screen at once (lib/gui gui_redraw: no flicker)
GUI_TBUF        = $eb00                ; the gadget texts (80 x 64): under the KERNAL ROM,
                                        ; after proto.asm's frame buffers ($E000-$EAFF)
        .cerror GUI_TBUF + GUI_MAXGAD * 64 > $fffa, "the gadget texts run into the vectors"
GUI_LONG        = DEBUG_NET ? 0 : GUI_TBUF + GUI_MAXGAD * 64   ; two long text boxes (chat
GUI_LONGN       = 2                     ; rooms, IMs, Page Admin: 124 characters); the debug
GUI_LONGMAX     = 125                   ; build's log has the room
GUI_NT_FAR      = 1                     ; the menu bar's notification pictures live in
GUI_NT_ATTIC    = OVL_ATTIC + OVL_ART * $10000 + (gui_nt_icons - OVL_BASE) * 1   ; the Art
                                        ; overlay's image in attic (lib/gui/nticons.asm)
GUI_GRID_FAR    = 1                     ; the grid gadget (lib/gui/grid_draw.asm) in the
GUI_GRID_OVL    = OVL_ART               ; Art overlay, reached with #FAR
GUI_VIEW_CLICK  = 1                     ; links in text views you can click (the Web
GUI_VIEW_FAR    = 1                     ; Browser): lib/gui/view_click.asm, in the Art
GUI_VIEW_OVL    = OVL_ART               ; overlay too
GUI_SHAPES_OUT  = 1                     ; lib/gui/shapes.asm: just after entry (below)
GUI_BUTTON_PAPER = 252                  ; form buttons in the browser: the game colours'
                                        ; blue (protocol.GAME_COLOURS), lighter than links
KS_SRC_OUT      = 1                     ; kstream's trampoline source: under the variables
KS_LOWSAVE      = $8260000              ; ... and $0200-$15FF ours after the takeover: the
                                        ; KERNAL's copy here, ours at +$2000 during its jobs
LOW_FREE        = $0200                 ; so the program's own: 5 KB for buffers and tables
LOW_FREE_END    = $1600                 ; (not code a KERNAL job runs: the job swaps it out)
GUI_CLIP        = $1d80                 ; the clipboard: free RAM between kstream's
                                        ; kst_name ($1D00-$1D3F) and $1E00 (loader, net)
GUI_SKIN_FAR    = 1                     ; and the skins' tables (lib/gui/skins.asm)
GUI_SKIN_ATTIC  = OVL_ATTIC + OVL_ART * $10000 + (gui_skins - OVL_BASE) * 1
        .cerror GUI_LONG && GUI_LONG + GUI_LONGN * GUI_LONGMAX > $fffa, "the long text boxes run into the vectors"
UNPACK_BUF      = $40000                ; boot only

; the layout (lib/overlay.asm, overlays.asm): the resident part, then the overlays, each its
; own file on the disk (build.bat OVERLAYS=0 1), all assembled to run at OVL_BASE
        * = $1fff
        .dsection res
        * = $100000
        .dsection ovl0
        * = $110000
        .dsection ovl1
        * = $120000
        .dsection ovl2
        .if DEBUG_NET
        * = $130000
        .dsection ovl3
        .endif

        .section res
        .word $2001                     ; (the PRG's load address)
        .word (+), 2026                 ; BASIC stub: BANK 0 : SYS 8210
        .byte $fe, $02, $30
        .byte ':'
        .byte $9e
        .text "8210"
        .byte 0
+       .word 0
        .fill $2012 - *
entry:
        jmp boot
        .include "lib/gui/shapes.asm"   ; (GUI_SHAPES_OUT: the pointer's 64-byte-aligned
boot:                                   ; sprites here, where their padding never changes)
        cld
        jsr kst_capture                 ; first: BASIC's state, for MegaNet > Exit
        jsr load_manifest               ; the logo -> attic
        lda #0
        bcs +
        lda #1
+       sta logo_ok
        jsr ovl_boot_load               ; the overlays -> attic (OVL0, OVL1)
        lda #0
        bcs +
        lda #1
+       sta ovl_ok
        lda #<MIP_LOAD                  ; the TCP/IP stack, last: the unpacker used bank 4
        sta ld_dest
        lda #>MIP_LOAD
        sta ld_dest+1
        lda #`MIP_LOAD
        sta ld_dest+2
        lda #s_ethbin_end - s_ethbin
        ldx #<s_ethbin
        ldy #>s_ethbin
        jsr load_file                   ; (missing: net_start's self test says so)
        .if MOCK_NET
        lda #<MOCK_RX                   ; the recorded server session
        sta ld_attic
        lda #>MOCK_RX
        sta ld_attic+1
        lda #(MOCK_RX >> 16) & $ff
        sta ld_attic+2
        lda #MOCK_RX >> 24
        sta ld_attic+3
        lda #s_mockrx_end - s_mockrx
        ldx #<s_mockrx
        ldy #>s_mockrx
        jsr load_to_attic
        lda ld_len
        sta mock_rx_len
        lda ld_len+1
        sta mock_rx_len+1
        .endif

        #TAKEOVER
        jsr kst_low_take                ; $0200-$15FF ours from now on (KERNAL jobs swap it)
        lda #0                          ; clear the base page (random on real hardware)
        ldx #2
-       sta $00,x
        inx
        cpx #zp_end
        bne -
        jsr dma_init
        jsr pal_stash                   ; (first: the variables reuse the palette's bytes)
        jsr ovl_init
        jsr net_install
        .if DEBUG_NET
        #FAR OVL_DEBUG, nl_install      ; (the log's recorder -> NL_HI)
        .endif
        jsr irq_install
        jsr rom_save                    ; the ROM image to attic: Exit puts it back
        jsr rom_unprotect               ; the framebuffer lives in $20000-$3FFFF
        lda #GC_BLACK
        sta f640_fill
        lda #0
        jsr f640_clear
        jsr f640_init
        cli
        jsr gui_init
        jsr sid_init                    ; (the page chime; sound.asm)
        jsr sdp_install                  ; (SID tunes in the background: sidplay.asm)
        jsr art_palette
        jsr login_open
        lda #1
        sta dbg_ready

main_loop:
        jsr net_wait_frame              ; (plain wait_frame while the network is off)
        inc frames
        bne +
        inc frames+1
+
        .if DEBUG_NET
        jsr nl_frame                    ; (the connection log: netlog.asm)
        .endif
        jsr busy_frame                 ; (the hourglass while waiting for the server)
        jsr link_frame                  ; (the connectivity icon; PING when it's quiet)
        jsr sound_frame                 ; (the chime's notes)
        jsr storage_frame               ; (an upload going out)
        jsr desk_frame                  ; (the ticker: overlays.asm, desk.asm)
        jsr sprites_frame               ; (the server's sprites moving: sprites.asm)
        lda pic_on                      ; a picture over everything: its keys only
        beq +
        jsr far_pic_frame
        bra _step
+       jsr gui_update
        bcc _step
        jsr on_event
_step:  jsr login_step
        bra main_loop

; a gui event: the client's own windows ($F0-$FF) here, the server's go to the server
on_event:
        .if DEBUG_NET
        jsr nl_event                    ; (F1 and the log's window: it doesn't come back)
        .endif
        lda ge_type                     ; a notification icon: the connectivity icon is ours,
        cmp #GE_NOTIFY                  ; the rest the server's (its slot = ours - 1)
        bne +
        lda login_state
        cmp #3
        bne _out
        lda ge_val
        cmp #LINK_SLOT
        bne _srv
        jmp link_click
_srv:   dec ge_val
        jmp proto_gui_event
+       cmp #GE_MENU                    ; a menu pick: ours ($F0+) or the server's
        bne _win
        lda ge_val
        cmp #$f0
        bcc +
        jmp exit_menu_pick
+       lda login_state
        cmp #3
        bne _out
        jmp proto_gui_event
_out:   rts
_win:   lda ge_win
        cmp #AW
        bne +
        jmp alert_event
+       cmp #XW
        bne +
        jmp exit_event
+       cmp #$f0
        bcc +
        jmp login_event
+       lda login_state                 ; signed on, or signing up (state 2: the server's
        cmp #2                          ; sign-up wizard runs before LOGIN_RESULT)
        bcc +
        jmp proto_gui_event
+       rts

; the art's palette (gen/palette.asm, 768 bytes at the program's end) -> PAL_STASH, before
; anything uses the variables (the bss section) that share its bytes
pal_stash:
        ldx #3
-       lda _src,x
        sta ptr1,x
        lda _dst,x
        sta ptr2,x
        dex
        bpl -
        lda #<768
        sta tmp5
        lda #>768
        sta tmp5+1
        jmp dma_copy_far
_src:   .dword palette_rgb
_dst:   .dword PAL_STASH

; palette entries 16-254: the art's, from PAL_STASH
art_palette:
        ldx #3
-       lda _p,x
        sta ptr0,x
        dex
        bpl -
        ldx #16
-       txa
        taz
        lda [ptr0],z
        jsr gui_swap
        sta $d100,x
        inc ptr0+1
        lda [ptr0],z
        jsr gui_swap
        sta $d200,x
        inc ptr0+1
        lda [ptr0],z
        jsr gui_swap
        sta $d300,x
        dec ptr0+1
        dec ptr0+1
        inx
        cpx #255
        bne -
        ldz #0
        rts
_p:     .dword PAL_STASH

frames:         .word 0
dbg_ready:      .byte 0                 ; 1 once the sign-on screen is up (tests)
ovl_ok:         .byte 0                 ; set at boot when the overlays loaded (tests)
s_ethbin:       .text "ETHBIN"
s_ethbin_end:
s_mockrx:       .text "MOCKRX"
s_mockrx_end:

; read at boot, before the takeover banks the ROMs out: reads at $C000-$CFFF see ROM then,
; so it must stay low (the program now reaches past $C000)
        .include "gen/manifest.asm"
boot_data_end:
PAL_STASH       = $15000                ; the art's palette after boot (bank 1: see the top)
        .cerror boot_data_end > $c000, "boot-time data (the manifest) must be below $C000"

        .include "login.asm"
        .include "exit.asm"
        .include "net.asm"
        .include "proto.asm"
        .include "sound.asm"
        .include "sidplay.asm"
        .include "link.asm"
        .include "overlays.asm"         ; (storage, sdwrite, picture, canvas: the overlays)
        .include "sprites.asm"
        .include "lib/kstream.asm"
        .include "lib/system.asm"
        .include "lib/dma.asm"
        .include "lib/loader.asm"
        .include "lib/unpack.asm"
        .include "lib/manifest.asm"
        .include "lib/overlay.asm"
boot_code_end:                          ; (the code run before the takeover: below $C000 too)
        .cerror boot_code_end > $c000, "boot-time code must be below $C000"
        .include "lib/fcm640.asm"
        .include "lib/draw640.asm"
        .include "lib/font8.asm"
        .include "lib/keyboard.asm"
        .include "lib/mouse.asm"
        .include "lib/hwsprite.asm"
        .include "lib/sid.asm"
        .include "lib/gui/gui.asm"
        .include "lib/gui/grid.asm"
boot_only:                              ; (from here, only used at boot: then the variables')
        .dsection ks_src                ; kstream's trampoline: copied to KS_LOW by kst_capture
        .include "gen/palette.asm"      ; last: copied to PAL_STASH at boot (pal_stash), then
prg_end:                                ; its bytes are the variables'
        .send res
        .virtual boot_only
        .dsection bss
bss_end:
        .endv
        .cerror bss_end < prg_end, "(the bss section is smaller than the palette)"
        .cerror GUI_CLIP < kst_name + 64 || GUI_CLIP + L_CLIPMAX > $1e00, "the clipboard overlaps kstream or the loader"
        .cerror bss_end > OVL_BASE, format("the resident part (to $%04x) runs into the overlay window at $%04x", bss_end, OVL_BASE)

; ---- overlay 0 (OVL_FILES): the File Library's disk and SD-card work ----
        .section ovl0
        .word 0                         ; (the two bytes a LOAD skips)
        .logical OVL_BASE
        .include "storage.asm"
        .include "sdwrite.asm"
ovl0_end:
        .cerror * > OVL_END, format("overlay 0 is too big: to $%04x", *)
        .endlogical
        .send ovl0

; ---- overlay 1 (OVL_ART): the Art Gallery's pictures and Paint ----
        .section ovl1
        .word 0
        .logical OVL_BASE
        .include "picture.asm"
        .include "canvas.asm"
        .include "lib/gui/nticons.asm"  ; (data only: lib/gui reads it from attic, GUI_NT_FAR)
        .include "lib/gui/skins.asm"    ; (data only: gui_set_skin copies from attic)
        .include "sprites_set.asm"      ; (S.SPRITE: setting a server sprite up)
        .include "lib/gui/grid_draw.asm" ; (the grid gadget: lib/gui reaches it with #FAR)
        .include "lib/gui/view_click.asm" ; (a click on a text view's link: #FAR too)
ovl1_end:
        .cerror * > OVL_END, format("overlay 1 is too big: to $%04x", *)
        .endlogical
        .send ovl1

; ---- overlay 2 (OVL_UI): the live desktop, and the sign-on windows ----
        .section ovl2
        .word 0
        .logical OVL_BASE
        .include "desk.asm"
        .include "signon.asm"
ovl2_end:
        .cerror * > OVL_END, format("overlay 2 is too big: to $%04x", *)
        .endlogical
        .send ovl2

; ---- overlay 3 (OVL_DEBUG, the debug build only): the connection log's window ----
        .if DEBUG_NET
        .section ovl3
        .word 0
        .logical OVL_BASE
        .include "netlog.asm"
ovl3_end:
        .cerror * > OVL_END, format("overlay 3 is too big: to $%04x", *)
        .endlogical
        .send ovl3
        .endif
