core_scope
        lda #CORE_PAGE
        sta GIME_PAR+7
        rts

state_scope
        lda #SCOPE_PAGE
        sta GIME_PAR+7
        rts

clear_black_row
        ldx #FB_BLACK_ROW
        ldd #0
black_row_word
        std ,x++
        cmpx #FB_GUARD
        blo black_row_word
        rts

stage_gameplay_palette
        ldb #16
        mul
        addd #GAMEPLAY_PALETTES
        tfr d,u
stage_palette
        ldx #NEXT_PALETTE
stage_palette_word
        ldd ,u++
        std ,x++
        cmpx #NEXT_PALETTE+16
        blo stage_palette_word
        lda #1
        sta PALETTE_DIRTY
        rts

render_cold_screen
        ldb #3
        mul
        ldu #screen_table
        leau d,u
        lda ,u+
        sta GIME_PAR+7
        ldu ,u
        bsr stage_palette
        ldd ,u++
        std RECIPE_ATLAS
        lda ,u+
        sta RECIPE_WIDTH
        ldx #FB_BASE
        lda #28
        sta RECIPE_ROWS
        lda #40
        sta RECIPE_COLUMNS
cold_next_token
        lda #1
        sta RECIPE_RUN
        ldb ,u+
        cmpb #$FF
        bne cold_index
        lda ,u+
        sta RECIPE_RUN
        ldb ,u+
cold_index
        clra
        dec RECIPE_WIDTH
        beq cold_narrow
        tfr b,a
        ldb ,u+
cold_narrow
        inc RECIPE_WIDTH
        aslb
        rola
        aslb
        rola
        aslb
        rola
        aslb
        rola
        addd RECIPE_ATLAS
        std RECIPE_TILE
        stu RECIPE_CURSOR
cold_copy_tile
        ldu RECIPE_TILE
        tfr x,y
        lda #8
        sta ROW_COUNT
cold_copy_row
        ldx ,u++
        ldd ,x
        std ,y
        ldd 2,x
        std 2,y
        leay 160,y
        dec ROW_COUNT
        bne cold_copy_row
        leax -1276,y
        dec RECIPE_COLUMNS
        bne cold_next_tile
        leax 1120,x
        lda #40
        sta RECIPE_COLUMNS
        dec RECIPE_ROWS
        beq cold_done
cold_next_tile
        dec RECIPE_RUN
        bne cold_copy_tile
        ldu RECIPE_CURSOR
        bra cold_next_token
cold_done
        lbsr clear_black_row
init_owner
        lbsr state_scope
        ldu #OWNER_A
        tst FB_BACK_ID
        beq cold_clear_owner
        ldu #OWNER_B
cold_clear_owner
        leax OWNER_SIZE,u
        stx OWNER
        tfr u,y
        ifdef PHASE6
        ldd #0
cold_clear_words
        std ,y++
        std ,y++
        cmpy OWNER
        blo cold_clear_words
        else
cold_clear_byte
        clr ,y+
        cmpy OWNER
        blo cold_clear_byte
        endc
        ifdef PHASE4
        inc SCORE_DIRTY,u
        endc
        lbra core_scope

blit_block_16x16
        bra grid_block_at_ab

block_pointer
        ldb #128
        mul
        addd #BLOCK_TILES
        tfr d,u
        rts

draw_block_at_x
        bsr block_pointer
        leay ,x
        tfr u,x
        lbra write_opaque_box

clear_block_16x16
        ldu #BLOCK_EMPTY
        bra grid_block_at_ab

grid_block_at_ab
        pshs a
        lda #15
        mul
        addb ,s+
        tfr b,a
        bsr grid_cell_address
        tfr u,d
        bra draw_block_at_x

grid_cell_address
        ldb #0
grid_find_row
        cmpa #15
        blo grid_find_col
        suba #15
        incb
        bra grid_find_row
grid_find_col
        lslb
        ldx #grid_rows
        ldx b,x
        lsla
        lsla
        lsla
        leax a,x
        rts

grid_rows
        fdb FB_BASE+1288,FB_BASE+3848,FB_BASE+6408,FB_BASE+8968
        fdb FB_BASE+11528,FB_BASE+14088,FB_BASE+16648,FB_BASE+19208
        fdb FB_BASE+21768,FB_BASE+24328,FB_BASE+26888,FB_BASE+29448,FB_BASE+32008

draw_text_glyph
        pshs a
        lda #5
        mul
        tfr b,a
        clrb
        tfr d,x
        puls b
        lslb
        lslb
        abx
        leax FB_BASE,x
        tfr u,d
draw_glyph_at_x
        pshs a
        lda #17
        mul
        stb GLYPH_COLOR
        puls b
        lda #8
        mul
        addd #TEXT_MASKS
        tfr d,u
        ldy #glyph_quartets
        lda #8
        sta ROW_COUNT
