init_game
        ldx #PHASE2_STATE_START
game_clear_dp
        clr ,x+
        cmpx #PHASE3_STATE_END
        blo game_clear_dp
        ldx #ACTORS
game_clear_actors
        clr ,x+
        cmpx #ACTORS+SLOTS*ACTOR_BYTES
        blo game_clear_actors
        ldd #MAZE_DEFAULT_SEED
        std MAZE_SEED
phase3_seed_ready
        lbsr maze_generate
phase3_maze_ready
        lda #DIR_DOWN
        sta PLAYER_DIR
        lda #6
        sta RESERVE_EGGS
        lda #3
        sta LIVES
        lbsr hud_init
        lbsr game_actors
        lbra hydrate_game

game_step
        lbsr input_scan
        tst PLAYER_PUSH
        beq game_step_effects
        dec PLAYER_PUSH
game_step_effects
        tst POPUP_TICKS
        beq game_step_break
        dec POPUP_TICKS
game_step_break
        lbsr break_update
        lbsr wall_update
        lbsr bonus_update
        bsr player_step
        lbsr slide_update
        lbsr hud_update_counts
        lbra game_actors

player_step
        lda PLAYER_X
        ora PLAYER_Y
        bita #15
        bne player_off_center
        lda REQUEST_DIR
        cmpa #DIR_NONE
        beq player_push_check
        sta PLAYER_DIR
player_push_check
        lda PLAYER_DIR
        sta GAME_DIR
        ldd PLAYER_X
        lbsr game_pixel_cell
        lbsr game_neighbor
        tst INPUT_PUSH_EDGE
        lbne game_push
        tsta
        bne player_idle
        tst SLIDE_KIND
        beq player_start_walk
        lda REQUEST_DIR
        cmpa SLIDE_DIR
        beq player_start_walk
        ldd NEIGHBOR_X
        lbsr game_block_pixels
        ldx #SLIDE_X
        bsr game_overlap
        bcs player_idle
player_start_walk
        lda REQUEST_DIR
        cmpa #DIR_NONE
        beq player_idle
        bra player_try_move
player_off_center
        lda REQUEST_DIR
        cmpa #DIR_NONE
        beq player_idle
        ldb PLAYER_X
        andb #15
        beq player_vertical_lane
        cmpa #DIR_LEFT
        bhs player_direction
        cmpb #4
        bls player_correct_left
        cmpb #12
        bhs player_correct_right
        bra player_follow_lane
player_correct_left
        lda #DIR_LEFT
        bra player_direction
player_correct_right
        lda #DIR_RIGHT
        bra player_direction
player_vertical_lane
        cmpa #DIR_LEFT
        blo player_direction
        ldb PLAYER_Y
        andb #15
        cmpb #4
        bls player_correct_up
        cmpb #12
        bhs player_correct_down
player_follow_lane
        lda PLAYER_DIR
        bra player_try_move
player_correct_up
        lda #DIR_UP
        bra player_direction
player_correct_down
        lda #DIR_DOWN
player_direction
        sta PLAYER_DIR
player_try_move
        lsla
        ldx #game_vectors
        leax a,x
        ldd PLAYER_X
        adda ,x
        addb 1,x
        tst SLIDE_KIND
        beq player_accept
        ldx #SLIDE_X
        bsr game_overlap
        bcs player_idle
player_accept
        std PLAYER_X
        inc PLAYER_WALK
player_idle
        rts

game_overlap
        pshs d
        suba ,x
        cmpa #16
        blo overlap_y
        cmpa #241
        blo overlap_no
overlap_y
        subb 1,x
        cmpb #16
        blo overlap_yes
        cmpb #241
        blo overlap_no
overlap_yes
        orcc #1
        puls d,pc
overlap_no
        andcc #$FE
        puls d,pc

game_pixel_cell
        lsra
        lsra
        lsra
        lsra
        lsrb
        lsrb
        lsrb
        lsrb
        std GAME_X
        rts

game_neighbor
        lda GAME_DIR
        lsla
        ldx #game_vectors
        leax a,x
        ldd GAME_X
        adda ,x
        cmpa #15
        bhs neighbor_wall
        addb 1,x
        cmpb #13
        bhs neighbor_wall
        std NEIGHBOR_X
        exg a,b
        lbsr maze_cell_index
        stb NEIGHBOR_INDEX
        ldx #GRID
        abx
        lda ,x
        rts
neighbor_wall
        lda #BLOCK_EDGE
        rts

