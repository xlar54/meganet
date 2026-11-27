;=======================================================================================
; sprites.asm - the server's sprites (Caps.SPRITES): two hardware sprites the server can
; make from any picture it has sent (a resource slot), put over a window, glide across the
; screen and take away. One's cards fly with them; anything that should move over the GUI
; (a piece being dragged, a marker) can. Built with lib/hwsprite.asm hws_from_bitmap.
;
;   pm_sprite       S.SPRITE: u8 n (0-1), u8 win, u8 slot, u16 offset, u8 w (1-16), u8 h
;                   (1-64), u16 stride, u8 step, u16 x, u8 y, u8 c, c x (u8 colour, r, g, b):
;                   sprite n becomes the picture at `offset` in resource slot `slot` (w
;                   pixels across, `step` bytes apart; h rows, `stride` bytes apart), with
;                   the c palette colours listed as its colours (their RGB into the sprites'
;                   palette bank) and everything else see-through, shown at (x, y) in window
;                   win's client area (wherever the window is now). Not shown if win isn't
;                   open or is minimized.
;   pm_sprite_move  S.SPRITE_MOVE: u8 n, s16 dx, s16 dy, u8 frames, u8 hide: it moves (dx, dy)
;                   a frame (8.8 fixed point, screen pixels) for `frames` frames, then goes if
;                   `hide` is 1. Another move replaces it.
;   pm_sprite_off   S.SPRITE_OFF: u8 n ($ff: both): gone
;   sprites_frame   once a frame, from the main loop
;   sprites_off     both gone (the connection went)
;
; Server sprite n is hardware sprite SP_HW + n (below the pointer, 0-1, and the window drag
; corners, 2-5). The sprites take their colours from palette bank SP_BANK, set up at the
; first S.SPRITE with the GUI's 16 colours (the pointer's) as well. The two share the
; tall-sprite height: the taller one's (the other's extra rows are see-through).
;=======================================================================================

S_SPRITE        = $32
S_SPRITE_MOVE   = $33
S_SPRITE_OFF    = $34
SP_COUNT        = 2
SP_HW           = 6
SP_BANK         = 1
SP_DATA         = $14000                ; bank 1: 512 bytes a sprite (64 rows of 8)
SP_MAP          = $14400                ; the colour table hws_from_bitmap reads (256)

sp_ready:       .byte 0                 ; the sprites' palette bank is set up
sp_on:          .fill SP_COUNT
sp_h:           .fill SP_COUNT
sp_xf:          .fill SP_COUNT          ; screen x: fraction, low, high
sp_xl:          .fill SP_COUNT
sp_xh:          .fill SP_COUNT
sp_yf:          .fill SP_COUNT          ; screen y: fraction, line
sp_y:           .fill SP_COUNT
sp_dxl:         .fill SP_COUNT          ; a frame's move (8.8)
sp_dxh:         .fill SP_COUNT
sp_dyl:         .fill SP_COUNT
sp_dyh:         .fill SP_COUNT
sp_left:        .fill SP_COUNT          ; frames of moving to go
sp_hide:        .fill SP_COUNT          ; 1: gone when they end
sp_n:           .byte 0
sp_c:           .byte 0

; (pm_sprite, the setting up: sprites_set.asm, in the Art overlay)

; X = n: the sprite where sp_x*, sp_y say (sprites are placed in 320-wide units)
l_sp_place:
        lda sp_xh,x
        lsr
        sta hws_x+1
        lda sp_xl,x
        ror
        sta hws_x
        lda sp_y,x
        sta hws_y
        lda #0
        sta hws_y+1
        txa
        clc
        adc #SP_HW
        tax
        jmp hws_place

pm_sprite_move:
        jsr rd_u8
        and #SP_COUNT - 1
        sta sp_n
        jsr rd_u16
        ldy sp_n
        sta sp_dxl,y
        txa
        sta sp_dxh,y
        jsr rd_u16
        ldy sp_n
        sta sp_dyl,y
        txa
        sta sp_dyh,y
        jsr rd_u8
        ldy sp_n
        sta sp_left,y
        jsr rd_u8
        ldy sp_n
        sta sp_hide,y
        rts

pm_sprite_off:
        jsr rd_u8
        cmp #$ff
        beq sprites_off
        and #SP_COUNT - 1
        sta sp_n
; sprite sp_n gone (X = sp_n after)
sprite_off:
        ldx sp_n
        lda #0
        sta sp_on,x
        sta sp_left,x
        txa
        clc
        adc #SP_HW
        tax
        jsr hws_off
        ldx sp_n
        rts

sprites_off:
        lda #SP_COUNT - 1
        sta sp_n
-       jsr sprite_off
        dec sp_n
        bpl -
        rts

sprites_frame:
        ldx #SP_COUNT - 1
_one:   lda sp_on,x
        beq _next
        lda sp_left,x
        beq _next
        dec sp_left,x
        clc
        lda sp_xf,x
        adc sp_dxl,x
        sta sp_xf,x
        lda sp_xl,x
        adc sp_dxh,x
        sta sp_xl,x
        lda sp_dxh,x                    ; (the sign into the high byte)
        and #$80
        beq +
        lda #$ff
+       adc sp_xh,x
        sta sp_xh,x
        clc
        lda sp_yf,x
        adc sp_dyl,x
        sta sp_yf,x
        lda sp_y,x
        adc sp_dyh,x
        sta sp_y,x
        phx
        lda sp_left,x                   ; the last step: gone, if asked
        bne +
        lda sp_hide,x
        beq +
        stx sp_n
        jsr sprite_off
        bra ++
+       jsr l_sp_place
+       plx
_next:  dex
        bpl _one
        rts