glyph_row
        ldb ,u+
        stb GLYPH_BITS
        lsrb
        lsrb
        lsrb
        andb #$1E
        ldd b,y
        anda GLYPH_COLOR
        andb GLYPH_COLOR
        std ,x
        ldb GLYPH_BITS
        andb #$0F
        lslb
        ldd b,y
        anda GLYPH_COLOR
        andb GLYPH_COLOR
        std 2,x
        leax 160,x
        dec ROW_COUNT
        bne glyph_row
        rts

glyph_quartets
        fdb $0000,$000F,$00F0,$00FF,$0F00,$0F0F,$0FF0,$0FFF
        fdb $F000,$F00F,$F0F0,$F0FF,$FF00,$FF0F,$FFF0,$FFFF

sparse_blit_16x16
        pshs b
        ldb #6
        mul
        addb ,s+
        adca #0
        ldu #sprite_table
        leau d,u
        lda ,u+
        sta GIME_PAR+7
        ldu ,u
        ldy #sparse_runs
sparse_next
        ldd ,u++
        abx
        bmi sparse_mask
        lsla
        jmp [a,y]
sparse_mask
        lsra
        bcs sparse_keep_low
        lsra
        bcc sparse_next
        lda ,x
        anda #$F0
        bra sparse_mask_store
sparse_keep_low
        lda ,x
        anda #$0F
sparse_mask_store
        ora ,u+
        sta ,x+
        bra sparse_next
sparse_done
        lbra core_scope
sparse_runs
        fdb sparse_done,sparse_1,sparse_2,sparse_3,sparse_4,sparse_5,sparse_6,sparse_7,sparse_8
sparse_7
        lda ,u+
        sta ,x+
        bra sparse_6
sparse_5
        lda ,u+
        sta ,x+
        bra sparse_4
sparse_3
        lda ,u+
        sta ,x+
        bra sparse_2
sparse_8
        ldd ,u++
        std ,x++
sparse_6
        ldd ,u++
        std ,x++
sparse_4
        ldd ,u++
        std ,x++
sparse_2
        ldd ,u++
        std ,x++
        bra sparse_next
sparse_1
        lda ,u+
        sta ,x+
        bra sparse_next

capture_row_8 macro
        pulu d,x
        std ,y
        stx 2,y
        pulu d,x
        std 4,y
        stx 6,y
        leay 8,y
        leau 152,u
        endm

capture_rows_4 macro
        capture_row_8
        capture_row_8
        capture_row_8
        capture_row_8
        endm

capture_box
        tfr x,u
        capture_rows_4
        capture_rows_4
        capture_rows_4
        capture_rows_4
        rts

write_row_8 macro
        pulu d,x
        std ,y
        stx 2,y
        pulu d,x
        std 4,y
        stx 6,y
        leay 160,y
        endm

write_rows_4 macro
        write_row_8
        write_row_8
        write_row_8
        write_row_8
        endm

write_opaque_box
        tfr x,u
        write_rows_4
        write_rows_4
write_box_bottom
        write_rows_4
        write_rows_4
        rts

        ifndef PHASE4
capture_odd_box
        lda #16
        sta ROW_COUNT
capture_odd_row
        lda ,x
        anda #$0F
        ldb 8,x
        andb #$F0
        stb EDGE_NIBBLES
        ora EDGE_NIBBLES
        sta ,y
        ldd 1,x
        std 1,y
        ldd 3,x
        std 3,y
        ldd 5,x
        std 5,y
        lda 7,x
        sta 7,y
        leay 8,y
        leax 160,x
        dec ROW_COUNT
        bne capture_odd_row
        rts
        endc

        ifdef PHASE4
capture_odd_row_9 macro
        pulu d,x
        std ,y
        stx 2,y
        pulu d,x
        std 4,y
        stx 6,y
        ldb ,u
        stb 8,y
        leay 9,y
        leau 152,u
        endm

capture_odd_rows_4 macro
        capture_odd_row_9
        capture_odd_row_9
        capture_odd_row_9
        capture_odd_row_9
        endm

capture_odd_box
        tfr x,u
        capture_odd_rows_4
        capture_odd_rows_4
        capture_odd_rows_4
        capture_odd_rows_4
        rts

restore_odd_row_9 macro
        pulu d,x
        std ,y
        stx 2,y
        pulu d,x
        std 4,y
        stx 6,y
        ldb ,u+
        stb 8,y
        leay 160,y
        endm

restore_odd_rows_4 macro
        restore_odd_row_9
        restore_odd_row_9
        restore_odd_row_9
        restore_odd_row_9
        endm

restore_odd_underlay
        tfr x,u
        restore_odd_rows_4
        restore_odd_rows_4
        restore_odd_rows_4
        restore_odd_rows_4
        rts

        endc
clear_known_row macro
        ifne \1
        pshu d,x,y,dp
        else
        pshu d,x,y
        endc
        std ,--u
        ifne \2
        leau 168+\1,u
        endc
        endm

