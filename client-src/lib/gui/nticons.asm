;=======================================================================================
; lib/gui/nticons.asm - the menu bar's notification pictures (gui.asm l_nt_wifi), L_NW_W x
; L_NW_H characters each, in this order: 0 wifi (icons 3, 4), 1 pawn (5), 2 speech bubble
; (6), 3 dot (7-9), 4 newspaper (10), 5 music notes (11, 12). "#" the icon's colour, "+" the
; skin's ink, anything else nothing.
;
; gui.asm includes it itself, unless the project sets GUI_NT_FAR: then the project
; assembles it in an overlay (any section that ends up in attic) and gives its attic address
; as GUI_NT_ATTIC; gui.asm copies the one picture it needs from there (a few hundred bytes
; kept out of the resident part).
;=======================================================================================
gui_nt_icons:
l_nw_bm:
        .text "........#####........"
        .text "....####.....####...."
        .text ".###.............###."
        .text "#.....#########.....#"
        .text "....##.........##...."
        .text "...#.....###.....#..."
        .text "........#...#........"
        .text "....................."
        .text ".........###........."
l_np_bm:                                ; a Sorry-style pawn: round head, neck, cone (pixels are
        .text "........#####........"   ; twice as tall as wide)
        .text ".......#######......."
        .text "........#####........"
        .text "..........#.........."
        .text ".........###........."
        .text "........#####........"
        .text ".......#######......."
        .text "......#########......"
        .text ".....###########....."
l_nb_bm:                                ; 6: a speech bubble (instant messages)
        .text "...###############..."
        .text "..#...............#.."
        .text "..#..###.####.##..#.."
        .text "..#...............#.."
        .text "..#..#####.###....#.."
        .text "..#...............#.."
        .text "...####.##########..."
        .text ".......#.#..........."
        .text ".......##............"
l_nd_bm:                                ; 7-9: a dot (twice as wide as tall, as pixels are)
        .text "....................."
        .text ".......+++++++......."
        .text ".....++#######++....."
        .text "....+###########+...."
        .text "...+#############+..."
        .text "....+###########+...."
        .text ".....++#######++....."
        .text ".......+++++++......."
        .text "....................."
l_nn_bm:                                ; 10: a newspaper (unread news): a white page, the
        .text "..+++++++++++++++++.."   ; masthead, two rows of columns
        .text "..+###############+.."
        .text "..+#+++++++++#####+.."
        .text "..+###############+.."
        .text "..+#+++#+++#+++++#+.."
        .text "..+###############+.."
        .text "..+#+++#+++#+++++#+.."
        .text "..+###############+.."
        .text "..+++++++++++++++++.."
l_nm_bm:                                ; 11 / 12: two beamed quavers (music playing / paused)
        .text "......##########....."
        .text "......##########....."
        .text "......#........#....."
        .text "......#........#....."
        .text "......#........#....."
        .text "......#........#....."
        .text "...####.....####....."
        .text "..#####....#####....."
        .text "...###......###......"
