round_new_game
        ifdef PHASE6
        jmp P6_INIT_GAME_VEC
        else
        lda #1
        sta ACT_NUMBER
        lda #3
        sta LIVES
        jsr hud_init
        bsr round_configure
        jsr maze_generate
        bra round_reveal_start
        endc

round_configure
        lda ACT_NUMBER
        deca
        asla
        asla
        ldx #round_acts
        leax a,x
        lda ,x
        sta BEES_ALIVE
        sta RESERVE_EGGS
        ldd 1,x
        ifdef PHASE6
        incb
        subb OPT_DIFFICULTY
        endc
        std BEE_LIMIT
        ldx #BEES
round_discard_actors
        clr ,x+
        cmpx #BEES+4*BEE_BYTES
        blo round_discard_actors
        clra
        clrb
        std ROUND_TICKS
        std FLEE_CLOCK
        std REVEAL_TICKS
        sta CLEAR_AWARD
        sta BONUS_PAID
        rts

round_acts
        fcb 6,3,11,0,6,3,11,0,8,3,11,0,8,3,11,0
        fcb 8,4,10,0,8,4,10,0,8,4,10,0,10,4,10,0
        fcb 10,4,9,0,10,4,9,0,10,4,9,0,12,4,9,0
        fcb 12,4,8,0,12,4,8,0,12,4,8,0,12,4,8,0

round_reveal_start
        lda #DIR_DOWN
        sta PLAYER_DIR
        lda #ROUND_REVEAL
        sta ROUND_MODE
        ifdef PHASE6
        lda #161
        else
        lda #128
        endc
        sta ROUND_DELAY
        sta REVEAL_TICKS
        ifdef PHASE5
        lda #MUSIC_READY|AUDIO_MUSIC_FORCE
        else
        lda #MUSIC_READY
        endc
        sta AUDIO_PENDING_MUSIC
        rts

round_step
        lda ROUND_MODE
        deca
        asla
        ldx #round_dispatch
        jsr [a,x]
        jmp game_present

round_dispatch
        fdb round_reveal,round_death,round_clear,round_refresh
        fdb round_over,round_retry,round_generate

round_reveal
        bsr round_egg_pulse
        ifdef PHASE6
        tst ROUND_DELAY
        beq round_reveal_audio
        dec ROUND_DELAY
        bne round_wait
round_reveal_audio
        tst AUDIO_SLOTS
        bne round_wait
        else
        dec ROUND_DELAY
        bne round_wait
        endc
        clr ROUND_MODE
        ifdef PHASE5
        lda #MUSIC_GAMEPLAY|AUDIO_MUSIC_FORCE
        else
        lda #MUSIC_GAMEPLAY
        endc
        sta AUDIO_PENDING_MUSIC
        jmp bee_step
round_wait
        rts

round_active_step
        ldd ROUND_TICKS
        addd #1
        beq round_clock_limit
        std ROUND_TICKS
round_clock_limit
        ldd FLEE_CLOCK
        addd #1
        std FLEE_CLOCK
        bsr round_egg_pulse
        jsr bee_step
        clr BONUS_STUN
        jsr bee_collide
        tst ROUND_MODE
        bne round_wait
        lda BEES_ALIVE
        ora SLIDE_KIND
        ora BREAK_TICKS
        bne round_wait
        lbra round_start_clear

round_egg_pulse
        lda REVEAL_TICKS
        beq round_wait
        dec REVEAL_TICKS
        bita #15
        bne round_wait
        lda REVEAL_VISIBLE
        eora #1
        sta REVEAL_VISIBLE
        ldb #0
round_egg_scan
        ldx #GRID
        abx
        lda ,x
        cmpa #BLOCK_EGG_FLASH
        bne round_egg_next
        pshs b
        tfr b,a
        jsr queue_cell
        puls b
round_egg_next
        incb
        cmpb #GRID_SIZE
        blo round_egg_scan
        rts

round_start_death
        lda #ROUND_DEATH
        sta ROUND_MODE
        ifdef PHASE6
        lda #161
        else
        lda #70
        endc
        sta ROUND_DELAY
        lda #MUSIC_DEATH
        sta AUDIO_PENDING_MUSIC
        dec LIVES
        rts

round_death
        jsr break_update
        jsr wall_update
        jsr bonus_update
        jsr slide_update
        clr BONUS_STUN
        ifdef PHASE6
        tst ROUND_DELAY
        beq round_death_audio
        dec ROUND_DELAY
        bne round_wait
round_death_audio
        tst AUDIO_SLOTS
        bne round_wait
        tst SLIDE_KIND
        beq round_death_settled
        rts
        else
        dec ROUND_DELAY
        bne round_wait
        tst SLIDE_KIND
        beq round_death_settled
        inc ROUND_DELAY
        rts
        endc