clear_known_rows macro
        clear_known_row \1,1
        clear_known_row \1,1
        clear_known_row \1,1
        clear_known_row \1,\2
        endm

strip_rows macro
        ifne \2-1
        std \1,y
        ifeq \2-3
        stb \1+2,y
        endc
        ifeq \2-4
        std \1+2,y
        endc
        else
        stb \1,y
        endc
        endm

strip_rows_4 macro
        strip_rows \1,\2
        strip_rows \1+160,\2
        strip_rows \1+320,\2
        strip_rows \1+480,\2
        endm

strip_columns macro
        ldd #0
        strip_rows_4 0,\1
        strip_rows_4 640,\1
        strip_rows_4 1280,\1
        strip_rows_4 1920,\1
        orcc #1
        rts
        endm

        ifdef PHASE4
clear_known_even
        leau 8,y
        ldd #0
        ldx #0
        tfr d,y
        clear_known_rows 0,1
        clear_known_rows 0,1
        clear_known_rows 0,1
        clear_known_rows 0,0
        rts
clear_known_odd
        leau 9,y
        ldd #0
        ldx #0
        tfr d,y
        clear_known_rows 1,1
        clear_known_rows 1,1
        clear_known_rows 1,1
        clear_known_rows 1,0
        rts

restore_strip
        ldx ACTOR_CURSOR
        ldb ,x
        bitb #KIND_FAST
        beq strip_unavailable
        anda #KIND_ODD
        lsra
        sta STRIP_OLD_ODD
        andb #KIND_ODD
        lsrb
        stb STRIP_NEW_ODD
        ldd 2,x
        pshs y
        subd ,s++
        beq strip_right_from_zero
        tsta
        bmi strip_right
        cmpd #3
        bhi strip_unavailable
        cmpb #1
        beq strip_one
        cmpb #2
        beq strip_two_near
        lbra strip_three
strip_right
        cmpd #$FFFD
        blo strip_unavailable
strip_right_from_zero
        negb
        addb STRIP_OLD_ODD
        subb STRIP_NEW_ODD
        beq strip_complete
        bmi strip_complete
        ldy 2,x
        leay 8,y
        tst STRIP_NEW_ODD
        beq strip_right_ready
        leay 1,y
strip_right_ready
        cmpb #1
        beq strip_one
        cmpb #2
        beq strip_two_near
        cmpb #3
        lbeq strip_three
        lbra strip_four
strip_two_near
        lbra strip_two
strip_unavailable
        andcc #$FE
        rts
strip_complete
        orcc #1
        rts
strip_one
        strip_columns 1
strip_two
        strip_columns 2
strip_three
        strip_columns 3
strip_four
        strip_columns 4
        endc

        ifndef PHASE4
restore_odd_box
        lda #16
        sta ROW_COUNT
restore_odd_row
        lda ,y
        eora ,x
        anda #$0F
        eora ,y
        sta ,y
        lda 8,y
        eora ,x
        anda #$F0
        eora 8,y
        sta 8,y
        ldd 1,x
        std 1,y
        ldd 3,x
        std 3,y
        ldd 5,x
        std 5,y
        lda 7,x
        sta 7,y
        leax 8,x
        leay 160,y
        dec ROW_COUNT
        bne restore_odd_row
        rts
        endc

queue_cell
        sta DAMAGE_ITEM
        lbsr state_scope
        ldu #OWNER_A
        bsr enqueue_cell
        ldu #OWNER_B
        bsr enqueue_cell
        lbra core_scope
enqueue_cell
        leax CELL_MARKS,u
        leay DIRTY_CELLS,u
        leau CELL_COUNT,u
        bra enqueue_unique

queue_hud
        sta DAMAGE_ITEM
        lbsr state_scope
        ldu #OWNER_A
        bsr enqueue_hud
        ldu #OWNER_B
        bsr enqueue_hud
        lbra core_scope
enqueue_hud
        leax HUD_MARKS,u
        leay DIRTY_HUD,u
        leau HUD_COUNT,u
enqueue_unique
        ldb DAMAGE_ITEM
        abx
        tst ,x
        bne already_queued
        inc ,x
        clra
        ldb ,u
        leay d,y
        lda DAMAGE_ITEM
        sta ,y
        inc ,u
already_queued
        rts

queue_wall
        tfr a,b
        lbsr state_scope
        ldx #OWNER_A+DIRTY_WALLS
        lda #1
        sta b,x
        ldx #OWNER_B+DIRTY_WALLS
        sta b,x
        lbra core_scope

project_damage
        ldu OWNER
        leax DIRTY_CELLS,u
        stx DAMAGE_CURSOR
        lda CELL_COUNT,u
        sta DAMAGE_COUNT
        clr CELL_COUNT,u
        tsta
        beq damage_hud_start
