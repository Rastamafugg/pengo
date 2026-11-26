init_game
        ldx #PHASE2_STATE_START
game_clear_dp
        clr ,x+
        ifdef PHASE4
        cmpx #PHASE4_STATE_END
        else
        cmpx #PHASE3_STATE_END
        endc
        blo game_clear_dp
        ldx #ACTORS
game_clear_actors
        clr ,x+
        cmpx #ACTORS+SLOTS*ACTOR_BYTES
        blo game_clear_actors
        ldd #MAZE_DEFAULT_SEED
        std MAZE_SEED
phase3_seed_ready
        ifdef PHASE6
        clr BONUS_PHASE
        lbsr cache_hud_numerals
        lda #BLOCK_ICE
        ldy #ODD_ICE_TILE
        lbsr cache_odd_block
        lda #BLOCK_DIAMOND
        ldy #ODD_DIAMOND_TILE
        lbsr cache_odd_block
        lbsr P6_INIT_GAME_VEC
        lbra P6_BOOT_TITLE_VEC
        endc
        ifdef PHASE4
        lbsr round_new_game
        else
        lbsr maze_generate
phase3_maze_ready
        lda #DIR_DOWN
        sta PLAYER_DIR
        lda #6
        sta RESERVE_EGGS
        lda #3
        sta LIVES
        lbsr hud_init
        endc
        lbsr game_actors
        lbra hydrate_game

game_step
        lbsr input_scan
        ifdef PHASE4
        ifndef PHASE5
        clr AUDIO_PENDING_MUSIC
        clr AUDIO_PENDING_SFX_A
        clr AUDIO_PENDING_SFX_B
        endc
        tst POPUP_DELAY
        beq game_popup_ready
        dec POPUP_DELAY
game_popup_ready
        tst ROUND_MODE
        lbne round_step
        endc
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
        ifdef PHASE4
        lbsr round_active_step
game_present
        endc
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
        ifdef PHASE4
        ldb #SFX_A_SLIDE
        stb AUDIO_PENDING_SFX_A
        endc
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
        ifdef PHASE4
        ldb #SFX_A_BREAK
        stb AUDIO_PENDING_SFX_A
        cmpa #BLOCK_EGG_FLASH
        bne push_break_cue_done
        ldb #SFX_B_EGG_BREAK
        stb AUDIO_PENDING_SFX_B
push_break_cue_done
        endc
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
        ifdef PHASE4
        lbeq bee_sweep
        else
        beq slide_done
        endc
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
        ifdef PHASE4
        pshs d
        lbsr bee_sweep
        puls d
        lda #SFX_A_LAND
        sta AUDIO_PENDING_SFX_A
        endc
        ldd GAME_X
        exg a,b
        lbsr maze_cell_index
        lda SLIDE_KIND
        clr SLIDE_KIND
        pshs a
        lbsr game_set_cell
        puls a
        ifdef PHASE4
        pshs a
        lbsr bee_crush
        puls a
        endc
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
        ifdef PHASE4
        dec BEES_ALIVE
        endc
        lda BREAK_CELL
        sta POPUP_CELL
        lda #SPRITE_SCORE_500
        sta POPUP_SPRITE
        lda #45
        sta POPUP_TICKS
        ifdef PHASE4
        lda #2
        sta POPUP_DELAY
        endc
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
        ifdef PHASE4
        lda #SFX_A_WALL
        sta AUDIO_PENDING_SFX_A
        endc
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
        lbne bonus_done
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
        lbhs bonus_done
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
        ifdef PHASE5
        ldb #MUSIC_DIAMOND
        stb AUDIO_PENDING_MUSIC
        endc
        lda BONUS_CELLS+1
        sta POPUP_CELL
        ifdef PHASE6
        clr BONUS_PHASE
        lda #121
        sta POPUP_TICKS
        sta BONUS_TICKS
        else
        lda #48
        sta POPUP_TICKS
        sta BONUS_TICKS
        endc
        ifdef PHASE4
        lda #2
        sta POPUP_DELAY
        endc
        lda #1
        sta BONUS_STUN
        sta BONUS_PAID
        pshs x
        bsr bonus_dirty
        puls x
        lbra score_add
bonus_cancel
        ifdef PHASE6
        clr BONUS_PHASE
        endc
        tst BONUS_TICKS
        beq bonus_done
        clr BONUS_TICKS
        ifdef PHASE5
        lda #SFX_B_STOP
        sta AUDIO_PENDING_SFX_B
        endc
        bra bonus_dirty