game_push
        cmpa #BLOCK_EDGE
        lbeq wall_start
        cmpa #BLOCK_ICE
        beq push_object
        cmpa #BLOCK_EGG_FLASH
        beq push_object
        cmpa #BLOCK_DIAMOND
        bne push_done
push_object
        sta PUSH_KIND
        stb PUSH_CELL
        ldd NEIGHBOR_X
        std GAME_X
        lda #8
        sta PLAYER_PUSH
        bsr game_neighbor
        bne push_backed
        tst SLIDE_KIND
        bne push_done
        lda PUSH_KIND
        sta SLIDE_KIND
        cmpa #BLOCK_DIAMOND
        bne push_slide_position
        lbsr bonus_cancel
        clr BONUS_PAID
push_slide_position
        ldd GAME_X
        lbsr game_block_pixels
        std SLIDE_X
        lda GAME_DIR
        sta SLIDE_DIR
        ldb PUSH_CELL
        clra
        bra game_set_cell
push_backed
        lda PUSH_KIND
        cmpa #BLOCK_DIAMOND
        beq push_done
        tst BREAK_TICKS
        bne push_done
        sta BREAK_KIND
        ldb PUSH_CELL
        stb BREAK_CELL
        lda #24
        sta BREAK_TICKS
        lda #BLOCK_BREAK_0
        bra game_set_cell
push_done
        rts

game_set_cell
        ldx #GRID
        abx
        sta ,x
        tfr b,a
        lbra queue_cell

slide_update
        tst SLIDE_KIND
        beq slide_done
        lda #3
        sta SLIDE_STEPS
        lda SLIDE_DIR
        sta GAME_DIR
slide_pixel
        lda SLIDE_X
        ora SLIDE_Y
        bita #15
        bne slide_take_step
        ldd SLIDE_X
        lbsr game_pixel_cell
        lbsr game_neighbor
        bne slide_land
        ldd NEIGHBOR_X
        bsr game_block_pixels
        ldx #PLAYER_X
        lbsr game_overlap
        bcs slide_land
slide_take_step
        tst SLIDE_STEPS
        beq slide_done
        lda SLIDE_DIR
        lsla
        ldx #game_vectors
        leax a,x
        ldd SLIDE_X
        adda ,x
        addb 1,x
        std SLIDE_X
        dec SLIDE_STEPS
        bra slide_pixel
slide_land
        ldd GAME_X
        exg a,b
        lbsr maze_cell_index
        lda SLIDE_KIND
        clr SLIDE_KIND
        pshs a
        lbsr game_set_cell
        puls a
        cmpa #BLOCK_DIAMOND
        lbeq bonus_check
slide_done
        rts

game_block_pixels
        lsla
        lsla
        lsla
        lsla
        lslb
        lslb
        lslb
        lslb
        rts

game_vectors
        fdb $00FF,$0001,$FF00,$0100

break_update
        lda BREAK_TICKS
        beq break_done
        deca
        sta BREAK_TICKS
        ldb BREAK_CELL
        ldx #break_frames
        lda a,x
        beq break_done
        lbpl game_set_cell
        clra
        lbsr game_set_cell
        lda BREAK_KIND
        cmpa #BLOCK_EGG_FLASH
        beq break_egg_score
        ldx #points_ice
        lbra score_add
break_egg_score
        dec RESERVE_EGGS
        lda BREAK_CELL
        sta POPUP_CELL
        lda #SPRITE_SCORE_500
        sta POPUP_SPRITE
        lda #45
        sta POPUP_TICKS
        ldx #points_egg
        lbra score_add
break_done
        rts

break_frames
        fcb $FF,0,0,BLOCK_BREAK_7,0,0,BLOCK_BREAK_6,0,0
        fcb BLOCK_BREAK_5,0,0,BLOCK_BREAK_4,0,0,BLOCK_BREAK_3,0,0
        fcb BLOCK_BREAK_2,0,0,BLOCK_BREAK_1,0,0

wall_start
        tst WALL_TICKS
        bne wall_done
        lda #24
        sta WALL_TICKS
        lda #8
        sta PLAYER_PUSH
        lda PLAYER_DIR
        eora #2
        sta WALL_SIDE
        lda #1
        bra wall_project_intent
wall_update
        lda WALL_TICKS
        beq wall_done
        deca
        sta WALL_TICKS
        beq wall_project_intent
        bita #3
        bne wall_done
        anda #4
        beq wall_first_phase
        lda #2
        bra wall_project_intent