damage_grid_cell
        ldx DAMAGE_CURSOR
        ldb ,x+
        stx DAMAGE_CURSOR
        stb DAMAGE_ITEM
        leax CELL_MARKS,u
        abx
        clr ,x
        lbsr core_scope
        ifdef PHASE3
        lda DAMAGE_ITEM
        lbsr project_game_cell
        else
        ldx #GRID
        ldb DAMAGE_ITEM
        abx
        lda ,x
        pshs a
        lda DAMAGE_ITEM
        lbsr grid_cell_address
        puls a
        lbsr draw_block_at_x
        endc
        lbsr state_scope
        ldu OWNER
        dec DAMAGE_COUNT
        bne damage_grid_cell
damage_hud_start
        ifdef PHASE3
        lbsr project_hud_damage
        else
        leax DIRTY_HUD,u
        stx DAMAGE_CURSOR
        lda HUD_COUNT,u
        sta DAMAGE_COUNT
        clr HUD_COUNT,u
        tsta
        beq damage_wall_start
damage_hud_tile
        ldx DAMAGE_CURSOR
        ldb ,x+
        stx DAMAGE_CURSOR
        stb DAMAGE_ITEM
        leax HUD_MARKS,u
        abx
        clr ,x
        lbsr core_scope
        clra
        ldb DAMAGE_ITEM
        aslb
        rola
        ldx #HUD
        ldu d,x
        lda DAMAGE_ITEM
        clrb
damage_hud_row
        cmpa #7
        blo damage_hud_col
        suba #7
        incb
        bra damage_hud_row
damage_hud_col
        adda #33
        lbsr draw_text_glyph
        lbsr state_scope
        ldu OWNER
        dec DAMAGE_COUNT
        bne damage_hud_tile
        endc
damage_wall_start
        clr DAMAGE_ITEM
damage_wall_side
        ldb DAMAGE_ITEM
        leax DIRTY_WALLS,u
        tst b,x
        beq damage_next_wall
        clr b,x
        lbsr core_scope
        lda DAMAGE_ITEM
        bsr project_wall
        lbsr state_scope
        ldu OWNER
damage_next_wall
        inc DAMAGE_ITEM
        lda DAMAGE_ITEM
        cmpa #4
        blo damage_wall_side
        rts

project_wall
        ifdef PHASE3
        lbra project_wall_rows
        else
        ldx #WALL_STATE
        ldb a,x
        pshs b
        lsla
        ldx #wall_origins
        ldy a,x
        sty WALL_CURSOR
        cmpa #4
        bhs wall_horizontal
        ldx #wall_vertical_sources
        lda #13
        ldb #16
        bra wall_setup
wall_horizontal
        ldx #wall_horizontal_sources
        lda #15
        ldb #8
wall_setup
        sta WALL_COUNT
        stb ACTOR_ODD
        puls a
        lsla
        ldu a,x
wall_segment
        ldy WALL_CURSOR
        tfr u,x
        lda ACTOR_ODD
        cmpa #16
        bne wall_top_bottom
        bsr wall_rows_4bytes
        ldd WALL_CURSOR
        addd #2560
        bra wall_next
wall_top_bottom
        pshs u
        lbsr write_box_bottom
        puls u
        ldd WALL_CURSOR
        addd #8
wall_next
        std WALL_CURSOR
        dec WALL_COUNT
        bne wall_segment
        rts
        endc

wall_rows_4bytes
        sta ROW_COUNT
wall_row
        ldd ,x++
        std ,y
        ldd ,x++
        std 2,y
        leay 160,y
        dec ROW_COUNT
        bne wall_row
        rts

wall_origins
        fdb FB_BASE+1284,FB_BASE+1408,FB_BASE+8,FB_BASE+34568
wall_vertical_sources
        fdb WALL_VERTICAL,WALL_VERTICAL_SHAKEN,WALL_VERTICAL_SHAKEN_REVERSE
wall_horizontal_sources
        fdb WALL_HORIZONTAL,WALL_HORIZONTAL_SHAKEN,WALL_HORIZONTAL_SHAKEN_REVERSE

        ifdef PHASE3
RENDER_SLOTS equ (SLOT_POPUP-ACTORS)/ACTOR_BYTES+1
        else
RENDER_SLOTS equ SLOTS
        endc

frame_render
        ifdef PHASE3
        lbsr frame_compose
        lbra frame_publish
frame_compose
        endc
        lbsr state_scope
        ldu #OWNER_A
        tst FB_BACK_ID
        beq frame_owner
        ldu #OWNER_B
frame_owner
        stu OWNER
        leax OLD_ACTORS+(RENDER_SLOTS-1)*ACTOR_BYTES,u
        stx SAVE_CURSOR
        leax UNDERLAYS+(RENDER_SLOTS-1)*ACTOR_UNDER_BYTES,u
        stx UNDER_CURSOR
        ifdef PHASE4
        ldx #ACTORS+(RENDER_SLOTS-1)*ACTOR_BYTES
        stx ACTOR_CURSOR
        endc
        lda #RENDER_SLOTS
        sta ACTOR_COUNT
