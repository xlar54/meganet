;=======================================================================================
; lib/kstream_tramp.asm - lib/kstream.asm's trampoline: assembled for KS_LOW, copied there
; by kst_capture. kstream.asm includes it (in section ks_src with KS_SRC_OUT).
;=======================================================================================

l_ks_src:
        .logical KS_LOW
        php
        sei
        .if KS_LOWSAVE
        lda l_ks_t_swap                 ; the KERNAL's $0200-$15FF in, the program's out
        beq +
        ldx #0
        jsr l_ks_t_dma
        ldx #1
        jsr l_ks_t_dma
+
        .endif
        lda $01
        sta l_ks_t_g01
        lda $d030
        sta l_ks_t_gd030
        lda VIC_IRQ_MASK
        sta l_ks_t_girq
        lda #0
        sta VIC_IRQ_MASK                ; no frame IRQ while the KERNAL runs
        lda #$ff
        sta VIC_IRQ_STATUS
        ; The DOS maps the ROM away from $E000, so an interrupt during disk work reads its
        ; vector from RAM. Our IRQ handler must not be there then.
        ldx #5
-       lda $fffa,x
        sta l_ks_t_gvec,x
        lda l_ks_t_bvec,x
        sta $fffa,x
        dex
        bpl -
        lda #$00                        ; boot MAP
        ldx #$e3
        ldy #$00
        ldz #$b3
        map
        eom
        lda l_ks_t_b01
        sta $01
        lda l_ks_t_bd030
        sta $d030
        cli
        lda #0                          ; data and name in bank 0
        ldx #0
        jsr KERNAL_SETBNK
        lda l_ks_t_op
        beq l_ks_t_open
        cmp #L_KS_READ
        beq l_ks_t_read
        cmp #L_KS_WRITE
        bne +
        jmp l_ks_t_write
+       cmp #L_KS_CLOSE
        bne +
        jmp l_ks_t_close
+       cmp #L_KS_PROBE
        bne +
        jmp l_ks_t_probe
+       jmp l_ks_t_status

l_ks_t_open:
        lda l_ks_t_len
        ldx #<kst_name
        ldy #>kst_name
        jsr KERNAL_SETNAM
        lda #KS_LFN
        ldx l_ks_t_dev
        ldy l_ks_t_sa
        jsr KERNAL_SETLFS
        jsr KERNAL_OPEN
        lda #0
        rol                             ; carry -> ok flag (0 = success)
        sta l_ks_t_ok
        jmp l_ks_t_done

l_ks_t_read:
        lda #0
        sta l_ks_t_n
        sta l_ks_t_st
        ldx #KS_LFN
        jsr KERNAL_CHKIN
        bcc l_ks_t_rloop
        lda #$80
        sta l_ks_t_st
        bra l_ks_t_rend
l_ks_t_rloop:
        jsr KERNAL_CHRIN
        ldx l_ks_t_n
        sta KS_BUF,x
        jsr KERNAL_READST
        sta l_ks_t_st
        and #$BF                        ; a real error: the byte doesn't count
        bne l_ks_t_rend
        inc l_ks_t_n
        lda l_ks_t_st
        bne l_ks_t_rend                 ; end of file: that was the last byte
        lda l_ks_t_n
        cmp #255
        bne l_ks_t_rloop
l_ks_t_rend:
        jsr KERNAL_CLRCHN
        jmp l_ks_t_done

l_ks_t_write:
        lda #0
        sta l_ks_t_st
        sta l_ks_t_i
        ldx #KS_LFN
        jsr KERNAL_CHKOUT
        bcc l_ks_t_wloop
        lda #$80
        sta l_ks_t_st
        bra l_ks_t_wend
l_ks_t_wloop:
        lda l_ks_t_i
        cmp l_ks_t_n
        beq l_ks_t_wend
        tax
        lda KS_BUF,x
        jsr KERNAL_CHROUT
        inc l_ks_t_i
        jsr KERNAL_READST
        sta l_ks_t_st
        beq l_ks_t_wloop
l_ks_t_wend:
        jsr KERNAL_CLRCHN
        bra l_ks_t_done

l_ks_t_close:
        jsr KERNAL_CLRCHN
        lda #KS_LFN
        jsr KERNAL_CLOSE
        bra l_ks_t_done

l_ks_t_status:
        lda l_ks_t_len                  ; 0 = just read the channel, else a command
        ldx #<kst_name
        ldy #>kst_name
        jsr KERNAL_SETNAM
        lda #15
        ldx l_ks_t_dev
        ldy #15
        jsr KERNAL_SETLFS
        jsr KERNAL_OPEN
        bcs l_ks_t_nodev
        ldx #15
        jsr KERNAL_CHKIN
        bcs l_ks_t_nodev                ; (CHRIN would then wait for the keyboard, for ever)
        jsr KERNAL_READST
        bmi l_ks_t_nodev
        lda #0
        sta l_ks_t_i
-       jsr KERNAL_CHRIN
        ldx l_ks_t_i
        sta KS_BUF,x
        inc l_ks_t_i
        jsr KERNAL_READST
        bne +
        lda l_ks_t_i
        cmp #60
        bne -
+       ldx l_ks_t_i
        dex                             ; (without the CR it ends in)
        lda #0
        sta KS_BUF,x
        jsr KERNAL_CLRCHN
        lda #15
        jsr KERNAL_CLOSE
        bra l_ks_t_done

l_ks_t_nodev:
        jsr KERNAL_CLRCHN
        lda #15
        jsr KERNAL_CLOSE
        ldx #0
