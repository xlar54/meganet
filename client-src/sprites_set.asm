;=======================================================================================
; sprites_set.asm - S.SPRITE: a server sprite made from a picture (sprites.asm has the rest:
; its state, moving it each frame, taking it away). In the Art overlay (OVL_ART): it runs
; only when a sprite is set up; proto.asm reaches it through overlays.asm far_sprite.
;=======================================================================================
pm_sprite:
        jsr rd_u8
        and #SP_COUNT - 1
        sta sp_n
        jsr sprite_off                  ; (X = n after)
        jsr rd_u8                       ; the window: where its client area is now
        jsr gui_find_win
        bcs _out
        lda gw_min,x
        bne _out
        ldy sp_n
        clc
        lda gw_xl,x
        adc #GUI_CLIENT_X
        sta sp_xl,y
        lda gw_xh,x
        adc #0
        sta sp_xh,y
        clc
        lda gw_y,x
        adc #GUI_CLIENT_Y
        sta sp_y,y
        jsr rd_u8                       ; the picture: in resource slot..., at offset...
        and #GUI_RES_SLOTS - 1
        clc
        adc #`GUI_RES_MEM
        sta ptr0+2
        lda #GUI_RES_MEM >> 24
        sta ptr0+3
        jsr rd_u16
        sta ptr0
        stx ptr0+1
        jsr rd_u8                       ; w pixels, h rows: within a sprite
        beq _out
        cmp #17
        bcs _out
        sta hws_bm_w
        jsr rd_u8
        beq _out
        cmp #HWS_BM_ROWS + 1
        bcs _out
        sta hws_bm_h
        ldy sp_n
        sta sp_h,y
        jsr rd_u16
        sta hws_bm_stride
        stx hws_bm_stride+1
        jsr rd_u8
        sta hws_bm_step
        jsr rd_u16                      ; x, y in the client area
        ldy sp_n
        clc
        adc sp_xl,y
        sta sp_xl,y
        txa
        adc sp_xh,y
        sta sp_xh,y
        jsr rd_u8
        ldy sp_n
        clc
        adc sp_y,y
        sta sp_y,y
        lda #$80                        ; (a half: a move's steps add up to the nearest)
        sta sp_xf,y
        sta sp_yf,y
        jsr l_sp_colours
        lda sp_n                        ; the data: SP_DATA + n * 512
        asl
        clc
        adc #>SP_DATA
        sta ptr1+1
        lda #<SP_DATA
        sta ptr1
        lda #`SP_DATA
        sta ptr1+2
        lda #0
        sta ptr1+3
        jsr l_sp_map_ptr
        jsr hws_from_bitmap
        lda sp_n
        clc
        adc #SP_HW
        tax
        lda sp_n
        asl
        clc
        adc #>SP_DATA
        tay
        lda #<SP_DATA
        ldz #`SP_DATA
        jsr hws_shape_far
        ldz #0
        lda sp_n
        clc
        adc #SP_HW
        tax
        jsr hws_full_colour
        ldx sp_n
        lda #1
        sta sp_on,x
        jsr l_sp_height
        ldx sp_n
        jsr l_sp_place
        lda sp_n
        clc
        adc #SP_HW
        tax
        jmp hws_on
_out:   rts

; the colour list -> SP_MAP (index -> 1..c, the rest 0) and their RGB into the bank
l_sp_colours:
        lda sp_ready                    ; the bank, once: the GUI's colours (the pointer's)
        bne +
        inc sp_ready
        lda #SP_BANK
        jsr hws_pal_edit
        jsr gui_palette
        lda #SP_BANK
        jsr hws_pal_bank
+       jsr l_sp_map_ptr
        lda #0
        tay
        taz
-       sta [ptr2],z
        inz
        bne -
        lda #SP_BANK
        jsr hws_pal_edit
        jsr rd_u8
        cmp #16
        bcc +
        lda #15
+       sta sp_c
        ldx #0
_one:   cpx sp_c
        beq _done
        phx
        jsr rd_u8                       ; its palette index: colour x + 1
        taz
        plx
        inx
        txa
        sta [ptr2],z
        lda sp_n                        ; entry (SP_HW + n) * 16 + x + 1
        clc
        adc #SP_HW
        asl
        asl
        asl
        asl
        sta tmp0
        txa
        clc
        adc tmp0
        tay
        phx
        phy
        jsr rd_u8
        jsr gui_swap
        ply
        sta $d100,y
        phy
        jsr rd_u8
        jsr gui_swap
        ply
        sta $d200,y
        phy
        jsr rd_u8
        jsr gui_swap
        ply
        sta $d300,y
        plx
        bra _one
_done:  ldz #0
        lda hws_screen_bank
        jmp hws_pal_edit

l_sp_map_ptr:
        lda #<SP_MAP
        sta ptr2
        lda #>SP_MAP
        sta ptr2+1
        lda #`SP_MAP
        sta ptr2+2
        lda #0
        sta ptr2+3
        rts

; the tall-sprite height: the tallest shown one's
l_sp_height:
        lda #0
        ldx #SP_COUNT - 1
-       ldy sp_on,x
        beq +
        cmp sp_h,x
        bcs +
        lda sp_h,x
+       dex
        bpl -
        cmp #0
        beq +
        pha
        ldx #SP_HW
        jsr hws_height
        pla
        ldx #SP_HW + 1
        jmp hws_height
+       rts