frame_restore
        ldu SAVE_CURSOR
        lda ,u
        beq frame_next_restore
        ldy 2,u
        ifdef PHASE4
        bita #KIND_CLEAR
        bne frame_restore_clear
        endc
        ldx UNDER_CURSOR
        bita #KIND_ODD
        bne frame_restore_odd
        lbsr write_opaque_box
        bra frame_next_restore
frame_restore_odd
        ifdef PHASE4
        lbsr restore_odd_underlay
        bra frame_next_restore
frame_restore_clear
        tst STRIP_SAFE
        beq frame_restore_clear_full
        lbsr restore_strip
        bcs frame_next_restore
        ldu SAVE_CURSOR
        lda ,u
        ldy 2,u
frame_restore_clear_full
        bita #KIND_ODD
        bne frame_restore_clear_odd
        lbsr clear_known_even
        bra frame_next_restore
frame_restore_clear_odd
        lbsr clear_known_odd
        else
        lbsr restore_odd_box
        endc
frame_next_restore
        ifdef PHASE4
        ldx ACTOR_CURSOR
        leax -ACTOR_BYTES,x
        stx ACTOR_CURSOR
        endc
        ldd SAVE_CURSOR
        subd #ACTOR_BYTES
        std SAVE_CURSOR
        ldd UNDER_CURSOR
        subd #ACTOR_UNDER_BYTES
        std UNDER_CURSOR
        dec ACTOR_COUNT
        bne frame_restore
frame_damage
        lbsr project_damage
frame_capture_start
        ldx #ACTORS
        stx ACTOR_CURSOR
        ldx OWNER
        stx SAVE_CURSOR
        leax UNDERLAYS,x
        stx UNDER_CURSOR
        lda #RENDER_SLOTS
        sta ACTOR_COUNT
frame_capture
        ldu ACTOR_CURSOR
        ldy SAVE_CURSOR
        ldd ,u
        std ,y
        tsta
        beq frame_next_capture
        ldx 2,u
        stx 2,y
        ifdef PHASE4
        bita #KIND_CLEAR
        bne frame_next_capture
        endc
        ldy UNDER_CURSOR
        bita #KIND_ODD
        bne frame_capture_odd
        lbsr capture_box
        bra frame_next_capture
frame_capture_odd
        lbsr capture_odd_box
frame_next_capture
        ldx SAVE_CURSOR
        leax ACTOR_BYTES,x
        stx SAVE_CURSOR
        ldx UNDER_CURSOR
        leax ACTOR_UNDER_BYTES,x
        stx UNDER_CURSOR
        ldx ACTOR_CURSOR
        leax ACTOR_BYTES,x
        stx ACTOR_CURSOR
        dec ACTOR_COUNT
        bne frame_capture
frame_draw_start
        lbsr core_scope
        ldx #ACTORS
        stx ACTOR_CURSOR
        lda #RENDER_SLOTS
        sta ACTOR_COUNT
frame_draw
        ldu ACTOR_CURSOR
        ldd ,u
        tsta
        beq frame_next_actor
        bmi frame_draw_block
        ldx 2,u
        ifdef PHASE4
        bita #KIND_FAST
        bne frame_draw_fast
        cmpb #SPRITE_PENGO_PUSH_UP_0
        blo frame_draw_pengo_overlay
        cmpb #SPRITE_BEE_WALK_UP_0
        blo frame_draw_even_path
        cmpb #SPRITE_BEE_DIG_UP_0
        blo frame_draw_bee_overlay
frame_draw_even_path
        endc
        anda #KIND_ODD
        beq frame_draw_even
        lda #3
frame_draw_even
        exg a,b
        lbsr sparse_blit_16x16
        bra frame_next_actor
frame_draw_block
        ldx 2,u
        ifdef PHASE3
        bita #KIND_ODD
        beq frame_draw_block_even
        ifdef PHASE4
        lbsr draw_block_odd_phase4
        else
        tfr b,a
        lbsr draw_block_odd_at_x
        endc
        bra frame_next_actor
frame_draw_block_even
        endc
        tfr b,a
        lbsr draw_block_at_x
        ifdef PHASE4
        bra frame_next_actor
frame_draw_fast
        bsr draw_fast_walker
        bra frame_next_actor
frame_draw_bee_overlay
        subb #SPRITE_BEE_WALK_UP_0
        lda #$3C
        bra frame_draw_overlay
frame_draw_pengo_overlay
        lda #$3D
frame_draw_overlay
        sta GIME_PAR+7
        lslb
        lslb
        lda ,u
        bita #KIND_ODD
        beq frame_draw_overlay_go
        addb #2
frame_draw_overlay_go
        ldy #$E000
        jsr [b,y]
        lda #CORE_PAGE
        sta GIME_PAR+7
        endc
frame_next_actor
        ldx ACTOR_CURSOR
        leax ACTOR_BYTES,x
        stx ACTOR_CURSOR
        dec ACTOR_COUNT
        bne frame_draw
        ifdef PHASE3
        rts
        endc