-       lda l_ks_t_nomsg,x
        sta KS_BUF,x
        beq l_ks_t_done
        inx
        bra -

l_ks_t_probe:
        lda #0
        sta $90
        lda l_ks_t_dev
        jsr KERNAL_LISTEN
        lda #$FF                        ; secondary address 15
        jsr KERNAL_SECOND
        jsr KERNAL_READST
        sta l_ks_t_st
        jsr KERNAL_UNLSN

l_ks_t_done:
        sei
        lda l_ks_t_gd030
        sta $d030
        lda l_ks_t_g01
        sta $01
        lda #0                          ; the program's MAP (none)
        tax
        tay
        taz
        map
        eom
        .if KS_LOWSAVE
        lda l_ks_t_swap                 ; the KERNAL's $0200-$15FF out (kept for the next
        beq +                           ; job), the program's back
        ldx #2
        jsr l_ks_t_dma
        ldx #3
        jsr l_ks_t_dma
+
        .endif
        ldx #5
-       lda l_ks_t_gvec,x
        sta $fffa,x
        dex
        bpl -
        lda #$ff
        sta VIC_IRQ_STATUS
        lda l_ks_t_girq
        sta VIC_IRQ_MASK
        plp
        rts

; (running from the program, interrupts off)
l_ks_t_basic:
        .if KS_LOWSAVE
        lda l_ks_t_swap                 ; the KERNAL's $0200-$15FF back for BASIC
        beq +
        ldx #1
        jsr l_ks_t_dma
+
        .endif
        lda #$00                        ; boot MAP
        ldx #$e3
        ldy #$00
        ldz #$b3
        map
        eom
        lda #$37
        sta $01
        lda l_ks_t_bd030
        sta $d030
        ldx #$ff
        txs
        lda #$80
        tsb $D05D                       ; hot registers back on
        lda #0
        sta $D054
        jsr KERNAL_IOINIT               ; the interrupts and chips
        jsr KERNAL_CINT                 ; the KERNAL's screen
        ldx #3
-       lda l_ks_t_cp,x
        sta $D068,x
        dex
        bpl -
        ; BASIC's own state back, and return from the SYS
        ldx #2
-       lda KS_SAVE,x
        sta $00,x
        inx
        cpx #$90                        ; (the KERNAL's own part stays as it is now)
        bne -
        ldx #0
-       lda KS_SAVE+256,x
        sta $0100,x
        inx
        bne -
        ldx l_ks_t_sp
        txs
        lda l_ks_t_b01
        sta $01
        lda l_ks_t_bd030
        sta $d030
        cli
        rts

        .if KS_LOWSAVE
; DMA list X (0-3): 0 the program's $0200-$15FF out, 1 the KERNAL's in, 2 the KERNAL's
; out, 3 the program's in (F018B, enhanced: the attic copies' megabyte in the options)
l_ks_t_dma:
        lda #0
        sta $D702                       ; (the list: bank 0)
        sta $D704
        lda l_ks_t_dl_hi,x
        sta $D701
        lda l_ks_t_dl_lo,x
        sta $D705                       ; (enhanced: go; the CPU waits for it)
        rts
L_KS_LOWLEN     = $1600 - $0200
L_KS_K          = KS_LOWSAVE            ; the KERNAL's copy
L_KS_P          = KS_LOWSAVE + $2000    ; the program's
l_ks_dl .macro src, dst
        .byte $0b, $80, (\src >> 20) & $ff, $81, (\dst >> 20) & $ff, $00
        .byte $00                       ; copy
        .word L_KS_LOWLEN
        .word \src & $ffff
        .byte (\src >> 16) & $0f
        .word \dst & $ffff
        .byte (\dst >> 16) & $0f
        .byte $00
        .word 0
        .endm
l_ks_t_dl0:     #l_ks_dl $0200, L_KS_P
l_ks_t_dl1:     #l_ks_dl L_KS_K, $0200
l_ks_t_dl2:     #l_ks_dl $0200, L_KS_K
l_ks_t_dl3:     #l_ks_dl L_KS_P, $0200
l_ks_t_dl_lo:   .byte <l_ks_t_dl0, <l_ks_t_dl1, <l_ks_t_dl2, <l_ks_t_dl3
l_ks_t_dl_hi:   .byte >l_ks_t_dl0, >l_ks_t_dl1, >l_ks_t_dl2, >l_ks_t_dl3
l_ks_t_swap:    .byte 0                 ; 1: kst_low_take was called
        .endif
l_ks_t_op:      .byte 0
l_ks_t_ok:      .byte 0
l_ks_t_len:     .byte 0
l_ks_t_sa:      .byte 0
l_ks_t_n:       .byte 0
l_ks_t_i:       .byte 0
l_ks_t_st:      .byte 0
l_ks_t_b01:     .byte 0
l_ks_t_bd030:   .byte 0
l_ks_t_g01:     .byte 0
l_ks_t_gd030:   .byte 0
l_ks_t_girq:    .byte 0
l_ks_t_cp:      .fill 4
l_ks_t_sp:      .byte 0
l_ks_t_dev:
kst_dev:        .byte KS_DEVICE
l_ks_t_nomsg:   .null "74,DRIVE NOT RESPONDING"
l_ks_t_bvec:    .fill 6
l_ks_t_gvec:    .fill 6
        .endlogical
l_ks_size = * - l_ks_src
        .cerror l_ks_size > 768, "kstream trampoline too big for the copy loop"
        .cerror KS_LOW + l_ks_size > KS_SAVE, "kstream trampoline overlaps its save area"
