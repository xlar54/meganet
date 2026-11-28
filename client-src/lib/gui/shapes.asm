;=======================================================================================
; lib/gui/shapes.asm - the pointer's and the drag brackets' sprite shapes (64-byte
; aligned) and their tables. gui.asm includes it at its end, unless GUI_SHAPES_OUT: then
; the project includes it where the alignment costs little and never changes, such as
; straight after its entry point (MegaNet's main.asm). At the end of a program the
; padding before the first .align moved with every change to the code before it (0-63
; bytes: a 16-byte change could cost 64). The tables go first, in that padding.
;=======================================================================================

; gui_busy's pointers: the arrow, the hourglass (busy), the hourglass (input still taken)
l_ptr_o_lo:     .byte <l_gui_arrow_o, <l_gui_glass_o, <l_gui_glass_o
l_ptr_o_hi:     .byte >l_gui_arrow_o, >l_gui_glass_o, >l_gui_glass_o
l_ptr_f_lo:     .byte <l_gui_arrow_f, <l_gui_glass_f, <l_gui_glass_f
l_ptr_f_hi:     .byte >l_gui_arrow_f, >l_gui_glass_f, >l_gui_glass_f
; the corner brackets' shapes
l_dg_shape_lo:  .byte <l_dg_tl, <l_dg_tr, <l_dg_bl, <l_dg_br
l_dg_shape_hi:  .byte >l_dg_tl, >l_dg_tr, >l_dg_bl, >l_dg_br

; the pointer: a Windows-style arrow, black outline (sprite GUI_PTR_SPR) over a white
; fill (the next sprite). Sprite pixels are 2 x 1 of the 640x200 screen.
        .align 64
l_gui_arrow_o:
        .byte %10000000, 0, 0
        .byte %11000000, 0, 0
        .byte %10100000, 0, 0
        .byte %10010000, 0, 0
        .byte %10001000, 0, 0
        .byte %10000100, 0, 0
        .byte %10000010, 0, 0
        .byte %10001110, 0, 0
        .byte %10101000, 0, 0
        .byte %11010100, 0, 0
        .byte %10010100, 0, 0
        .byte %00001010, 0, 0
        .byte %00000110, 0, 0
        .fill 8 * 3
        .byte 0
; the busy pointer: an hourglass, black outline over a white fill
        .align 64
l_gui_glass_o:
        .byte $fe, 0, 0
        .byte $82, 0, 0
        .byte $44, 0, 0
        .byte $28, 0, 0
        .byte $10, 0, 0
        .byte $28, 0, 0
        .byte $44, 0, 0
        .byte $82, 0, 0
        .byte $fe, 0, 0
        .fill 64 - 9 * 3
l_gui_glass_f:
        .byte 0, 0, 0
        .byte $7c, 0, 0
        .byte $38, 0, 0
        .byte $10, 0, 0
        .byte 0, 0, 0
        .byte $10, 0, 0
        .byte $38, 0, 0
        .byte $7c, 0, 0
        .byte 0, 0, 0
        .fill 64 - 9 * 3
; the corner brackets: arms 16 sprite pixels across (32 screen pixels) and 12 rows down
        .align 64
l_dg_tl:
        .byte $ff, $ff, 0
        .fill 11 * 3, [$80, 0, 0]
        .fill 64 - 12 * 3
l_dg_tr:
        .byte $ff, $ff, 0
        .fill 11 * 3, [0, 1, 0]
        .fill 64 - 12 * 3
l_dg_bl:
        .fill 11 * 3, [$80, 0, 0]
        .byte $ff, $ff, 0
        .fill 64 - 12 * 3
l_dg_br:
        .fill 11 * 3, [0, 1, 0]
        .byte $ff, $ff, 0
        .fill 64 - 12 * 3
        .align 64
l_gui_arrow_f:
        .byte %00000000, 0, 0
        .byte %00000000, 0, 0
        .byte %01000000, 0, 0
        .byte %01100000, 0, 0
        .byte %01110000, 0, 0
        .byte %01111000, 0, 0
        .byte %01111100, 0, 0
        .byte %01110000, 0, 0
        .byte %01010000, 0, 0
        .byte %00001000, 0, 0
        .byte %00001000, 0, 0
        .byte %00000100, 0, 0
        .byte %00000000, 0, 0
        .fill 8 * 3
        .byte 0