frame_publish
        orcc #$50
        inc FB_RENDER_PENDING
        andcc #$EF
        ifndef PHASE5
frame_render_end
        endc
        rts

        ifdef PHASE4
draw_fast_walker
        pshs a
        tfr x,y
        ldu #fast_pengo_walks
        cmpb #SPRITE_BEE_WALK_UP_0
        blo draw_fast_pengo
        subb #SPRITE_BEE_WALK_UP_0
        lda #$37
        sta GIME_PAR+7
        ldu #FAST_BEE_WALKS
        lda #17
        mul
        lslb
        rola
        lslb
        rola
        lslb
        rola
        lslb
        rola
        leax d,u
        puls a
        bita #KIND_ODD
        beq draw_fast_bee_even
        leax 128,x
        lbsr restore_odd_underlay
        lda #CORE_PAGE
        sta GIME_PAR+7
        rts
draw_fast_bee_even
        lbsr write_opaque_box
        lda #CORE_PAGE
        sta GIME_PAR+7
        rts
draw_fast_pengo
        lda #17
        mul
        lslb
        rola
        lslb
        rola
        lslb
        rola
        lslb
        rola
        leax d,u
        puls a
        bita #KIND_ODD
        beq draw_fast_pengo_even
        leax 128,x
        lbra restore_odd_underlay
draw_fast_pengo_even
        lbra write_opaque_box
        endc

        ifdef PHASE3
project_game_cell
        tfr a,b
        ldx #GRID
        abx
        ldb ,x
        cmpb #BLOCK_EGG_FLASH
        bne project_game_diamond
        ifdef PHASE4
        tst REVEAL_VISIBLE
        bne project_game_block
        endc
        ldb #BLOCK_ICE
project_game_diamond
        cmpb #BLOCK_DIAMOND
        bne project_game_block
        pshs a
        lda BONUS_TICKS
        bita #8
        puls a
        beq project_game_block
        ldb #BLOCK_DIAMOND_FLASH
project_game_block
        pshs b
        lbsr grid_cell_address
        puls a
        ifdef PHASE4
        tsta
        bne project_nonempty_block
        tfr x,y
        lbra clear_known_even
project_nonempty_block
        endc
        lbra draw_block_at_x

draw_block_odd_at_x
        ifdef PHASE4
draw_block_odd_phase4
        tfr x,y
        ldx #ODD_ICE_TILE
        cmpb #BLOCK_ICE
        beq draw_odd_phase4_kind
        ldx #ODD_DIAMOND_TILE
draw_odd_phase4_kind
        bita #KIND_FAST
        lbne restore_odd_underlay
        tfr x,u
        lda #16
        sta ROW_COUNT
draw_odd_masked_row
        lda ,y
        anda #$F0
        ora ,u+
        sta ,y
        pulu d,x
        std 1,y
        stx 3,y
        pulu d
        std 5,y
        ldd ,u++
        sta 7,y
        lda 8,y
        anda #$0F
        pshs b
        ora ,s+
        sta 8,y
        leay 160,y
        dec ROW_COUNT
        bne draw_odd_masked_row
        rts
        else
        tfr x,y
        ldx #ODD_ICE_TILE
        cmpa #BLOCK_ICE
        beq draw_odd_cached
        ldx #ODD_DIAMOND_TILE
draw_odd_cached
        lbra restore_odd_box
        endc

cache_odd_block
        lbsr block_pointer
        lda #16
        sta ROW_COUNT
        ifdef PHASE4
cache_raw_odd_row
        ldx #8
        clra
cache_raw_odd_byte
        ldb ,u+
        pshs b
        lsrb
        lsrb
        lsrb
        lsrb
        stb GLYPH_BITS
        ora GLYPH_BITS
        sta ,y+
        puls a
        lsla
        lsla
        lsla
        lsla
        leax -1,x
        bne cache_raw_odd_byte
        sta ,y+
        dec ROW_COUNT
        bne cache_raw_odd_row
        rts
        else
cache_odd_row
        lda ,u
        lsra
        lsra
        lsra
        lsra
        ldb 7,u
        lslb
        lslb
        lslb
        lslb
        pshs b
        ora ,s+
        sta ,y+
        lda ,u+
        ldx #7
cache_odd_pairs
        ldb ,u+
        lsrb
        lsrb
        lsrb
        lsrb
        lsla
        lsla
        lsla
        lsla
        pshs b
        ora ,s+
        sta ,y+
        lda -1,u
        leax -1,x
        bne cache_odd_pairs
        dec ROW_COUNT
        bne cache_odd_row
        rts
        endc

cache_hud_numerals
        ldu #TEXT_MASKS+GLYPH_0*8
        ldx #glyph_quartets
        ldy #HUD_NUMERAL_TILES
        ifdef PHASE4
        lda #80
        bsr cache_glyph_rows
        ldy #HUD_GLYPH_TILES
        ldu #hud_cached_glyphs