wall_first_phase
        lda #1
wall_project_intent
        ldx #WALL_STATE
        ldb WALL_SIDE
        sta b,x
        tfr b,a
        lbra queue_wall
wall_done
        rts

bonus_check
        tst BONUS_PAID
        lbne bonus_done
        ldx #GRID
        ldy #BONUS_CELLS
        clrb
bonus_find_diamonds
        lda ,x+
        cmpa #BLOCK_DIAMOND
        bne bonus_scan_next
        stb ,y+
        cmpy #BONUS_CELLS+3
        beq bonus_check_line
bonus_scan_next
        incb
        cmpb #GRID_SIZE
        blo bonus_find_diamonds
        rts
bonus_check_line
        lda BONUS_CELLS+1
        suba BONUS_CELLS
        ldb BONUS_CELLS+2
        subb BONUS_CELLS+1
        pshs b
        cmpa ,s+
        lbne bonus_done
        cmpa #1
        beq bonus_horizontal
        cmpa #15
        bne bonus_done
        lda BONUS_CELLS
bonus_vertical_column
        cmpa #15
        blo bonus_vertical_test
        suba #15
        bra bonus_vertical_column
bonus_vertical_test
        tsta
        beq bonus_wall
        cmpa #14
        beq bonus_wall
        bra bonus_interior
bonus_horizontal
        lda BONUS_CELLS
bonus_horizontal_column
        cmpa #15
        blo bonus_horizontal_test
        suba #15
        bra bonus_horizontal_column
bonus_horizontal_test
        cmpa #13
        bhs bonus_done
        lda BONUS_CELLS
        cmpa #15
        blo bonus_wall
        cmpa #12*15
        bhs bonus_wall
bonus_interior
        lda #SPRITE_SCORE_10000
        ldx #points_interior
        bra bonus_award
bonus_wall
        lda #SPRITE_SCORE_5000
        ldx #points_wall
bonus_award
        sta POPUP_SPRITE
        lda BONUS_CELLS+1
        sta POPUP_CELL
        lda #48
        sta POPUP_TICKS
        sta BONUS_TICKS
        lda #1
        sta BONUS_STUN
        sta BONUS_PAID
        pshs x
        bsr bonus_dirty
        puls x
        lbra score_add
bonus_cancel
        tst BONUS_TICKS
        beq bonus_done
        clr BONUS_TICKS
        bra bonus_dirty
bonus_update
        tst BONUS_TICKS
        beq bonus_done
        dec BONUS_TICKS
        lda BONUS_TICKS
        anda #7
        cmpa #7
        beq bonus_dirty
        tsta
        bne bonus_done
        tst BONUS_TICKS
        bne bonus_done
bonus_dirty
        lda BONUS_CELLS
        lbsr queue_cell
        lda BONUS_CELLS+1
        lbsr queue_cell
        lda BONUS_CELLS+2
        lbra queue_cell
bonus_done
        rts

score_add
        andcc #$FE
        lda SCORE_1P+2
        adca 2,x
        daa
        sta SCORE_1P+2
        lda SCORE_1P+1
        adca 1,x
        daa
        sta SCORE_1P+1
        lda SCORE_1P
        adca ,x
        daa
        sta SCORE_1P
        bcc score_compare
        lda #$99
        sta SCORE_1P
        sta SCORE_1P+1
        sta SCORE_1P+2
score_compare
        lbsr state_scope
        ldd SCORE_1P
        cmpd SCORE_HI
        bhi score_new_high
        blo score_render
        lda SCORE_1P+2
        cmpa SCORE_HI+2
        bls score_render
score_new_high
        ldd SCORE_1P
        std SCORE_HI
        lda SCORE_1P+2
        sta SCORE_HI+2
        ldy #SCORE_HI
        ldb #7*7
        bsr hud_score
score_render
        ldy #SCORE_1P
        ldb #3*7
        bsr hud_score
        lbra core_scope

points_ice
        fcb $00,$00,$30
points_egg
        fcb $00,$05,$00
points_interior
        fcb $01,$00,$00
points_wall
        fcb $00,$50,$00

hud_init
        ldx #HUD
        ldd #GLYPH_SPACE*256+3
hud_blank
        std ,x++
        cmpx #HUD+HUD_SIZE*2
        blo hud_blank
        ldy #hud_labels