round_death_settled
        clr POPUP_TICKS
        ldx #BEES
round_reset_bees
        clr BEE_MODE,x
        leax BEE_BYTES,x
        cmpx #BEES+4*BEE_BYTES
        blo round_reset_bees
        tst LIVES
        beq round_game_over
        jsr maze_player_spawn
        lda #DIR_DOWN
        sta PLAYER_DIR
        clr PLAYER_PUSH
        ifdef PHASE6
        jmp P6_ENTER_READY_VEC
        else
        lda #ROUND_RETRY
        sta ROUND_MODE
        lda #54
        sta ROUND_DELAY
        lda #MUSIC_READY
        sta AUDIO_PENDING_MUSIC
        rts
        endc
round_game_over
        lda #ROUND_OVER
        sta ROUND_MODE
        ifdef PHASE6
        lda #120
        sta ROUND_DELAY
        endc
        lda #MUSIC_GAME_OVER
        sta AUDIO_PENDING_MUSIC
        rts

round_retry
        ifdef PHASE6
        tst ROUND_DELAY
        beq round_retry_audio
        dec ROUND_DELAY
        lbne round_wait
round_retry_audio
        tst AUDIO_SLOTS
        lbne round_wait
        else
        dec ROUND_DELAY
        lbne round_wait
        endc
        clr ROUND_MODE
        ifdef PHASE5
        lda #MUSIC_GAMEPLAY|AUDIO_MUSIC_FORCE
        else
        lda #MUSIC_GAMEPLAY
        endc
        sta AUDIO_PENDING_MUSIC
        lda BEES_ALIVE
        suba RESERVE_EGGS
        lbls round_wait
        sta BEE_REMAINING
        ldu #BEES
        ldy #round_spawn_cells
round_spawn_next
        ldb ,y+
        bmi round_spawn_check_end
round_spawn_check
        ldx #GRID
        abx
        tst ,x
        bne round_spawn_next
        tfr b,a
        jsr bee_cell_pixels
        std BEE_X,u
        suba PLAYER_X
        adda #31
        cmpa #63
        bhs round_spawn_ready
        subb PLAYER_Y
        addb #31
        cmpb #63
        blo round_spawn_next
round_spawn_ready
        lda BEE_REMAINING
        anda #3
        sta BEE_DIR,u
        eora #4
        sta BEE_INTENT,u
        jsr bee_resume_walk
        leau BEE_BYTES,u
        dec BEE_REMAINING
        bne round_spawn_next
round_spawn_done
        rts
round_spawn_check_end
        cmpb #$FF
        bne round_spawn_check
        rts
round_spawn_cells
        fcb 0,194,14,180,2,192,12,182,30,164,44,150,32,162,42,152,$FF

round_start_clear
        lda #ROUND_CLEAR
        sta ROUND_MODE
        ifdef PHASE6
        lda #209
        else
        lda #100
        endc
        sta ROUND_DELAY
        lda #MUSIC_CLEAR
        sta AUDIO_PENDING_MUSIC
        ldd ROUND_TICKS
        ldx #round_bonus
round_bonus_band
        cmpd ,x++
        blo round_bonus_found
        leax 3,x
        cmpx #round_bonus_end
        blo round_bonus_band
        clr CLEAR_AWARD
        clr CLEAR_AWARD+1
        rts
round_bonus_found
        ldd 1,x
        std CLEAR_AWARD
        ifdef PHASE6
        rts
        else
        ifdef PHASE5
        lda #SFX_A_BONUS
        sta AUDIO_PENDING_SFX_A
        endc
        jmp score_add
        endc
round_bonus
        fdb 1200
        fcb $00,$50,$00
        fdb 1800
        fcb $00,$20,$00
        fdb 2400
        fcb $00,$10,$00
        fdb 3000
        fcb $00,$05,$00
        fdb 3600
        fcb $00,$00,$10
round_bonus_end

round_clear
        jsr bee_clear_effects
        tst POPUP_TICKS
        beq round_clear_delay
        dec POPUP_TICKS
round_clear_delay
        ifdef PHASE6
        tst ROUND_DELAY
        beq round_clear_audio
        dec ROUND_DELAY
        bne round_spawn_done
round_clear_audio
        tst AUDIO_SLOTS
        bne round_spawn_done
        jmp P6_ENTER_TALLY_VEC
        else
        dec ROUND_DELAY
        bne round_spawn_done
        inc ACT_NUMBER
        lda ACT_NUMBER
        cmpa #17
        blo round_begin_refresh
        lda #1
        sta ACT_NUMBER
        bra round_begin_refresh
        endc
