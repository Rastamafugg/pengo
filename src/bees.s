bee_step
        ldu #BEES
        lda BEE_LIMIT
        sta BEE_REMAINING
bee_next
        lda BEE_MODE,u
        asla
        ldx #bee_dispatch
        jsr [a,x]
        leau BEE_BYTES,u
        dec BEE_REMAINING
        bne bee_next
        rts

bee_dispatch
        fdb bee_hatch_start,bee_walk,bee_hatch,bee_dig,bee_stun_tick
        fdb bee_squash_tick,bee_carried,bee_walk,bee_shrink

bee_hatch_start
        tst RESERVE_EGGS
        beq bee_no_hatch
        ldx #GRID
        clrb
bee_egg_scan
        lda ,x+
        cmpa #BLOCK_EGG_FLASH
        beq bee_egg_found
        incb
        cmpb #GRID_SIZE
        blo bee_egg_scan
bee_no_hatch
        rts
bee_egg_found
        pshs b,u
        clra
        jsr game_set_cell
        puls a,u
        bsr bee_cell_pixels
        std BEE_X,u
        dec RESERVE_EGGS
        lda #BEE_HATCH
        sta BEE_MODE,u
        lda #20
        sta BEE_TICKS,u
        lda #SPRITE_BEE_HATCH_0
        sta BEE_ART,u
        jsr maze_random
        anda #7
        sta BEE_INTENT,u
        anda #3
        sta BEE_DIR,u
        lda #SFX_B_HATCH
        sta AUDIO_PENDING_SFX_B
        rts

bee_cell_pixels
        clrb
bee_cell_row
        cmpa #15
        blo bee_cell_column
        suba #15
        incb
        bra bee_cell_row
bee_cell_column
        jmp game_block_pixels

bee_hatch
        dec BEE_TICKS,u
        bne bee_return
        inc BEE_ART,u
        lda BEE_ART,u
        cmpa #SPRITE_BEE_HATCH_5
        bhi bee_resume_walk
        lda #20
        sta BEE_TICKS,u
bee_return
        rts

bee_resume_walk
        lda #BEE_WALK
        sta BEE_MODE,u
        clr BEE_PHASE,u
        clr BEE_TICKS,u
        bra bee_walk_art

bee_walk
        lbsr bee_try_stun
        bcs bee_return
        ldb BEE_PERIOD
        lda BEE_MODE,u
        cmpa #BEE_FLEE
        bne bee_move_start
        ldb #7
bee_move_start
        stb BEE_ORDER
        lda BEE_PHASE,u
        adda #10
bee_move_compare
        cmpa BEE_ORDER
        blo bee_store_phase
        suba BEE_ORDER
        sta BEE_PHASE,u
        bsr bee_move_pixel
        bcs bee_return
        lda BEE_PHASE,u
        cmpa BEE_ORDER
        bhs bee_move_compare
        bra bee_walk_art
bee_store_phase
        sta BEE_PHASE,u
bee_walk_art
        lda BEE_DIR,u
        asla
        adda #SPRITE_BEE_WALK_UP_0
        ldb BEE_X,u
        orb BEE_Y,u
        bitb #4
        beq bee_store_art
        inca
bee_store_art
        sta BEE_ART,u
        rts

bee_move_pixel
        lda BEE_X,u
        ora BEE_Y,u
        bita #15
        bne bee_continue
        ldd BEE_X,u
        jsr game_pixel_cell
        lbsr bee_at_alignment
        bcs bee_no_move
bee_continue
        lda BEE_DIR,u
        asla
        ldx #game_vectors
        leax a,x
        ldd BEE_X,u
        adda ,x
        addb 1,x
        tst SLIDE_KIND
        beq bee_accept_pixel
        std NEIGHBOR_X
        suba SLIDE_X
        adda #15
        cmpa #31
        bhs bee_accept_saved
        subb SLIDE_Y
        addb #15
        cmpb #31
        blo bee_no_move