cache_other_glyph
        lda ,u+
        bmi cache_hud_done
        pshs u
        ldb #8
        mul
        addd #TEXT_MASKS
        tfr d,u
        lda #8
        bsr cache_glyph_rows
        puls u
        bra cache_other_glyph
cache_hud_done
        rts
cache_glyph_rows
        sta ROW_COUNT
        endc
cache_numeral_row
        ldb ,u+
        stb GLYPH_BITS
        lsrb
        lsrb
        lsrb
        andb #$1E
        ldd b,x
        anda #$33
        andb #$33
        std ,y++
        ldb GLYPH_BITS
        andb #15
        lslb
        ldd b,x
        anda #$33
        andb #$33
        std ,y++
        ifdef PHASE4
        dec ROW_COUNT
        bne cache_numeral_row
        else
        cmpy #HUD_NUMERAL_TILES+320
        blo cache_numeral_row
        endc
        rts

        ifdef PHASE4
hud_cached_glyphs
        fcb GLYPH_SPACE,GLYPH_LIFE_TL,GLYPH_LIFE_TR,GLYPH_LIFE_BL,GLYPH_LIFE_BR
        fcb GLYPH_G,GLYPH_A,GLYPH_M,GLYPH_E,GLYPH_O,GLYPH_V,GLYPH_R,$FF
        endc

wall_write_4 macro
        std \1,y
        stx \1+2,y
        endm

project_hud_damage
        ifdef PHASE4
        tst SCORE_DIRTY,u
        beq project_hud_pending
        lbsr project_live_scores
project_hud_pending
        lda HUD_COUNT,u
        beq project_hud_done
        sta DAMAGE_COUNT
        clr HUD_COUNT,u
        leax DIRTY_HUD,u
project_hud_next
        ldb ,x+
        stx DAMAGE_CURSOR
        leax HUD_MARKS,u
        abx
        clr ,x
        clra
        lslb
        rola
        ldx #hud_pixel_offsets
        ldy d,x
        lsra
        rorb
        bsr project_hud_numeral
        ldu OWNER
        ldx DAMAGE_CURSOR
        dec DAMAGE_COUNT
        bne project_hud_next
project_hud_done
        rts
        else
        tst HUD_COUNT,u
        beq project_hud_done
        clr HUD_COUNT,u
        ldx #hud_numeral_positions
project_hud_next
        ldb ,x+
        cmpb #$FF
        beq project_hud_done
        ldy ,x++
        stx DAMAGE_CURSOR
        leax HUD_MARKS,u
        abx
        tst ,x
        beq project_hud_advance
        clr ,x
        bsr project_hud_numeral
        ldu OWNER
project_hud_advance
        ldx DAMAGE_CURSOR
        bra project_hud_next
project_hud_done
        rts
        endc

project_hud_numeral
        ldx #HUD
        abx
        abx
        lda ,x
        ifdef PHASE4
        cmpa #10
        bhs project_hud_non_numeral
        endc
        ldb #32
        mul
        addd #HUD_NUMERAL_TILES
project_hud_cached
        tfr d,u
        pulu d,x
        wall_write_4 0
        pulu d,x
        wall_write_4 160
        pulu d,x
        wall_write_4 320
        pulu d,x
        wall_write_4 480
        pulu d,x
        wall_write_4 640
        pulu d,x
        wall_write_4 800
        pulu d,x
        wall_write_4 960
        pulu d,x
        wall_write_4 1120
        rts
        ifdef PHASE4
project_hud_non_numeral
        ldu #hud_cached_glyphs
        ldb #0
project_hud_find_glyph
        cmpa ,u+
        beq project_hud_extra_tile
        incb
        bra project_hud_find_glyph
project_hud_extra_tile
        lda #32
        mul
        addd #HUD_GLYPH_TILES
        bra project_hud_cached

project_live_scores
        clr SCORE_DIRTY,u
        leau SCORE_CACHE,u
        ldx #HUD+3*14
        ldy #FB_BASE+132+3*1280
        bsr project_score_row
        ldx #HUD+7*14
        ldy #FB_BASE+132+7*1280
        bsr project_score_row
        ldu OWNER
        rts
project_score_row
        ldb #6
        stb RECIPE_COLUMNS
project_score_next
        lda ,x
        cmpa ,u+
        beq project_score_advance
        sta -1,u
        pshs x,u
        ldb #32
        mul
        addd #HUD_NUMERAL_TILES
        lbsr project_hud_cached
        puls x,u
project_score_advance
        leax 2,x
        leay 4,y
        dec RECIPE_COLUMNS
        bne project_score_next
        rts
        endc

        ifndef PHASE4
hud_numeral_pos macro
        fcb \1*7+\2
        fdb FB_BASE+132+\1*1280+\2*4
        endm