bonus_update
        ifdef PHASE6
        tst BONUS_PHASE
        beq bonus_update_flash
        tst AUDIO_SLOTS+2*AUDIO_SLOT_BYTES
        lbne bonus_done
        clr BONUS_PHASE
        ldb #SFX_B_STOP
        stb AUDIO_PENDING_SFX_B
        bra bonus_dirty
bonus_update_flash
        tst BONUS_TICKS
        beq bonus_done
        dec BONUS_TICKS
        lda BONUS_TICKS
        bne bonus_flash_check
        inc BONUS_PHASE
        ldb #SFX_B_DIAMOND
        stb AUDIO_PENDING_SFX_B
        bra bonus_flash_check
        else
        tst BONUS_TICKS
        beq bonus_done
        dec BONUS_TICKS
        lda BONUS_TICKS
        ifdef PHASE5
        cmpa #16
        beq bonus_cue_count
        tsta
        bne bonus_flash_check
        ldb #SFX_B_STOP
        bra bonus_cue_store
bonus_cue_count
        ldb #SFX_B_DIAMOND
bonus_cue_store
        stb AUDIO_PENDING_SFX_B
        endc
        endc
bonus_flash_check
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
        ifdef PHASE4
        tst EXTRA_LIFE
        bne score_high_compare
        lda SCORE_1P
        ifdef PHASE6
        ldb #3
        tst OPT_EXTRA_LIFE
        beq score_extra_thresh
        ldb #5
score_extra_thresh
        pshs b
        cmpa ,s+
        else
        cmpa #3
        endc
        blo score_high_compare
        inc EXTRA_LIFE
        inc LIVES
        ifdef PHASE5
        lda #SFX_A_BONUS
        sta AUDIO_PENDING_SFX_A
        endc
score_high_compare
        endc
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
        ifdef PHASE4
        ldx #HUD+7*14
        bsr hud_score_fast
        else
        ldb #7*7
        bsr hud_score
        endc
score_render
        ldy #SCORE_1P
        ifdef PHASE4
        ldx #HUD+3*14
        bsr hud_score_fast
        lda #1
        sta OWNER_A+SCORE_DIRTY
        sta OWNER_B+SCORE_DIRTY
        else
        ldb #3*7
        bsr hud_score
        endc
        lbra core_scope

        ifdef PHASE4
hud_score_fast_pair macro
        lda ,y+
        tfr a,b
        lsra
        lsra
        lsra
        lsra
        andb #15
        sta \1,x
        stb \1+2,x
        endm
hud_score_fast
        hud_score_fast_pair 0
        hud_score_fast_pair 4
        hud_score_fast_pair 8
        rts
        endc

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
        ifdef PHASE4
        lbra round_hud
        else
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
        endc

        ifndef PHASE4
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
        endc

hud_cell
        ldx #HUD
        abx
        abx
        cmpa ,x
        beq hud_cell_done
        sta ,x
        ifdef PHASE4
        pshs b
        stb DAMAGE_ITEM
        ldu #OWNER_A
        bsr hud_queue_owner
        ldb DAMAGE_ITEM
        ldu #OWNER_B
        bsr hud_queue_owner
        puls b,pc
        else
        lda #1
        ldx #OWNER_A+HUD_MARKS
        abx
        sta ,x
        ldx #OWNER_B+HUD_MARKS
        abx
        sta ,x
        sta OWNER_A+HUD_COUNT
        sta OWNER_B+HUD_COUNT
        endc
hud_cell_done
        rts

        ifdef PHASE4
hud_queue_owner
        leax HUD_MARKS,u
        abx
        tst ,x
        bne hud_cell_done
        inc ,x
        ldb HUD_COUNT,u
        leax DIRTY_HUD,u
        abx
        lda DAMAGE_ITEM
        sta ,x
        inc HUD_COUNT,u
        rts
        endc

hud_labels
        fcb 2*7,GLYPH_1,6,GLYPH_P,6,$FF
        fcb 3*7,GLYPH_0,3,GLYPH_0,3,GLYPH_0,3,GLYPH_0,3,GLYPH_0,3,GLYPH_0,3,$FF
        fcb 6*7,GLYPH_H,6,GLYPH_I,6,$FF
        fcb 7*7,GLYPH_0,3,GLYPH_0,3,GLYPH_0,3,GLYPH_0,3,GLYPH_0,3,GLYPH_0,3,$FF
        ifndef PHASE4
        fcb 10*7,GLYPH_2,6,GLYPH_P,6,$FF
        fcb 11*7,GLYPH_0,3,GLYPH_0,3,GLYPH_0,3,GLYPH_0,3,GLYPH_0,3,GLYPH_0,3,$FF
        else
        ifdef PHASE6
        fcb 10*7,GLYPH_2,6,GLYPH_P,6,$FF
        fcb 11*7,GLYPH_0,3,GLYPH_0,3,GLYPH_0,3,GLYPH_0,3,GLYPH_0,3,GLYPH_0,3,$FF
        endc
        endc
        fcb 14*7,GLYPH_L,6,GLYPH_I,6,GLYPH_V,6,GLYPH_E,6,GLYPH_S,6,$FF
        fcb 16*7,GLYPH_3,3,$FF
        fcb 20*7,GLYPH_B,6,GLYPH_E,6,GLYPH_E,6,GLYPH_S,6,$FF
        fcb 21*7,GLYPH_6,3,$FF
        fcb 24*7,GLYPH_A,6,GLYPH_C,6,GLYPH_T,6,GLYPH_SPACE,6,GLYPH_1,3,$FF
        fcb $FF