round_over
        ifdef PHASE6
        jmp P6_ENTER_OVER_VEC
        else
        tst INPUT_PUSH_EDGE
        beq round_spawn_done
        lda #1
        sta ACT_NUMBER
        lda #3
        sta LIVES
        clr EXTRA_LIFE
        clr SCORE_1P
        clr SCORE_1P+1
        clr SCORE_1P+2
        jsr state_scope
        jsr score_render
        endc
round_begin_refresh
        lbsr round_configure
        jsr maze_begin
        lda #ROUND_GENERATE
        sta ROUND_MODE
        lda #MUSIC_MAZE
        sta AUDIO_PENDING_MUSIC
        rts
round_generate
        lda #8
        sta ROUND_DELAY
round_generate_slice
        jsr maze_generate_step
        bcs round_generate_done
        dec ROUND_DELAY
        bne round_generate_slice
        rts
round_generate_done
        lda #ROUND_REFRESH
        sta ROUND_MODE
        clr REFRESH_CELL
        rts
round_refresh
        ifdef PHASE6
        lda REFRESH_CELL
        cmpa #GRID_SIZE
        bhs round_refresh_done
        endc
        lda #8
        sta ROUND_DELAY
round_refresh_next
        lda REFRESH_CELL
        jsr queue_cell
        inc REFRESH_CELL
        lda REFRESH_CELL
        cmpa #GRID_SIZE
        beq round_refresh_done
        dec ROUND_DELAY
        bne round_refresh_next
        rts
round_refresh_done
        ifdef PHASE6
        tst AUDIO_SLOTS
        lbne round_wait
        endc
        lda ACT_NUMBER
        deca
        jsr stage_gameplay_palette
        jmp round_reveal_start

round_hud
        jsr state_scope
        lda BEES_ALIVE
        ldb #21*7
        bsr round_hud_decimal
        lda ACT_NUMBER
        ldb #24*7+4
        bsr round_hud_decimal
        lda LIVES
        cmpa BEE_HUD_CACHE
        beq round_hud_game_over
        sta BEE_HUD_CACHE
        tsta
        beq round_hud_no_lives
        deca
round_hud_no_lives
        ldy #round_life_icons
        ldb #16*7
        bsr round_hud_life_row
        ldb #17*7
        bsr round_hud_life_row
round_hud_game_over
        lda ROUND_MODE
        cmpa #ROUND_OVER
        beq round_hud_compare_over
        clra
round_hud_compare_over
        cmpa OVER_HUD_CACHE
        beq round_hud_done
        sta OVER_HUD_CACHE
        ldy #round_over_label
        ifdef PHASE6
        ldb #12*7
        bsr round_hud_over_row
        ldb #13*7
        else
        ldb #11*7
        bsr round_hud_over_row
        ldb #12*7
        endc
        bsr round_hud_over_row
round_hud_done
        jmp core_scope

round_hud_decimal
        cmpa #10
        bhs round_hud_tens
        pshs a
        lda #GLYPH_SPACE
        bra round_hud_write_tens
round_hud_tens
        suba #10
        pshs a
        lda #GLYPH_1
round_hud_write_tens
        jsr hud_cell
        puls a
        incb
        jmp hud_cell

round_hud_life_row
        pshs a
        pshs a
        ldx #3
        pshs x
round_hud_icon
        ldx ,y++
        lda 2,s
        beq round_hud_icon_blank
        dec 2,s
        bra round_hud_icon_write
round_hud_icon_blank
        ldx #GLYPH_SPACE*256+GLYPH_SPACE
round_hud_icon_write
        pshs x
        lda ,s+
        jsr hud_cell
        incb
        lda ,s+
        jsr hud_cell
        incb
        dec 1,s
        bne round_hud_icon
        leas 3,s
        puls a,pc
round_life_icons
        fcb GLYPH_LIFE_TL,GLYPH_LIFE_TR,GLYPH_LIFE_TL,GLYPH_LIFE_TR,GLYPH_LIFE_TL,GLYPH_LIFE_TR
        fcb GLYPH_LIFE_BL,GLYPH_LIFE_BR,GLYPH_LIFE_BL,GLYPH_LIFE_BR,GLYPH_LIFE_BL,GLYPH_LIFE_BR
round_hud_over_row
        lda #4
        pshs a
round_hud_over_next
        lda ,y+
        pshs a
        lda ROUND_MODE
        cmpa #ROUND_OVER
        puls a
        beq round_hud_over_draw
        lda #GLYPH_SPACE
round_hud_over_draw
        jsr hud_cell
        incb
        dec ,s
        bne round_hud_over_next
        puls a,pc
round_over_label
        fcb GLYPH_G,GLYPH_A,GLYPH_M,GLYPH_E,GLYPH_O,GLYPH_V,GLYPH_E,GLYPH_R
