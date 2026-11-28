;=======================================================================================
; lib/gui/view_click.asm - a click on a text view's text (GUI_VIEW_CLICK): links you can
; click (the Web Browser's). If the wrapped line clicked has a link mark in it (character
; 3, lib/gui gui_text), the view sends GE_SELECT with value = line * 128 + column: the line
; counted from the first one the view holds, the column in character cells (the marks take
; none). The server works out which link that is. A line with no link: nothing (carry
; clear), so a click in a chat or a description says nothing to the server.
;
; l_gu_rows calls l_vc_click with gr = the view's inside (shrunk twice), l_gb_t = its block
; and l_gu_t2 = the gadget. With GUI_VIEW_FAR the project assembles this file in overlay
; GUI_VIEW_OVL and gui.asm reaches it with #FAR (lib/overlay.asm), as grid_draw.asm is.
;=======================================================================================

l_vc_click:
        ldy l_gb_t
        sec                             ; line = (y - y0 - 1) / 8 + top (as l_gb_rowy draws)
        lda ev_y
        sbc gr_y0
        sec
        sbc #1
        bcs +
        lda #0
+       lsr
        lsr
        lsr
        clc
        adc gb_top,y
        cmp gb_n,y
        bcs _none                       ; (below the last line)
        sta l_vc_row
        lda gb_head,y                   ; its ring row = (head - n + line) & 127
        sec
        sbc gb_n,y
        clc
        adc l_vc_row
        and #GUI_VIEW_LINES - 1
        ldx #GUI_VIEW_SH                ; (a text view's 128-byte lines)
        stx l_gb_sh
        jsr l_gb_get                    ; -> l_gb_line
        ldz #0
        ldx #0                          ; a link in it?
_find:  lda l_gb_line,x
        beq _none
        cmp #3
        beq _link
        inx
        bne _find
_none:  clc
        rts
_link:  sec                             ; column = (x - x0) / 8
        lda ev_x
        sbc gr_x0
        sta l_gu_t
        lda ev_x+1
        sbc gr_x0+1
        lsr
        ror l_gu_t
        lsr
        ror l_gu_t
        lsr
        ror l_gu_t
        lda l_vc_row                    ; value = line * 128 + column (line < 128, column <
        lsr                             ; GUI_VIEW_COLS: bit 15 clear, which would say a
        sta ge_val+1                    ; double click)
        lda #0
        ror                             ; (the line's bit 0 -> bit 7)
        sta ge_val
        lda l_gu_t
        and #127
        ora ge_val
        sta ge_val
        ldx l_gu_t2
        lda gg_id,x
        sta ge_gid
        ldy gg_win,x
        lda gw_id,y
        sta ge_win
        lda #GE_SELECT
        sta ge_type
        sec
        rts

l_vc_row:       .byte 0
