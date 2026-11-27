;=======================================================================================
; lib/gui/skins.asm - every skin's colour roles (GS_N bytes each, gui.asm gs) and palette
; (entries 0-15: 16 red, 16 green, 16 blue each). gui_set_skin copies one skin's of each
; in (gui.asm gs, l_gui_pal_cur), by DMA.
;
; gui.asm includes it itself, unless the project sets GUI_SKIN_FAR: then the project
; assembles it in an overlay (any section that ends up in attic) and gives its attic address
; as GUI_SKIN_ATTIC (a few hundred bytes kept out of the resident part).
;=======================================================================================
gui_skins:
l_skin_tab:     #L_CLASSIC
                .byte GC_BLACK, GC_BLACK, GC_WHITE, GC_SHADOW   ; Pinstripe: frame
                .byte GC_BLACK, GC_BLACK, GC_WHITE, GC_SHADOW   ; raised
                .byte GC_BLACK, GC_BLACK, GC_WHITE, GC_WHITE    ; sunken: flat, outlined
                .byte GC_BLACK, GC_BLACK, GC_SHADOW, GC_LIGHT   ; pressed
                .byte GC_SHADOW, GC_SHADOW, GC_FACE, GC_FACE    ; group: one grey line
                .byte GC_WHITE, GC_BLACK, GC_BLACK, GC_WHITE    ; menu bar, line, highlight
                .byte GC_WHITE, GC_SHADOW, $c0                  ; drop-down, pressed, style
                .byte GC_DESK                                   ; desktop: periwinkle
                .byte GC_BLACK, GC_WHITE, GC_WHITE, GC_FACE     ; ink, paper, selected, button
                .byte GC_TITLE, GC_SHADOW, GC_WHITE, GC_LIGHT   ; (title bars: pinstripes)
                .byte GC_BLACK, GC_WHITE, GC_LIGHT              ; default ring, etch, track
                ; Dark: flat 1-pixel borders, light grey text (entry 7), a blue accent
                .byte GC_SHADOW, GC_SHADOW, GC_FACE, GC_FACE    ; frame
                .byte GC_SHADOW, GC_SHADOW, GC_LIGHT, GC_LIGHT  ; raised
                .byte GC_SHADOW, GC_SHADOW, GC_DESK, GC_DESK    ; sunken
                .byte GC_TITLE, GC_TITLE, GC_TITLE, GC_TITLE    ; pressed: the accent
                .byte GC_SHADOW, GC_SHADOW, GC_FACE, GC_FACE    ; group
                .byte GC_FACE, GC_BLACK, GC_TITLE, GC_WHITE     ; menu bar, line, highlight
                .byte GC_LIGHT, GC_TITLE, $40                   ; drop-down, pressed, style
                .byte GC_DESK                                   ; desktop: near black
                .byte GC_INK, GC_DESK, GC_WHITE, GC_LIGHT       ; ink, paper, selected, button
                .byte GC_LIGHT, GC_FACE, GC_INK, GC_SHADOW      ; title bars, their text
                .byte GC_TITLE, GC_LIGHT, GC_FACE               ; default ring, etch, track
                .cerror * - l_skin_tab != GS_N * GUI_SKINS, "l_skin_tab isn't GS_N a skin"
l_skin_pal:     .byte GUIPAL_R, GUIPAL_G, GUIPAL_B      ; skin n: 48 bytes at 48n
                .byte PINPAL_R, PINPAL_G, PINPAL_B
                .byte DARKPAL_R, DARKPAL_G, DARKPAL_B
                .cerror * - l_skin_pal != 48 * GUI_SKINS, "l_skin_pal isn't 48 a skin"
