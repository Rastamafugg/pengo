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
        lbsr state_scope
        ldu #OWNER_A
        tst FB_BACK_ID
        beq cold_clear_owner
        ldu #OWNER_B
cold_clear_owner
        leax OWNER_SIZE,u
        stx OWNER
        tfr u,y
cold_clear_byte
        clr ,y+
        cmpy OWNER
        blo cold_clear_byte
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
        ldx #GRID
        ldb DAMAGE_ITEM
        abx
        lda ,x
        pshs a
        lda DAMAGE_ITEM
        lbsr grid_cell_address
        puls a
        lbsr draw_block_at_x
        lbsr state_scope
        ldu OWNER
        dec DAMAGE_COUNT
        bne damage_grid_cell
damage_hud_start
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

frame_render
        lbsr state_scope
        ldu #OWNER_A
        tst FB_BACK_ID
        beq frame_owner
        ldu #OWNER_B
frame_owner
        stu OWNER
        leax OLD_ACTORS+(SLOTS-1)*ACTOR_BYTES,u
        stx SAVE_CURSOR
        leax UNDERLAYS+(SLOTS-1)*128,u
        stx UNDER_CURSOR
        lda #SLOTS
        sta ACTOR_COUNT
frame_restore
        ldu SAVE_CURSOR
        lda ,u
        beq frame_next_restore
        ldy 2,u
        ldx UNDER_CURSOR
        bita #KIND_ODD
        bne frame_restore_odd
        lbsr write_opaque_box
        bra frame_next_restore
frame_restore_odd
        lbsr restore_odd_box
frame_next_restore
        ldd SAVE_CURSOR
        subd #ACTOR_BYTES
        std SAVE_CURSOR
        ldd UNDER_CURSOR
        subd #128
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
        lda #SLOTS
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
        leax 128,x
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
        lda #SLOTS
        sta ACTOR_COUNT
frame_draw
        ldu ACTOR_CURSOR
        ldd ,u
        tsta
        beq frame_next_actor
        bmi frame_draw_block
        ldx 2,u
        anda #KIND_ODD
        beq frame_draw_even
        lda #3
frame_draw_even
        exg a,b
        lbsr sparse_blit_16x16
        bra frame_next_actor
frame_draw_block
        ldx 2,u
        tfr b,a
        lbsr draw_block_at_x
frame_next_actor
        ldx ACTOR_CURSOR
        leax ACTOR_BYTES,x
        stx ACTOR_CURSOR
        dec ACTOR_COUNT
        bne frame_draw
frame_publish
        orcc #$50
        inc FB_RENDER_PENDING
        andcc #$EF
frame_render_end
        rts
