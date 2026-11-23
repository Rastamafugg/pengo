init_fixture
        ldx #PHASE2_STATE_START
fixture_clear_dp
        clr ,x+
        cmpx #PHASE2_STATE_END
        blo fixture_clear_dp
        ldx #fixture_grid
        ldy #GRID
fixture_copy_grid
        lda ,x+
        sta ,y+
        cmpy #GRID+GRID_SIZE
        blo fixture_copy_grid
        lda #FB_A_PAGE
        lbsr map_back
        lda #SCREEN_GAMEPLAY_START
        lbsr render_cold_screen
        lda #$A0
        lbsr seed_guard
        lda #FB_B_PAGE
        lbsr map_back
        inc FB_BACK_ID
        lda #SCREEN_GAMEPLAY_START
        lbsr render_cold_screen
        lda #$B0
        lbra seed_guard

FIXTURE_CELL equ 12*15+14
FIXTURE_HUD equ 3*7+4

fixture_step
        lda FB_SIM_SEQ+1
        bita #1
        bne fixture_move
        bita #2
        bne fixture_place
        ldd #BLOCK_EMPTY*256+GLYPH_0
        bra fixture_damage
fixture_place
        ldd #BLOCK_ICE*256+GLYPH_8
fixture_damage
        sta GRID+FIXTURE_CELL
        stb HUD+FIXTURE_HUD*2
        lda #6
        sta HUD+FIXTURE_HUD*2+1
        lda #FIXTURE_CELL
        lbsr queue_cell
        lda #FIXTURE_HUD
        lbsr queue_hud
fixture_move
        ldx #fixture_actors
        ldy #ACTORS
fixture_copy_actors
        ldd ,x++
        std ,y++
        ldd ,x++
        pshs d
        ldb FB_SIM_SEQ+1
        andb #3
        clra
        addd ,s++
        std ,y++
        cmpy #ACTORS+SLOTS*ACTOR_BYTES
        blo fixture_copy_actors
        rts

fixture_actors
        fcb KIND_SPARSE,SPRITE_BEE_WALK_DOWN_0
        fdb FB_BASE+196*160+123
        fcb KIND_SPARSE+KIND_ODD,SPRITE_BEE_WALK_UP_0
        fdb FB_BASE+200*160+125
        fcb KIND_SPARSE,SPRITE_BEE_WALK_LEFT_0
        fdb FB_BASE+192*160+127
        fcb KIND_SPARSE,SPRITE_BEE_WALK_RIGHT_1
        fdb FB_BASE+198*160+130
        fcb KIND_BLOCK,BLOCK_ICE
        fdb FB_BASE+190*160+128
        fcb KIND_SPARSE,SPRITE_PENGO_WALK_DOWN_1
        fdb FB_BASE+194*160+126