hud_numeral_positions
        hud_numeral_pos 3,0
        hud_numeral_pos 3,1
        hud_numeral_pos 3,2
        hud_numeral_pos 3,3
        hud_numeral_pos 3,4
        hud_numeral_pos 3,5
        hud_numeral_pos 7,0
        hud_numeral_pos 7,1
        hud_numeral_pos 7,2
        hud_numeral_pos 7,3
        hud_numeral_pos 7,4
        hud_numeral_pos 7,5
        hud_numeral_pos 16,0
        hud_numeral_pos 21,0
        fcb $FF
        endc

project_wall_rows
        ldx #WALL_STATE
        ldb a,x
        lslb
        lsla
        ldx #wall_origins
        ldy a,x
        cmpa #4
        bhs project_wall_horizontal
        ldx #wall_vertical_sources
        ldu b,x
        lda #16
        sta ROW_COUNT
project_wall_v_row
        pulu d,x
        wall_write_4 0
        wall_write_4 2560
        wall_write_4 5120
        wall_write_4 7680
        wall_write_4 10240
        wall_write_4 12800
        wall_write_4 15360
        wall_write_4 17920
        wall_write_4 20480
        wall_write_4 23040
        wall_write_4 25600
        wall_write_4 28160
        wall_write_4 30720
        leay 160,y
        dec ROW_COUNT
        bne project_wall_v_row
        rts

project_wall_horizontal
        ldx #wall_horizontal_sources
        ldu b,x
        lda #8
        sta ROW_COUNT
project_wall_h_row
        pulu d,x
        wall_write_4 0
        wall_write_4 8
        wall_write_4 16
        wall_write_4 24
        wall_write_4 32
        wall_write_4 40
        wall_write_4 48
        wall_write_4 56
        wall_write_4 64
        wall_write_4 72
        wall_write_4 80
        wall_write_4 88
        wall_write_4 96
        wall_write_4 104
        wall_write_4 112
        pulu d,x
        wall_write_4 4
        wall_write_4 12
        wall_write_4 20
        wall_write_4 28
        wall_write_4 36
        wall_write_4 44
        wall_write_4 52
        wall_write_4 60
        wall_write_4 68
        wall_write_4 76
        wall_write_4 84
        wall_write_4 92
        wall_write_4 100
        wall_write_4 108
        wall_write_4 116
        leay 160,y
        dec ROW_COUNT
        lbne project_wall_h_row
        rts

hydrate_game
        lbsr cache_hud_numerals
        lda #BLOCK_ICE
        ldy #ODD_ICE_TILE
        lbsr cache_odd_block
        lda #BLOCK_DIAMOND
        ldy #ODD_DIAMOND_TILE
        lbsr cache_odd_block
        ifdef PHASE4
        lda ACT_NUMBER
        deca
        else
        clra
        endc
        lbsr stage_gameplay_palette
        ifdef PHASE4
        lbsr round_hud
        endc
        lda #FB_A_PAGE
        lbsr map_back
        lbsr hydrate_back
        lda #$A0
        lbsr seed_guard
        inc FB_BACK_ID
        lda #FB_B_PAGE
        lbsr map_back
        bsr hydrate_back
        lda #$B0
        lbra seed_guard

hydrate_back
        lbsr init_owner
        ldx #FB_BASE
        ldd #0
hydrate_clear
        std ,x++
        std ,x++
        std ,x++
        std ,x++
        cmpx #FB_GUARD
        blo hydrate_clear
        clr INIT_CELL
hydrate_grid
        lda INIT_CELL
        lbsr project_game_cell
        inc INIT_CELL
        lda INIT_CELL
        cmpa #GRID_SIZE
        blo hydrate_grid
        clr INIT_CELL
hydrate_wall
        lda INIT_CELL
        lbsr project_wall
        inc INIT_CELL
        lda INIT_CELL
        cmpa #4
        blo hydrate_wall
        clr INIT_CELL
hydrate_corner
        lda INIT_CELL
        lsla
        ldx #wall_corners
        ldy a,x
        ldx #WALL_CORNER
        lda #8
        lbsr wall_rows_4bytes
        inc INIT_CELL
        lda INIT_CELL
        cmpa #4
        blo hydrate_corner
        clr INIT_CELL
hydrate_hud
        ldb INIT_CELL
        clra
        lslb
        rola
        ldx #HUD
        ldu d,x
        tfr u,d
        cmpa #GLYPH_SPACE
        beq hydrate_hud_next
        lda INIT_CELL
        clrb
hydrate_hud_row
        cmpa #7
        blo hydrate_hud_glyph
        suba #7
        incb
        bra hydrate_hud_row
hydrate_hud_glyph
        adda #33
        lbsr draw_text_glyph
hydrate_hud_next
        inc INIT_CELL
        lda INIT_CELL
        cmpa #HUD_SIZE
        blo hydrate_hud
        lbra frame_compose

wall_corners
        fdb FB_BASE+4,FB_BASE+128,FB_BASE+34564,FB_BASE+34688
        endc