bee_accept_saved
        ldd NEIGHBOR_X
bee_accept_pixel
        std BEE_X,u
        andcc #$FE
        rts
bee_no_move
        orcc #1
        rts

bee_at_alignment
        lda BEE_MODE,u
        cmpa #BEE_FLEE
        beq bee_flee_direction
        ldd ROUND_TICKS
        cmpd #ROUND_HURRY_TICKS
        bhs bee_start_flee
        lda BEES_ALIVE
        cmpa #2
        bhi bee_normal_direction
        blo bee_final_clock
        clr FLEE_CLOCK
        bra bee_normal_direction
bee_final_clock
        lda FLEE_CLOCK
        cmpa #3
        blo bee_normal_direction
bee_start_flee
        lda #BEE_FLEE
        sta BEE_MODE,u
        jsr maze_random
        anda #3
        sta BEE_INTENT,u
        ifdef PHASE5
        lda #MUSIC_GAMEPLAY
        sta AUDIO_PENDING_MUSIC
        endc
        lda #SFX_B_FLEE
        sta AUDIO_PENDING_SFX_B
bee_flee_direction
        lda BEE_INTENT,u
        asla
        ldx #bee_corners
        ldd a,x
        cmpd BEE_X,u
        bne bee_target_direction
        lda #BEE_SHRINK
        sta BEE_MODE,u
        lda #120
        sta BEE_TICKS,u
        lda #SPRITE_BEE_HATCH_5
        sta BEE_ART,u
        bra bee_no_move

bee_normal_direction
        lda BEE_INTENT,u
        bita #4
        bne bee_chase
        jsr maze_random
        anda #3
        bra bee_choose
bee_chase
        ldd PLAYER_X
bee_target_direction
        suba BEE_X,u
        ldx #DIR_RIGHT
        bcc bee_measure_x
        nega
        leax -1,x
bee_measure_x
        stx BEE_FIRST_DIR-1
        ldx #DIR_DOWN
        subb BEE_Y,u
        bcc bee_measure_y
        negb
        leax -1,x
bee_measure_y
        stb BEE_CHEW_DIR
        cmpa BEE_CHEW_DIR
        blo bee_aim_y
        lda BEE_FIRST_DIR
        bra bee_choose
bee_aim_y
        tfr x,d
        tfr b,a
bee_choose
        sta BEE_FIRST_DIR
        sta GAME_DIR
        lda #4
        sta BEE_TRIALS
        lda #DIR_NONE
        sta BEE_CHEW_DIR
bee_try_dir
        jsr game_neighbor
        beq bee_direction_open
        cmpa #BLOCK_ICE
        bne bee_next_dir
        lda BEE_CHEW_DIR
        cmpa #DIR_NONE
        bne bee_next_dir
        lda GAME_DIR
        sta BEE_CHEW_DIR
        cmpa BEE_FIRST_DIR
        bne bee_next_dir
        lda BEE_MODE,u
        cmpa #BEE_FLEE
        beq bee_start_dig
        jsr maze_random
        bita #3
        beq bee_start_dig
bee_next_dir
        lda GAME_DIR
        inca
        anda #3
        sta GAME_DIR
        dec BEE_TRIALS
        bne bee_try_dir
        lda BEE_CHEW_DIR
        cmpa #DIR_NONE
        lbeq bee_no_move
        sta GAME_DIR
        jsr game_neighbor
bee_start_dig
        lda GAME_DIR
        sta BEE_DIR,u
        ldb NEIGHBOR_INDEX
        stb BEE_TARGET,u
        ldb BEE_MODE,u
        stb BEE_CELL,u
        lda #BEE_DIG
        sta BEE_MODE,u
        lda #36
        sta BEE_TICKS,u
        bsr bee_dig_art
        lbra bee_no_move
bee_direction_open
        lda GAME_DIR
        sta BEE_DIR,u
        andcc #$FE
        rts