game_actors
        ifdef PHASE4
        lda #1
        sta STRIP_SAFE
        lbsr bee_actors
        endc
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
        ifdef PHASE4
        clr ,u
        lda ROUND_MODE
        cmpa #ROUND_OVER
        beq game_popup_actor
        cmpa #ROUND_REFRESH
        beq game_popup_actor
        cmpa #ROUND_GENERATE
        beq game_popup_actor
        cmpa #ROUND_CLEAR
        bne game_player_death_check
        lda #SPRITE_PENGO_CELEBRATE_0
        ldb ROUND_DELAY
        bra game_player_art
game_player_death_check
        cmpa #ROUND_DEATH
        bne game_player_alive
        lda #SPRITE_PENGO_DEATH_0
        ldb ROUND_DELAY
        lsrb
        bra game_player_art
game_player_alive
        endc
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
game_popup_actor
        ldu #SLOT_POPUP
        clr ,u
        ifdef PHASE4
        tst POPUP_DELAY
        bne game_actors_done
        endc
        tst POPUP_TICKS
        beq game_actors_done
        lda #KIND_SPARSE
        ldb POPUP_SPRITE
        std ,u
        lda POPUP_CELL
        ifdef PHASE4
        lbsr bee_cell_pixels
        bsr game_actor_position
        else
        lbsr grid_cell_address
        stx 2,u
        endc
game_actors_done
        rts

game_actor_position
        ifdef PHASE4
        bsr game_actor_classify
        endc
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

        ifdef PHASE4
game_actor_classify
        pshs d,y
        stu CLASSIFY_SLOT
        tfr u,d
        subd #ACTORS
        lsrb
        ldx #ACTOR_POSITIONS
        abx
        ldd ,s
        std ,x
        lsra
        lsra
        lsra
        lsra
        pshs a
        andb #$F0
        lsrb
        lsrb
        lsrb
        ldx #actor_grid_rows
        ldx b,x
        puls b
        abx
        tst ,x
        bne game_actor_solid
        lda ,s
        bita #15
        beq game_actor_flags_y
        tst 1,x
        bne game_actor_solid
game_actor_flags_y
        ldb 1,s
        bitb #15
        beq game_actor_clear
        tst 15,x
        bne game_actor_solid
        bita #15
        beq game_actor_clear
        tst 16,x
        bne game_actor_solid
game_actor_clear
        lda ,u
        ora #KIND_CLEAR
        sta ,u
        bmi game_actor_check_cover
        ldb 1,u
        cmpb #SPRITE_PENGO_PUSH_UP_0
        blo game_actor_check_cover
        cmpb #SPRITE_BEE_WALK_UP_0
        blo game_actor_flags_done
        cmpb #SPRITE_BEE_DIG_UP_0
        bhs game_actor_flags_done
game_actor_check_cover
        ldx #ACTORS
        ldy #ACTOR_POSITIONS
game_actor_previous
        cmpx CLASSIFY_SLOT
        beq game_actor_uncovered
        tst ,x
        beq game_actor_previous_next
        ldb 1,y
        subb 1,s
        addb #15
        cmpb #31
        bhs game_actor_previous_next
        lda ,y
        suba ,s
        adda #16
        cmpa #33
        blo game_actor_flags_done
game_actor_previous_next
        leax ACTOR_BYTES,x
        leay 2,y
        bra game_actor_previous
game_actor_uncovered
        lda ,u
        ora #KIND_FAST
        sta ,u
        bra game_actor_flags_done
game_actor_solid
        clr STRIP_SAFE
game_actor_flags_done
        puls d,y,pc
actor_grid_rows
        fdb GRID,GRID+15,GRID+30,GRID+45,GRID+60,GRID+75,GRID+90
        fdb GRID+105,GRID+120,GRID+135,GRID+150,GRID+165,GRID+180
        endc
