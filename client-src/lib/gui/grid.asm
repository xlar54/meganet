;=======================================================================================
; lib/gui/grid.asm - GK_GRID: a board of picture tiles (board games), and the resource slots
; its tiles live in. Part of the GUI (include it after gui.asm).
;
; The gadget's text is 7 bytes, each value + 1: cols, rows, tile w, tile h, resource slot,
; mark colour 1, mark colour 2. Its cells (one byte each, at most 256, all 0 at first) are
; kept in attic at GUI_GRID_MEM + gadget slot * 256: bits 0-5 the tile, bit 6 a frame in mark
; colour 2, bit 7 one in mark colour 1. Tile t is at GUI_RES_MEM + slot * $10000 + t * w * h,
; row by row, a palette index a pixel (any x: it's drawn a pixel at a time).
;
;   gui_resource    ptr0 = where in the slot (gui_res_slot, gui_res_off), tmp6 = the bytes
;                   (chip RAM), tmp5 = how many: copied in
;   gui_resource_packed   the same, but tmp6 / tmp5 are PackBits bytes, unpacked in
;   gui_grid_cells  A = window, X = gadget id, gp_x = first cell, gp_w = how many, tmp6 =
;                   the values: set, and the grid drawn again at the next frame
;   A click on a cell gives GE_SELECT with ge_val = the cell (row * cols + col).
;=======================================================================================

GUI_GRID_MEM    = $8250000              ; cells: 256 a gadget slot (GUI_MAXGAD x 256)
GUI_RES_MEM     = $8400000              ; resource slots: 16 x 64 KB
GUI_RES_SLOTS   = 16
        .cerror GUI_MAXGAD > 256, "the grids' cells run past their 64 KB"

        .weak
GUI_GRID_FAR    = 0                     ; 1: grid_draw.asm is in overlay GUI_GRID_OVL (the
GUI_GRID_OVL    = 0                     ; project includes it there)
        .endweak

; the grid gadget's entry points (grid_draw.asm)
        .if GUI_GRID_FAR
l_gr_clear:     #FAR GUI_GRID_OVL, l_grd_clear      ; a new grid gadget X: its cells 0
                rts
gui_grid_cells: #FAR GUI_GRID_OVL, l_grd_cells      ; S.CELLS (see above)
                rts
l_gd_grid:      #FAR GUI_GRID_OVL, l_grd_draw       ; draw grid gadget X
                rts
l_gu_grid:      #FAR GUI_GRID_OVL, l_grd_click      ; a click on it
                rts
        .else
l_gr_clear      = l_grd_clear
gui_grid_cells  = l_grd_cells
l_gd_grid       = l_grd_draw
l_gu_grid       = l_grd_click
        .endif

gui_res_slot:   .byte 0
gui_res_off:    .word 0

; gui_resource: tmp5 bytes from tmp6 to slot gui_res_slot at gui_res_off
gui_resource:
        lda gui_res_slot
        cmp #GUI_RES_SLOTS
        bcs _out
        jsr l_gr_dest
        ldy #0
        ldz #0
_lp:    lda tmp5
        ora tmp5+1
        beq _done
        lda (tmp6),y
        sta [ptr0],z
        inw tmp6
        inw ptr0                        ; (past the slot's end: wraps inside it)
        lda tmp5
        bne +
        dec tmp5+1
+       dec tmp5
        bra _lp
_done:  ldz #0
_out:   rts

; gui_resource_packed: tmp5 bytes of PackBits (ByteRun1) from tmp6, unpacked into slot
; gui_res_slot from gui_res_off on (wrapping inside the slot): n < 128 = the next n + 1
; bytes as they are, n > 128 = the next byte 257 - n times, 128 = nothing
gui_resource_packed:
        lda gui_res_slot
        cmp #GUI_RES_SLOTS
        bcs _out
        jsr l_gr_dest
        ldz #0
_cmd:   jsr l_gr_next
        bcs _done
        cmp #128
        beq _cmd
        bcs _run
        inc a                           ; n + 1 bytes as they are (1-128)
        sta l_gr_pn
_lit:   jsr l_gr_next
        bcs _done
        sta [ptr0],z
        inw ptr0
        dec l_gr_pn
        bne _lit
        bra _cmd
_run:   eor #$ff                        ; 257 - n = (255 - n) + 2: 2-128 times
        clc
        adc #2
        sta l_gr_pn
        jsr l_gr_next
        bcs _done
-       sta [ptr0],z
        inw ptr0
        dec l_gr_pn
        bne -
        bra _cmd
_done:  ldz #0
_out:   rts
l_gr_pn:        .byte 0

; the next packed byte -> A (from tmp6, tmp5 left), carry set when there are none
l_gr_next:
        lda tmp5
        ora tmp5+1
        bne +
        sec
        rts
+       lda tmp5
        bne +
        dec tmp5+1
+       dec tmp5
        ldy #0
        lda (tmp6),y
        inw tmp6
        clc
        rts

; ptr0 = slot gui_res_slot at offset gui_res_off
l_gr_dest:
        lda gui_res_off
        sta ptr0
        lda gui_res_off+1
        sta ptr0+1
        clc
        lda gui_res_slot
        adc #`GUI_RES_MEM
        sta ptr0+2
        lda #GUI_RES_MEM >> 24
        sta ptr0+3
        rts


        .if !GUI_GRID_FAR
        .include "grid_draw.asm"
        .endif