bee_dig
        dec BEE_TICKS,u
        bne bee_dig_art
        ldb BEE_TARGET,u
        ldx #GRID
        abx
        lda ,x
        cmpa #BLOCK_ICE
        bne bee_dig_resume
        pshs u
        clra
        jsr game_set_cell
        puls u
bee_dig_resume
        lda BEE_CELL,u
        sta BEE_MODE,u
        jmp bee_walk_art
bee_dig_art
        lda BEE_DIR,u
        asla
        adda #SPRITE_BEE_DIG_UP_0
        ldb BEE_TICKS,u
        cmpb #20
        bhs bee_dig_frame
        adda #SPRITE_BEE_BREAK_UP_0-SPRITE_BEE_DIG_UP_0
bee_dig_frame
        bitb #4
        lbeq bee_store_art
        inca
        lbra bee_store_art

bee_try_stun
        tst BONUS_STUN
        bne bee_start_stun
        lda WALL_TICKS
        cmpa #24
        bne bee_not_stunned
        lda WALL_SIDE
        ldx #bee_wall_position
        ldb a,x
        lsra
        cmpb a,u
        bne bee_not_stunned
bee_start_stun
        ldd BEE_X,u
        adda #8
        addb #8
        anda #$F0
        andb #$F0
        std BEE_X,u
        lda #BEE_STUN
        sta BEE_MODE,u
        lda #120
        sta BEE_TICKS,u
        lda #SPRITE_BEE_STUNNED_0
        sta BEE_ART,u
        lda #SFX_B_STUN
        sta AUDIO_PENDING_SFX_B
        orcc #1
        rts
bee_not_stunned
        andcc #$FE
        rts
bee_wall_position
        fcb 0,224,0,192
bee_corners
        fdb $0000,$E000,$00C0,$E0C0

bee_stun_tick
        dec BEE_TICKS,u
        lbeq bee_resume_walk
        lda #SPRITE_BEE_STUNNED_0
        ldb BEE_TICKS,u
        bitb #8
        lbeq bee_store_art
        inca
        lbra bee_store_art

bee_squash_tick
        dec BEE_TICKS,u
        bne bee_squash_art
        clr BEE_MODE,u
        rts
bee_squash_art
        lda BEE_DIR,u
        asla
        adda #SPRITE_BEE_SQUASHED_UP_0
        ldb BEE_TICKS,u
        bitb #4
        lbeq bee_store_art
        inca
        lbra bee_store_art

bee_clear_effects
        ldu #BEES
bee_clear_next
        lda BEE_MODE,u
        cmpa #BEE_SQUASH
        bne bee_clear_advance
        bsr bee_squash_tick
bee_clear_advance
        leau BEE_BYTES,u
        cmpu #BEES+4*BEE_BYTES
        blo bee_clear_next
        rts

bee_shrink
        dec BEE_TICKS,u
        beq bee_escape
        ldb BEE_TICKS,u
        lda #SPRITE_BEE_HATCH_0
bee_shrink_shape
        subb #20
        blo bee_shrink_frame
        inca
        bra bee_shrink_shape
bee_shrink_frame
        lbra bee_store_art
bee_escape
        clr BEE_MODE,u
        dec BEES_ALIVE
        rts

bee_sweep
        ldu #BEES
bee_sweep_next
        lda BEE_MODE,u
        cmpa #BEE_CARRIED
        beq bee_carried_position
        cmpa #BEE_WALK
        beq bee_sweep_test
        cmpa #BEE_DIG
        beq bee_sweep_test
        cmpa #BEE_STUN
        beq bee_sweep_test
        cmpa #BEE_FLEE
        bne bee_sweep_advance
bee_sweep_test
        ldd BEE_X,u
        ldx #SLIDE_X
        jsr game_overlap
        bcc bee_sweep_advance
        lda #BEE_CARRIED
        sta BEE_MODE,u
bee_carried_position
        ldd SLIDE_X
        std BEE_X,u
bee_sweep_advance
        leau BEE_BYTES,u
        cmpu #BEES+4*BEE_BYTES
        blo bee_sweep_next