hud_label_row
        ldb ,y+
        cmpb #$FF
        beq hud_init_done
        clra
        lslb
        rola
        ldx #HUD
        leax d,x
hud_label_char
        ldd ,y++
        tsta
        bmi hud_label_end
        std ,x++
        bra hud_label_char
hud_label_end
        leay -1,y
        bra hud_label_row
hud_init_done
        rts

hud_update_counts
        lbsr state_scope
        lda LIVES
        adda #GLYPH_0
        ldb #16*7
        bsr hud_cell
        lda RESERVE_EGGS
        adda #GLYPH_0
        ldb #21*7
        bsr hud_cell
        lbra core_scope

hud_score
        lda #3
        pshs a
hud_score_pair
        lda ,y+
        lsra
        lsra
        lsra
        lsra
        adda #GLYPH_0
        bsr hud_score_digit
        lda -1,y
        anda #15
        adda #GLYPH_0
        bsr hud_score_digit
        dec ,s
        bne hud_score_pair
        puls a,pc

hud_score_digit
        bsr hud_cell
        incb
        rts

hud_cell
        ldx #HUD
        abx
        abx
        cmpa ,x
        beq hud_cell_done
        sta ,x
        lda #1
        ldx #OWNER_A+HUD_MARKS
        abx
        sta ,x
        ldx #OWNER_B+HUD_MARKS
        abx
        sta ,x
        sta OWNER_A+HUD_COUNT
        sta OWNER_B+HUD_COUNT
hud_cell_done
        rts

hud_labels
        fcb 2*7,GLYPH_1,6,GLYPH_P,6,$FF
        fcb 3*7,GLYPH_0,3,GLYPH_0,3,GLYPH_0,3,GLYPH_0,3,GLYPH_0,3,GLYPH_0,3,$FF
        fcb 6*7,GLYPH_H,6,GLYPH_I,6,$FF
        fcb 7*7,GLYPH_0,3,GLYPH_0,3,GLYPH_0,3,GLYPH_0,3,GLYPH_0,3,GLYPH_0,3,$FF
        fcb 10*7,GLYPH_2,6,GLYPH_P,6,$FF
        fcb 11*7,GLYPH_0,3,GLYPH_0,3,GLYPH_0,3,GLYPH_0,3,GLYPH_0,3,GLYPH_0,3,$FF
        fcb 14*7,GLYPH_L,6,GLYPH_I,6,GLYPH_V,6,GLYPH_E,6,GLYPH_S,6,$FF
        fcb 16*7,GLYPH_3,3,$FF
        fcb 20*7,GLYPH_B,6,GLYPH_E,6,GLYPH_E,6,GLYPH_S,6,$FF
        fcb 21*7,GLYPH_6,3,$FF
        fcb 24*7,GLYPH_A,6,GLYPH_C,6,GLYPH_T,6,GLYPH_SPACE,6,GLYPH_1,3,$FF
        fcb $FF

game_actors
        ldu #SLOT_SLIDE
        clr ,u
        ldb SLIDE_KIND
        beq game_player_actor
        cmpb #BLOCK_EGG_FLASH
        bne game_slide_art
        ldb #BLOCK_ICE
game_slide_art
        lda #KIND_BLOCK
        std ,u
        ldd SLIDE_X
        bsr game_actor_position
game_player_actor
        ldu #SLOT_PLAYER
        lda PLAYER_DIR
        lsla
        ldb PLAYER_PUSH
        beq game_walk_art
        adda #SPRITE_PENGO_PUSH_UP_0
        bra game_player_art
game_walk_art
        adda #SPRITE_PENGO_WALK_UP_0
        ldb PLAYER_WALK
game_player_art
        bitb #4
        beq game_player_frame
        inca
game_player_frame
        tfr a,b
        lda #KIND_SPARSE
        std ,u
        ldd PLAYER_X
        bsr game_actor_position
        ldu #SLOT_POPUP
        clr ,u
        tst POPUP_TICKS
        beq game_actors_done
        lda #KIND_SPARSE
        ldb POPUP_SPRITE
        std ,u
        lda POPUP_CELL
        lbsr grid_cell_address
        stx 2,u
game_actors_done
        rts

game_actor_position
        lsra
        bcc game_actor_even
        pshs a
        lda ,u
        ora #KIND_ODD
        sta ,u
        puls a
game_actor_even
        pshs a
        lda #160
        mul
        addd #FB_BASE+1288
        tfr d,x
        puls b
        abx
        stx 2,u
        rts