bee_carried
        rts

bee_crush
        clr BEE_CRUSH_COUNT
        ldu #BEES
bee_crush_next
        lda BEE_MODE,u
        cmpa #BEE_CARRIED
        bne bee_crush_advance
        lda SLIDE_DIR
        sta BEE_DIR,u
        bsr bee_kill
        inc BEE_CRUSH_COUNT
bee_crush_advance
        leau BEE_BYTES,u
        cmpu #BEES+4*BEE_BYTES
        blo bee_crush_next
        ldb BEE_CRUSH_COUNT
        beq bee_carried
        lda #SFX_B_CRUSH
        sta AUDIO_PENDING_SFX_B
        decb
        addb #SPRITE_SCORE_400
        stb POPUP_SPRITE
        lda BEE_CRUSH_COUNT
        deca
        ldb #3
        mul
        ldx #bee_crush_points
        leax d,x
        ldd SLIDE_X
        bra bee_award

bee_crush_points
        fcb $00,$04,$00,$00,$16,$00,$00,$32,$00,$00,$64,$00
bee_squash_points
        fcb $00,$01,$00

bee_kill
        dec BEES_ALIVE
        lda #BEE_SQUASH
        sta BEE_MODE,u
        lda #18
        sta BEE_TICKS,u
        jmp bee_squash_art

bee_collide
        ldu #BEES
bee_contact_next
        lda BEE_MODE,u
        cmpa #BEE_STUN
        beq bee_contact_test
        cmpa #BEE_WALK
        beq bee_contact_test
        cmpa #BEE_FLEE
        beq bee_contact_test
        cmpa #BEE_DIG
        bne bee_contact_advance
bee_contact_test
        ldd BEE_X,u
        suba PLAYER_X
        adda #10
        cmpa #21
        bhs bee_contact_advance
        subb PLAYER_Y
        addb #10
        cmpb #21
        bhs bee_contact_advance
        lda BEE_MODE,u
        cmpa #BEE_STUN
        lbne round_start_death
        lda PLAYER_DIR
        sta BEE_DIR,u
        bsr bee_kill
        lda #SFX_B_SQUASH
        sta AUDIO_PENDING_SFX_B
        lda #SPRITE_SCORE_100
        sta POPUP_SPRITE
        ldx #bee_squash_points
        ldd BEE_X,u
bee_award
        pshs x
        jsr game_pixel_cell
        exg a,b
        jsr maze_cell_index
        stb POPUP_CELL
        lda #45
        sta POPUP_TICKS
        lda #2
        sta POPUP_DELAY
        puls x
        jmp score_add
bee_contact_advance
        leau BEE_BYTES,u
        cmpu #BEES+4*BEE_BYTES
        blo bee_contact_next
        rts

bee_actors
        ldy #BEES
        ldu #ACTORS
bee_actor_next
        clr ,u
        lda BEE_MODE,y
        beq bee_actor_advance
        cmpa #BEE_CARRIED
        beq bee_actor_advance
        cmpa #BEE_SQUASH
        bne bee_actor_draw
        ldx #BEES
bee_squash_overlap
        pshs y
        cmpx ,s++
        beq bee_actor_draw
        lda BEE_MODE,x
        cmpa #BEE_SQUASH
        bne bee_squash_overlap_next
        ldd BEE_X,x
        cmpd BEE_X,y
        bne bee_squash_overlap_next
        lda BEE_ART,x
        cmpa BEE_ART,y
        beq bee_actor_advance
bee_squash_overlap_next
        leax BEE_BYTES,x
        bra bee_squash_overlap
bee_actor_draw
        lda #KIND_SPARSE
        ldb BEE_ART,y
        std ,u
        ldd BEE_X,y
        jsr game_actor_position
bee_actor_advance
        leay BEE_BYTES,y
        leau ACTOR_BYTES,u
        cmpy #BEES+4*BEE_BYTES
        blo bee_actor_next
        rts
