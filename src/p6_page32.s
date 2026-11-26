        pragma nodollarlocal,6809
        include "dp.inc"
        include "pengo-resident-symbols.inc"
        include "pengo-p6low-symbols.inc"
        include "pengo-phase6-polish.inc"
        include "pengo-phase6-tracks.inc"

        org $E000
        setdp $00

; Fixed entry vectors from p6_low.s ($E000..$E014)
        lbra p6_main_tick               ; $E000
        lbra p6_enter_unused            ; $E003
        lbra p6_init_game               ; $E006
        lbra p6_enter_ready             ; $E009
        lbra p6_enter_tally             ; $E00C
        lbra p6_enter_over              ; $E00F
        lbra p6_boot_title              ; $E012

        include "pengo-phase6-sprites.inc"

P6_SUB_TITLE        equ 0
P6_SUB_CURTAIN      equ 1
P6_SUB_DEMO         equ 2
P6_SUB_THANKS       equ 3
P6_SUB_RANK_VIEW    equ 4
P6_SUB_OPTIONS      equ 5
P6_SUB_KEYBINDS     equ 6
P6_SUB_READY        equ 7
P6_SUB_HYDRATE      equ 8
P6_SUB_TALLY        equ 9
P6_SUB_INTERMISSION equ 10
P6_SUB_RANK_ENTRY   equ 11
P6_SUB_GAME_OVER    equ 12
P6_SUB_TITLE_ATTRACT equ 13
P6_SUB_CREDITS       equ 14

P6_LOAD_COLD        equ 1
P6_LOAD_CLEAR       equ 2
P6_LOAD_GRID        equ 3
P6_LOAD_PAINT       equ 4
P6_LOAD_OWNER       equ 5
P6_LOAD_WALLS       equ 6
P6_LOAD_HUD         equ 7
P6_LOAD_PAINT_BODY  equ 8
P6_LOAD_PAINT_KEYS  equ 9
P6_LOAD_CACHE       equ 10
P6_LOAD_RANK_ROWS   equ 11

p6_enter_unused
        rts

; ---------------------------------------------------------------------------
; Boot initialization & synchronous initial Title render (IRQs disabled)
; ---------------------------------------------------------------------------
p6_init_game
        lda #1
        sta OPT_DIFFICULTY
        sta ACT_NUMBER
        clr OPT_EXTRA_LIFE
        ldx #KEY_BIND
        leay p6_default_binds,pcr
        ldb #5
p6_init_bind
        lda ,y+
        sta ,x+
        decb
        bne p6_init_bind

        ; Initialize 5 ranking entries: 20,000 / Act 1 / AAA, KKK, III, RRR, SSS
        ldx #P6_RANK_TABLE
        leay p6_default_names,pcr
        ldb #5
p6_init_rank_row
        lda #$02
        sta ,x+
        clr ,x+
        clr ,x+
        lda #1
        sta ,x+
        lda ,y+
        sta ,x+
        lda ,y+
        sta ,x+
        lda ,y+
        sta ,x+
        decb
        bne p6_init_rank_row

        lda #$02
        sta SCORE_HI
        clr SCORE_HI+1
        clr SCORE_HI+2
        clr SCORE_1P
        clr SCORE_1P+1
        clr SCORE_1P+2
        lda #3
        sta LIVES
        lda #ROUND_PRESENTATION_BASE
        sta ROUND_MODE
        clr P6_SUBMODE
        clr P6_LOAD_PHASE
        clr P6_MENU_SELECT
        clr P6_CAPTURE_STATE
        clr P6_MENU_DIRTY
        clr P6_INT_DIRTY
        rts

p6_default_binds
        fcb 27,35,43,51,59
p6_default_names
        fcb GLYPH_A,GLYPH_A,GLYPH_A
        fcb GLYPH_K,GLYPH_K,GLYPH_K
        fcb GLYPH_I,GLYPH_I,GLYPH_I
        fcb GLYPH_R,GLYPH_R,GLYPH_R
        fcb GLYPH_S,GLYPH_S,GLYPH_S

p6_boot_title
        ldx #P6_TRACK_PREPARE
        stx PHASE6_PTR
        jsr p6_bridge_prepare
        ; Cold RAM is undefined. Clear track/event scratch and actor history
        ; before the first menu tick can resume work or restore old actors.
        ldx #P6_TRACK_OUT
p6_boot_clear_scratch
        clr ,x+
        cmpx #P6_LOGO_B+1
        blo p6_boot_clear_scratch
        ldx #P6_ACTORS
p6_boot_clear_actors
        clr ,x+
        cmpx #P6_OLD_ACTORS_B+24
        blo p6_boot_clear_actors
        ldd #hud_init
        std PHASE6_PTR
        jsr p6_bridge_core
        lda #SCREEN_ATTRACT_MENU
        sta P6_SCREEN_ID
        lda #P6_SUB_TITLE
        sta P6_SUBMODE
        sta P6_NEXT_SUBMODE
        clr FB_BACK_ID
        lda #FB_A_PAGE
        jsr p6_bridge_map_back
        jsr p6_bridge_cold_sync
        lbsr p6_paint_static_screen
        lbsr p6_paint_title_menu
        clr P6_CACHE_SLICE
p6_boot_cache
        ldx #$E006
        stx PHASE6_PTR
        jsr p6_bridge_track
        bne p6_boot_cache
        lda #$A0
        lbsr p6_call_seed_guard
        inc FB_BACK_ID
        lda #FB_B_PAGE
        jsr p6_bridge_map_back
        jsr p6_bridge_cold_sync
        lbsr p6_paint_static_screen
        lbsr p6_paint_title_menu
        lda #$B0
        lbsr p6_call_seed_guard
        clr P6_TIMER
        clr P6_TIMER+1
        clr P6_TITLE_ANIM
        clr P6_TRACK_TIME
        clr P6_TRACK_TIME+1
        rts

p6_call_seed_guard
        ldx #seed_guard
        stx PHASE6_PTR
        lbra p6_bridge_core

; ---------------------------------------------------------------------------
; Entry transitions from gameplay (round.s)
; ---------------------------------------------------------------------------
p6_enter_ready
        lda #ROUND_PRESENTATION_BASE
        sta ROUND_MODE
        lda #1
        sta P6_RETRY_FLAG
        clr P6_START_MUSIC_WAIT
        lda #SCREEN_PLAYER_READY
        ldb #P6_SUB_READY
        lbra p6_start_screen

p6_enter_tally
        lda #ROUND_PRESENTATION_BASE
        sta ROUND_MODE
        clr P6_TALLY_PAID
        ; Convert ROUND_TICKS (60 Hz) to MIN / SEC
        ldd ROUND_TICKS
        clr P6_TALLY_MIN
p6_tally_min_loop
        cmpd #3600
        blo p6_tally_min_done
        subd #3600
        inc P6_TALLY_MIN
        pshs d
        lda P6_TALLY_MIN
        cmpa #9
        puls d
        blo p6_tally_min_loop
        bra p6_tally_sec_max
p6_tally_min_done
        clr P6_TALLY_SEC
p6_tally_sec_loop
        cmpd #60
        blo p6_tally_sec_done
        subd #60
        inc P6_TALLY_SEC
        bra p6_tally_sec_loop
p6_tally_sec_max
        lda #59
        sta P6_TALLY_SEC
p6_tally_sec_done
        ; Band 0..5 from elapsed seconds (if MIN>0 -> band 5)
        lda #5
        tst P6_TALLY_MIN
        bne p6_tally_band_set
        ldb P6_TALLY_SEC
        cmpb #20
        blo p6_band_0
        cmpb #30
        blo p6_band_1
        cmpb #40
        blo p6_band_2
        cmpb #50
        blo p6_band_3
        cmpb #60
        blo p6_band_4
        bra p6_tally_band_set
p6_band_0
        clra
        bra p6_tally_band_set
p6_band_1
        lda #1
        bra p6_tally_band_set
p6_band_2
        lda #2
        bra p6_tally_band_set
p6_band_3
        lda #3
        bra p6_tally_band_set
p6_band_4
        lda #4
p6_tally_band_set
        sta P6_TALLY_BAND
        ; Screen: intermission-act-N if even, else intermission-act-2
        lda ACT_NUMBER
        bita #1
        bne p6_tally_odd_screen
        lsra
        deca
        adda #SCREEN_INTERMISSION_ACT_2
        bra p6_tally_load
p6_tally_odd_screen
        lda #SCREEN_ACT_CLEAR_ODD
p6_tally_load
        ldb #P6_SUB_TALLY
        lbra p6_start_screen

p6_enter_over
        tst ROUND_DELAY
        beq p6_over_thanks
        dec ROUND_DELAY
        lda ROUND_DELAY
        cmpa #90
        bhi p6_over_wait
        tst INPUT_PUSH_EDGE
        bne p6_over_thanks
p6_over_wait
        rts
p6_over_thanks
        lda #ROUND_PRESENTATION_BASE
        sta ROUND_MODE
        ldd #SCREEN_ATTRACT_THANKS*256+P6_SUB_THANKS
        lbra p6_start_screen
p6_over_check_rank
        ; Check if SCORE_1P > 0 and > entry in P6_RANK_TABLE[0..4]
        lda SCORE_1P
        ora SCORE_1P+1
        ora SCORE_1P+2
        beq p6_over_no_qualify
        ldx #P6_RANK_TABLE
        clrb
p6_qualify_loop
        lda SCORE_1P
        cmpa ,x
        bhi p6_qualify_found
        blo p6_qualify_next
        lda SCORE_1P+1
        cmpa 1,x
        bhi p6_qualify_found
        blo p6_qualify_next
        lda SCORE_1P+2
        cmpa 2,x
        bhi p6_qualify_found
p6_qualify_next
        leax 7,x
        incb
        cmpb #5
        blo p6_qualify_loop
p6_over_no_qualify
        lda #$FF
        sta P6_RANK_IDX
        ldd #SCREEN_HIGHSCORE_ENTRY*256+P6_SUB_RANK_VIEW
        lbra p6_start_screen
p6_qualify_found
        stb P6_RANK_IDX
        ; Shift entries 3..idx down to 4..idx+1
        lda #3
p6_shift_row
        cmpa P6_RANK_IDX
        blt p6_shift_done
        pshs a
        ldb #7
        mul
        ldx #P6_RANK_TABLE
        leax d,x
        ldb #7
p6_shift_byte
        lda ,x
        sta 7,x
        leax 1,x
        decb
        bne p6_shift_byte
        puls a
        deca
        bpl p6_shift_row
p6_shift_done
        lda P6_RANK_IDX
        ldb #7
        mul
        ldx #P6_RANK_TABLE
        leax d,x
        lda SCORE_1P
        sta ,x
        lda SCORE_1P+1
        sta 1,x
        lda SCORE_1P+2
        sta 2,x
        lda ACT_NUMBER
        sta 3,x
        lda #GLYPH_A
        sta 4,x
        sta 5,x
        sta 6,x
        sta P6_RANK_INITIALS
        sta P6_RANK_INITIALS+1
        sta P6_RANK_INITIALS+2
        tst P6_RANK_IDX
        bne p6_rank_hi_ok
        ldd SCORE_1P
        std SCORE_HI
        lda SCORE_1P+2
        sta SCORE_HI+2
p6_rank_hi_ok
        clr P6_RANK_CURSOR
        clr P6_RANK_CONFIRMED
        ldd #SCREEN_HIGHSCORE_ENTRY*256+P6_SUB_RANK_ENTRY
        lbra p6_start_screen

; ---------------------------------------------------------------------------
; Main per-frame presentation tick ($E000)
; ---------------------------------------------------------------------------
p6_main_tick
        lda P6_LOAD_PHASE
        lbne p6_load_tick

        lda P6_SUBMODE
        cmpa #P6_SUB_DEMO
        bne p6_tick_clock
        tst P6_EVENT_PENDING
        bne p6_tick_dispatch
p6_tick_clock
        ldd P6_TIMER
        addd #1
        std P6_TIMER
p6_tick_dispatch

        lda P6_SUBMODE
        asla
        ldx #p6_submode_table
        jmp [a,x]

p6_submode_table
        fdb p6_tick_title,p6_tick_curtain,p6_tick_demo,p6_tick_thanks
        fdb p6_tick_rank_view,p6_tick_options,p6_tick_keybinds
        fdb p6_tick_ready,p6_tick_hydrate_idle,p6_tick_tally
        fdb p6_tick_intermission,p6_tick_rank_entry,p6_tick_title,p6_tick_animated_title,p6_tick_credits

p6_tick_hydrate_idle
p6_publish_normal
        lda #1
p6_request_publish
        sta P6_PUBLISH_REQ
        rts

; ---------------------------------------------------------------------------
; Sliced Screen Loader & Board Hydration
; ---------------------------------------------------------------------------
p6_start_screen
        sta P6_SCREEN_ID
        stb P6_NEXT_SUBMODE
        pshs a
        ldx #P6_ACTORS
p6_start_clear_actors
        clr ,x+
        cmpx #P6_OLD_ACTORS_B+24
        blo p6_start_clear_actors
        puls a
        clr P6_LOAD_BUF
        clr P6_MENU_DIRTY
        clr P6_KEY_VALUES_DIRTY
        clr P6_INT_DIRTY
        clr P6_TITLE_ANIM
        clr P6_TIMER
        clr P6_TIMER+1
        clr P6_TRACK_TIME
        clr P6_TRACK_TIME+1
        clr P6_AURORA_CURSOR
        clr P6_AURORA_CURSOR+1
        clr P6_EVENT_A
        clr P6_EVENT_B
        clr P6_EVENT_PENDING
        clr P6_LOGO_A
        clr P6_LOGO_B
        cmpa #$FF
        beq p6_start_black_screen
        lda #P6_LOAD_COLD
        sta P6_LOAD_PHASE
        lda P6_SCREEN_ID
        lbra p6_bridge_cold_init
p6_start_black_screen
        lda #P6_LOAD_CLEAR
        sta P6_LOAD_PHASE
        ldd #FB_BASE
        std P6_FB_CURSOR
        ; Stage attract-title palette into P6_STAGED_PAL
        lda #SCREEN_ATTRACT_TITLE
        jsr p6_bridge_cold_init
        ldd #FB_BASE
        std P6_FB_CURSOR
        rts

p6_start_board_hydrate
        lda #ROUND_PRESENTATION_BASE
        sta ROUND_MODE
        lda #P6_SUB_HYDRATE
        sta P6_SUBMODE
        sta P6_NEXT_SUBMODE
        lda #P6_LOAD_CLEAR
        sta P6_LOAD_PHASE
        clr P6_LOAD_BUF
        ldd #FB_BASE
        std P6_FB_CURSOR
        rts

p6_load_tick
        ldx #p6_load_handlers-2
        lsla
        jmp [a,x]

p6_load_handlers
        fdb p6_load_cold_slice,p6_load_clear_slice,p6_load_grid_slice
        fdb p6_load_paint,p6_hydrate_owner,p6_hydrate_draw_board,p6_hy_hud_now
        fdb p6_load_paint_body,p6_load_paint_keys,p6_load_cache
        fdb p6_load_rank_rows

p6_load_cold_slice
        jsr p6_bridge_cold_slice
        bne p6_load_hold
        ldx #clear_black_row
        stx PHASE6_PTR
        jsr p6_bridge_core
        lda #P6_LOAD_PAINT
        sta P6_LOAD_PHASE
p6_load_hold
        rts

p6_load_paint
        lbsr p6_paint_static_screen
        lda P6_NEXT_SUBMODE
        cmpa #P6_SUB_TITLE
        beq p6_stage_body
        cmpa #P6_SUB_OPTIONS
        beq p6_stage_body
        cmpa #P6_SUB_KEYBINDS
        beq p6_stage_body
        cmpa #P6_SUB_RANK_VIEW
        beq p6_stage_body
        cmpa #P6_SUB_RANK_ENTRY
        bne p6_finish_paint
p6_stage_body
        lda #P6_LOAD_PAINT_BODY
        sta P6_LOAD_PHASE
        rts
p6_load_paint_body
        lda P6_NEXT_SUBMODE
        cmpa #P6_SUB_KEYBINDS
        bne p6_load_body_normal
        lbsr p6_paint_key_labels
        lda #P6_LOAD_PAINT_KEYS
        sta P6_LOAD_PHASE
        rts
p6_load_body_normal
        cmpa #P6_SUB_RANK_VIEW
        beq p6_load_rank_begin
        cmpa #P6_SUB_RANK_ENTRY
        beq p6_load_rank_begin
        lbsr p6_paint_body
        bra p6_finish_paint
p6_load_rank_begin
        clr P6_INT_STEP
        lda #P6_LOAD_RANK_ROWS
        sta P6_LOAD_PHASE
        rts
p6_load_rank_rows
        lda P6_INT_STEP
        sta P6_SLICE_COUNT
        lbsr p6_pr_row_loop
        inc P6_INT_STEP
        lda P6_INT_STEP
        cmpa #5
        blo p6_load_rank_more
        bra p6_finish_paint
p6_load_rank_more
        rts
p6_load_paint_keys
        lbsr p6_paint_key_values
p6_finish_paint
        tst P6_LOAD_BUF
        bne p6_finish_cached
        lda P6_NEXT_SUBMODE
        cmpa #P6_SUB_TITLE
        beq p6_load_cache_begin
        cmpa #P6_SUB_CURTAIN
        beq p6_load_cache_begin
        cmpa #P6_SUB_TITLE_ATTRACT
        beq p6_load_cache_begin
        cmpa #P6_SUB_DEMO
        beq p6_load_cache_begin
p6_finish_cached
        tst P6_LOAD_BUF
        bne p6_load_buf2_done
        lbsr p6_commit_staged_palette
        lda #1
        sta P6_LOAD_BUF
        jsr p6_request_publish
        lda P6_SCREEN_ID
        cmpa #$FF
        beq p6_load_reset_clear
        lda #P6_LOAD_COLD
        sta P6_LOAD_PHASE
        lda P6_SCREEN_ID
        lbra p6_bridge_cold_init
p6_load_reset_clear
        lda #P6_LOAD_CLEAR
        sta P6_LOAD_PHASE
        ldd #FB_BASE
        std P6_FB_CURSOR
        rts
p6_load_buf2_done
        clr P6_LOAD_PHASE
        lda P6_NEXT_SUBMODE
        sta P6_SUBMODE
        clr P6_TIMER
        clr P6_TIMER+1
        lbsr p6_on_screen_entered
        lbra p6_publish_normal

p6_load_cache_begin
        clr P6_CACHE_SLICE
        lda #P6_LOAD_CACHE
        sta P6_LOAD_PHASE
        rts
p6_load_cache
        ldx #$E006
        stx PHASE6_PTR
        jsr p6_bridge_track
        bne p6_load_cache_wait
        lbra p6_finish_cached
p6_load_cache_wait
        rts

p6_load_clear_slice
        jsr p6_clear_fb_slice
        lbne p6_load_hold
        lda #P6_LOAD_PAINT
        ldb P6_NEXT_SUBMODE
        cmpb #P6_SUB_HYDRATE
        bne p6_load_clear_next
        lda #P6_LOAD_OWNER
p6_load_clear_next
        sta P6_LOAD_PHASE
        rts

p6_hydrate_owner
        ldx #init_owner
        stx PHASE6_PTR
        jsr p6_bridge_core
        lda #P6_LOAD_WALLS
        sta P6_LOAD_PHASE
        rts

p6_hydrate_draw_board
        ; Draw the four walls and corners before restoring cells and HUD.
        clr INIT_CELL
p6_hy_wall
        lda INIT_CELL
        ldx #project_wall
        stx PHASE6_PTR
        jsr p6_bridge_core
        inc INIT_CELL
        lda INIT_CELL
        cmpa #4
        blo p6_hy_wall
        clr INIT_CELL
p6_hy_corner
        lda INIT_CELL
        jsr p6_bridge_wall_corner
        inc INIT_CELL
        lda INIT_CELL
        cmpa #4
        blo p6_hy_corner
        lda #P6_LOAD_HUD
        tst P6_RETRY_FLAG
        beq p6_hy_next_phase
        ; Retry restores the retained GRID before projecting the HUD.
        clr INIT_CELL
        lda #P6_LOAD_GRID
p6_hy_next_phase
        clr INIT_CELL
        sta P6_LOAD_PHASE
        rts
p6_load_grid_slice
        ; Repaint retained cells in bounded slices.
        lda #16
        sta P6_SLICE_COUNT
p6_grid_cell_loop
        lda INIT_CELL
        cmpa #GRID_SIZE
        bhs p6_hy_grid_done
        ldx #project_game_cell
        stx PHASE6_PTR
        jsr p6_bridge_core
        inc INIT_CELL
        dec P6_SLICE_COUNT
        bne p6_grid_cell_loop
        rts
p6_hy_grid_done
        clr INIT_CELL
        lda #P6_LOAD_HUD
        sta P6_LOAD_PHASE
        rts
p6_hy_hud_now
        tst INIT_CELL
        bne p6_hy_hud_slice
        tst P6_LOAD_BUF
        bne p6_hy_hud_draw
        ldx #hud_init
        stx PHASE6_PTR
        jsr p6_bridge_core
        lda #$FF
        sta BEE_HUD_CACHE
        sta OVER_HUD_CACHE
p6_hy_hud_draw
        ldx #round_hud
        stx PHASE6_PTR
        jsr p6_bridge_core
        ldx #score_render
        stx PHASE6_PTR
        jsr p6_bridge_core
p6_hy_hud_slice
        jsr p6_draw_hud_slice
        lda INIT_CELL
        cmpa #HUD_SIZE
        blo p6_hy_hud_wait
        lda FB_BACK_ID
        beq p6_hy_guard_a
        lda #$B0
        bra p6_hy_guard_go
p6_hy_guard_a
        lda #$A0
p6_hy_guard_go
        lbsr p6_call_seed_guard
        tst P6_LOAD_BUF
        bne p6_hy_buf2_done
        lda ACT_NUMBER
        deca
        ldx #stage_gameplay_palette
        stx PHASE6_PTR
        jsr p6_bridge_core
        lda #1
        sta P6_LOAD_BUF
        lda #P6_LOAD_CLEAR
        sta P6_LOAD_PHASE
        ldd #FB_BASE
        std P6_FB_CURSOR
        lda #1
        lbra p6_request_publish
p6_hy_buf2_done
        clr P6_LOAD_PHASE
        ; Both buffers A and B hydrated; start gameplay round!
        tst P6_RETRY_FLAG
        bne p6_hy_start_retry
        ldx #round_begin_refresh
        stx PHASE6_PTR
        jsr p6_bridge_core
        bra p6_hy_publish
p6_hy_start_retry
        lda #ROUND_RETRY
        sta ROUND_MODE
        lda #161
        sta ROUND_DELAY
        lda #MUSIC_READY
        sta AUDIO_PENDING_MUSIC
p6_hy_publish
        lda #1
        lbra p6_request_publish
p6_hy_hud_wait
        rts

p6_commit_staged_palette
        ldx #P6_STAGED_PAL
        ldy #NEXT_PALETTE
p6_pal_store
        ldd ,x++
        std ,y++
        cmpy #NEXT_PALETTE+16
        blo p6_pal_store
        lda #1
        sta PALETTE_DIRTY
        rts

; ---------------------------------------------------------------------------
; Post-load triggers
; ---------------------------------------------------------------------------
p6_on_screen_entered
        lda P6_SUBMODE
        cmpa #P6_SUB_TALLY
        beq p6_entered_tally
        cmpa #P6_SUB_RANK_ENTRY
        beq p6_entered_rank
        rts
p6_entered_tally
        tst P6_TALLY_PAID
        bne p6_entered_done
        inc P6_TALLY_PAID
        ldd CLEAR_AWARD
        beq p6_entered_done
        clr P6_SCORE_TMP
        std P6_SCORE_TMP+1
        ldx #P6_SCORE_TMP
        ldy #score_add
        sty PHASE6_PTR
        jsr p6_bridge_core
        lda #SFX_A_BONUS
        sta AUDIO_PENDING_SFX_A
        lda #3
        sta P6_MENU_DIRTY
p6_entered_done
        rts
p6_entered_rank
        lda #MUSIC_RANKING|AUDIO_MUSIC_FORCE
        sta AUDIO_PENDING_MUSIC
        rts

; ---------------------------------------------------------------------------
; Static / Dynamic Screen Painting Dispatch
; ---------------------------------------------------------------------------
p6_paint_static_screen
        lda P6_NEXT_SUBMODE
        cmpa #P6_SUB_TITLE
        beq p6_paint_title
        cmpa #P6_SUB_TITLE_ATTRACT
        lbeq p6_paint_animated_title
        cmpa #P6_SUB_CURTAIN
        lbeq p6_paint_curtain
        cmpa #P6_SUB_DEMO
        lbeq p6_paint_demo
        cmpa #P6_SUB_CREDITS
        lbeq p6_paint_credits
        cmpa #P6_SUB_THANKS
        lbeq p6_paint_thanks
        cmpa #P6_SUB_RANK_VIEW
        lbeq p6_paint_ranking
        cmpa #P6_SUB_OPTIONS
        lbeq p6_paint_options
        cmpa #P6_SUB_KEYBINDS
        lbeq p6_paint_keybinds
        cmpa #P6_SUB_READY
        lbeq p6_paint_ready
        cmpa #P6_SUB_TALLY
        lbeq p6_paint_tally
        cmpa #P6_SUB_RANK_ENTRY
        lbeq p6_paint_ranking
        rts

p6_paint_title
        rts
p6_paint_title_menu
        leay p6_title_menu_rows,pcr
        lda #3
        lbra p6_draw_menu_list
p6_title_menu_rows
        fcb 12,16
        fcb 9,GLYPH_1,GLYPH_S,GLYPH_T,GLYPH_SPACE,GLYPH_S,GLYPH_T,GLYPH_A,GLYPH_R,GLYPH_T
        fcb 15,16
        fcb 7,GLYPH_O,GLYPH_P,GLYPH_T,GLYPH_I,GLYPH_O,GLYPH_N,GLYPH_S
        fcb 18,16
        fcb 7,GLYPH_C,GLYPH_R,GLYPH_E,GLYPH_D,GLYPH_I,GLYPH_T,GLYPH_S
p6_paint_curtain
p6_paint_demo
p6_paint_animated_title
        rts

p6_paint_thanks
        ; attract-thanks pal: 1=white
        ldb #1
        lbsr p6_draw_top_strip
        ldx #P6_THANKS_LINE_1
        lda #P6_THANKS_LENGTH_1
        lbsr p6_clear_glyph_span
        ldx #P6_THANKS_LINE_2
        lda #P6_THANKS_LENGTH_2
        lbra p6_clear_glyph_span

p6_paint_ready
        rts

p6_paint_tally
        lbsr p6_paint_tally_score
        lda LIVES
        beq p6_tally_lives_count
        deca
p6_tally_lives_count
        cmpa #4
        bhs p6_tally_footer
        asla
        pshs a
        tfr a,b
        addb #6
        lda #1
        lbsr p6_cell_addr
        lda #8
        suba ,s
        lbsr p6_clear_glyph_span
        ldb ,s
        addb #6
        lda #2
        lbsr p6_cell_addr
        lda #8
        suba ,s+
        lbsr p6_clear_glyph_span
p6_tally_footer
        ; Act number at row 27 cols 10..11
        lbsr p6_white_color
        ldx #FB_BASE+27*1280+10*4
        lbsr p6_draw_act_num
        ; Draw MIN (row 4 col 19) and SEC (row 4 cols 25..26)
        lbsr p6_white_color
        tfr a,b
        ldx #FB_BASE+4*1280+19*4
        lda P6_TALLY_MIN
        pshs b
        lbsr p6_draw_glyph
        puls b
        ldx #FB_BASE+4*1280+25*4
        lda P6_TALLY_SEC
        lbsr p6_draw_two_digits_zero
        lda P6_TALLY_BAND
        lsla
        adda #6
        ldb #8
        lbsr p6_cell_addr
        ldb #8
p6_tally_highlight_row
        lda #96
p6_tally_highlight_byte
        asl ,x+
        deca
        bne p6_tally_highlight_byte
        leax 64,x
        decb
        bne p6_tally_highlight_row
        rts

p6_paint_tally_score
        bsr p6_white_color
        tfr a,b
        lbra p6_draw_top_strip

p6_white_color
        ldx #P6_STAGED_PAL
        clra
p6_wc_scan
        ldb a,x
        cmpb #$3F
        beq p6_wc_done
        inca
        cmpa #16
        blo p6_wc_scan
        clra
p6_wc_done
        rts

; ---------------------------------------------------------------------------
; Options & Keybinds Painters
; ---------------------------------------------------------------------------
p6_paint_options
        ldb #3
        lbsr p6_draw_top_strip
        lda #4
        ldb #16
        lbsr p6_cell_addr
        leay p6_str_options,pcr
        ldb #2                          ; cyan
        lbra p6_draw_len_str

p6_paint_options_body
        leay p6_options_rows,pcr
        lda #4
        lbsr p6_draw_menu_list
        ; Draw Difficulty value at row 8 col 22
        lda #8
        ldb #22
        lbsr p6_cell_addr
        lda OPT_DIFFICULTY
        ldb #8
        mul
        leay p6_diff_names,pcr
        leay d,y
        clra
        bsr p6_row_color
        lbsr p6_draw_len_str
        ; Draw Extra Life value at row 11 col 22
        lda #11
        ldb #22
        lbsr p6_cell_addr
        lda OPT_EXTRA_LIFE
        ldb #6
        mul
        leay p6_extra_names,pcr
        leay d,y
        lda #1
        bsr p6_row_color
        lbra p6_draw_len_str

p6_row_color
        ldb #3                          ; white
        cmpa P6_MENU_SELECT
        bne p6_rc_done
        ldb #5                          ; yellow selected
p6_rc_done
        rts

p6_str_options
        fcb 7,GLYPH_O,GLYPH_P,GLYPH_T,GLYPH_I,GLYPH_O,GLYPH_N,GLYPH_S
p6_options_rows
        fcb 8,9
        fcb 10,GLYPH_D,GLYPH_I,GLYPH_F,GLYPH_F,GLYPH_I,GLYPH_C,GLYPH_U,GLYPH_L,GLYPH_T,GLYPH_Y
        fcb 11,9
        fcb 10,GLYPH_E,GLYPH_X,GLYPH_T,GLYPH_R,GLYPH_A,GLYPH_SPACE,GLYPH_L,GLYPH_I,GLYPH_F,GLYPH_E
        fcb 14,9
        fcb 8,GLYPH_K,GLYPH_E,GLYPH_Y,GLYPH_B,GLYPH_I,GLYPH_N,GLYPH_D,GLYPH_S
        fcb 18,17
        fcb 4,GLYPH_B,GLYPH_A,GLYPH_C,GLYPH_K

p6_diff_names
        fcb 7,GLYPH_E,GLYPH_A,GLYPH_S,GLYPH_Y,GLYPH_SPACE,GLYPH_SPACE,GLYPH_SPACE
        fcb 7,GLYPH_M,GLYPH_E,GLYPH_D,GLYPH_I,GLYPH_U,GLYPH_M,GLYPH_SPACE
        fcb 7,GLYPH_H,GLYPH_A,GLYPH_R,GLYPH_D,GLYPH_SPACE,GLYPH_SPACE,GLYPH_SPACE
        fcb 7,GLYPH_H,GLYPH_A,GLYPH_R,GLYPH_D,GLYPH_E,GLYPH_S,GLYPH_T
p6_extra_names
        fcb 5,GLYPH_3,GLYPH_0,GLYPH_0,GLYPH_0,GLYPH_0
        fcb 5,GLYPH_5,GLYPH_0,GLYPH_0,GLYPH_0,GLYPH_0

p6_paint_keybinds
        ldb #3
        lbsr p6_draw_top_strip
        lda #4
        ldb #16
        lbsr p6_cell_addr
        leay p6_str_keybinds,pcr
        ldb #2
        lbra p6_draw_len_str

p6_paint_key_labels
        leay p6_keybind_rows,pcr
        lda #7
        lbra p6_draw_menu_list

p6_paint_key_values
        ; Draw current keybind names for rows 0..4 at col 20
        clr P6_SLICE_COUNT
p6_kb_val_loop
        lda P6_SLICE_COUNT
        lsla
        adda #7
        ldb #20
        lbsr p6_cell_addr
        lbsr p6_clear_key_value
        lda P6_SLICE_COUNT
        lbsr p6_row_color
        cmpa P6_MENU_SELECT
        bne p6_kb_draw_name
        tst P6_CAPTURE_STATE
        beq p6_kb_draw_name
        ; Active capture: draw PRESS KEY in red (4)
        ldb #4
        leay p6_str_press_key,pcr
        lbsr p6_draw_len_str
        bra p6_kb_val_next
p6_kb_draw_name
        pshs b
        ldy #KEY_BIND
        lda P6_SLICE_COUNT
        lda a,y                         ; switch id 0..63
        leay p6_key_name_codes,pcr
        lda a,y
        bpl p6_kb_single
        anda #$7F
        lsla
        leay p6_key_names,pcr
        ldy a,y
        puls b
        lbsr p6_draw_len_str
        bra p6_kb_val_next
p6_kb_single
        puls b
        lbsr p6_draw_glyph
p6_kb_val_next
        inc P6_SLICE_COUNT
        lda P6_SLICE_COUNT
        cmpa #5
        blo p6_kb_val_loop
        rts

p6_str_keybinds
        fcb 8,GLYPH_K,GLYPH_E,GLYPH_Y,GLYPH_B,GLYPH_I,GLYPH_N,GLYPH_D,GLYPH_S
p6_str_press_key
        fcb 9,GLYPH_P,GLYPH_R,GLYPH_E,GLYPH_S,GLYPH_S,GLYPH_SPACE,GLYPH_K,GLYPH_E,GLYPH_Y
p6_keybind_rows
        fcb 7,9,5,GLYPH_U,GLYPH_P,GLYPH_SPACE,GLYPH_SPACE,GLYPH_SPACE
        fcb 9,9,5,GLYPH_D,GLYPH_O,GLYPH_W,GLYPH_N,GLYPH_SPACE
        fcb 11,9,5,GLYPH_L,GLYPH_E,GLYPH_F,GLYPH_T,GLYPH_SPACE
        fcb 13,9,5,GLYPH_R,GLYPH_I,GLYPH_G,GLYPH_H,GLYPH_T
        fcb 15,9,5,GLYPH_P,GLYPH_U,GLYPH_S,GLYPH_H,GLYPH_SPACE
        fcb 18,13,14,GLYPH_R,GLYPH_E,GLYPH_S,GLYPH_E,GLYPH_T,GLYPH_SPACE,GLYPH_D,GLYPH_E,GLYPH_F,GLYPH_A,GLYPH_U,GLYPH_L,GLYPH_T,GLYPH_S
        fcb 20,17,4,GLYPH_B,GLYPH_A,GLYPH_C,GLYPH_K

        include "pengo-phase6-keys.inc"

; ---------------------------------------------------------------------------
; Ranking & Initials Entry Painter (highscore-entry pal: 1=cyn,2=yel,3=grn,4=pnk,5=wht,6=red)
; ---------------------------------------------------------------------------
p6_paint_ranking
        lda P6_NEXT_SUBMODE
        cmpa #P6_SUB_RANK_ENTRY
        beq p6_pr_entry_hdr
        rts

p6_pr_entry_hdr
        ; Row 6: qualifying SCORE_1P (col 12..17), ACT (col 21..22), initials (col 28..30)
        ldy #SCORE_1P
        ldb #5                          ; white
        ldx #FB_BASE+6*1280+12*4
        lbsr p6_draw_score_at
        lda #5
        ldx #FB_BASE+6*1280+21*4
        lbsr p6_draw_act_num
        lbra p6_paint_entry_initials
p6_pr_table
        ; Paint 5 rows at screen rows 12, 15, 18, 21, 24
        clr P6_SLICE_COUNT
p6_pr_row_loop
        lda P6_SLICE_COUNT
        ldb #3
        mul
        addb #12                        ; row = 12 + idx*3
        pshs b                          ; 0,s = row
        lda P6_SLICE_COUNT
        ldb #7
        mul
        ldy #P6_RANK_TABLE
        leay d,y
        ldb #3                          ; green
        lda P6_SLICE_COUNT
        cmpa P6_RANK_IDX
        bne p6_pr_col_ok
        ldb #4                          ; pink for qualifying row
p6_pr_col_ok
        pshs b,y                        ; 0,s=color, 1..2,s=entry, 3,s=row
        lda 3,s                         ; row
        ldb #12
        lbsr p6_cell_addr
        ldb ,s                          ; color
        ldy 1,s                         ; entry
        lbsr p6_draw_score_at
        lda 3,s                         ; row
        ldb #21
        lbsr p6_cell_addr
        ldy 1,s
        lda 3,y                         ; act
        ldb ,s                          ; color
        lbsr p6_draw_act_val
        lda 3,s                         ; row
        ldb #28
        lbsr p6_cell_addr
        puls b,y                        ; B=color, Y=entry
        pshs b
        lda 4,y
        ldb ,s
        lbsr p6_draw_glyph
        lda 5,y
        ldb ,s
        lbsr p6_draw_glyph
        lda 6,y
        ldb ,s
        lbsr p6_draw_glyph
        leas 2,s                        ; drop saved color and row
        rts

p6_paint_rank_update
        lbsr p6_paint_entry_initials
        tst P6_RANK_CONFIRMED
        beq p6_rank_update_done
        lda P6_RANK_IDX
        ldb #3
        mul
        addb #12
        tfr b,a
        ldb #28
        lbsr p6_cell_addr
        ldy #P6_RANK_INITIALS
        lda ,y+
        ldb #4
        lbsr p6_draw_glyph
        lda ,y+
        ldb #4
        lbsr p6_draw_glyph
        lda ,y
        ldb #4
        lbra p6_draw_glyph
p6_rank_update_done
        rts

p6_paint_entry_initials
        ldx #FB_BASE+6*1280+28*4
        ldy #P6_RANK_INITIALS
        clrb
p6_pei_loop
        pshs b
        lda ,y+
        ldb #5                          ; white
        tst P6_RANK_CONFIRMED
        bne p6_pei_draw
        pshs a
        lda 1,s
        cmpa P6_RANK_CURSOR
        puls a
        bne p6_pei_draw
        ldb #2                          ; yellow active cursor
p6_pei_draw
        lbsr p6_draw_glyph
        puls b
        incb
        cmpb #3
        blo p6_pei_loop
        rts

p6_str_rank_hdr
        fcb 18,GLYPH_H,GLYPH_I,GLYPH_G,GLYPH_H,GLYPH_SPACE,GLYPH_S,GLYPH_C,GLYPH_O,GLYPH_R,GLYPH_E,GLYPH_SPACE,GLYPH_R,GLYPH_A,GLYPH_N,GLYPH_K,GLYPH_I,GLYPH_N,GLYPH_G

; Blank the nine-glyph key value using nine four-byte stores per scanline.
p6_clear_key_value
        pshs x
        leax 36,x
        lda #8
        sta ROW_COUNT
        ldd #0
        ldy #0
p6_clear_key_row
        tfr x,u
        pshu d,y
        pshu d,y
        pshu d,y
        pshu d,y
        pshu d,y
        pshu d,y
        pshu d,y
        pshu d,y
        pshu d,y
        leax 160,x
        dec ROW_COUNT
        bne p6_clear_key_row
        puls x,pc

p6_clear_center_row
        ldb #7
        lbsr p6_cell_addr
        lda #26

; Clear A glyph cells at X, leaving X at the start of the span.
p6_clear_glyph_span
        pshs x
        sta P6_INT_STEP
        lda #8
        sta ROW_COUNT
        ldu #0
p6_clear_span_row
        pshs x
        clrb
p6_clear_span_cell
        stu ,x++
        stu ,x++
        incb
        cmpb P6_INT_STEP
        blo p6_clear_span_cell
        puls x
        leax 160,x
        dec ROW_COUNT
        bne p6_clear_span_row
        puls x,pc

; ---------------------------------------------------------------------------
; Submode Tick Handlers
; ---------------------------------------------------------------------------
p6_tick_title
        lda #P6_TRACK_ATTRACT_MENU
        lbsr p6_draw_cached_track
        lbsr p6_menu_push_tile

p6_title_menu_chk
        lda P6_MENU_EDGE
        lbeq p6_title_idle_chk
        bita #$80
        beq p6_title_not_o
        ldb P6_KEY_ROWS+7
        bitb #2
        lbne p6_open_options
p6_title_not_o
        clr P6_TIMER
        clr P6_TIMER+1
        bita #$30                       ; Space or Enter
        bne p6_title_confirm
        bita #$01                       ; Up
        beq p6_title_down
        tst P6_MENU_SELECT
        beq p6_title_redraw
        dec P6_MENU_SELECT
        bra p6_title_dirty
p6_title_down
        bita #$02                       ; Down
        lbeq p6_title_idle_chk
        lda P6_MENU_SELECT
        cmpa #2
        lbhs p6_title_idle_chk
        inc P6_MENU_SELECT
p6_title_dirty
        lda #3
        sta P6_MENU_DIRTY
p6_title_redraw
        lbsr p6_sync_menu_dirty
        lbra p6_publish_normal
p6_title_confirm
        lda P6_MENU_SELECT
        beq p6_start_1p_game
        cmpa #1
        beq p6_open_options
        ; Compact credit screen, returns to the main menu.
        lda #$FF
        ldb #P6_SUB_CREDITS
        lbra p6_start_screen
p6_open_options
        clr P6_MENU_SELECT
        lda #$FF
        ldb #P6_SUB_OPTIONS
        lbra p6_start_screen
p6_start_1p_game
        lda #1
        sta ACT_NUMBER
        lda #3
        sta LIVES
        clr EXTRA_LIFE
        clr SCORE_1P
        clr SCORE_1P+1
        clr SCORE_1P+2
        clr P6_RETRY_FLAG
        lda #MUSIC_START|AUDIO_MUSIC_FORCE
        sta AUDIO_PENDING_MUSIC
        lda #1
        sta P6_START_MUSIC_WAIT
        lda #SCREEN_PLAYER_READY
        ldb #P6_SUB_READY
        lbra p6_start_screen
p6_menu_push_tile
        ldx #FB_BASE+12*1280+24*4
        lbsr p6_blank_glyph
        ldx #FB_BASE+13*1280+24*4
        lbsr p6_blank_glyph
        ldx #FB_BASE+12*1280+24*4
        lda P6_TRACK_STATE+4*15+9
        cmpa #1
        bne p6_menu_push_position
        leax 1280,x
p6_menu_push_position
        lda #GLYPH_T
        ldb #4
        tst P6_MENU_SELECT
        bne p6_menu_push_color
        ldb #2
p6_menu_push_color
        lbra p6_draw_glyph

p6_title_idle_chk
        lbsr p6_sync_menu_dirty
        lbsr p6_menu_push_tile
        ldd P6_TIMER
        cmpd #360
        lblo p6_publish_normal
        lda #SCREEN_ATTRACT_TITLE
        ldb #P6_SUB_TITLE_ATTRACT
        lbra p6_start_screen

p6_tick_animated_title
        tst P6_MENU_EDGE
        lbne p6_attract_open_title
        ldd P6_TIMER
        cmpd #958
        bhs p6_title_next
        lda #P6_TRACK_ATTRACT_TITLE
        lbsr p6_draw_cached_track
        lbra p6_publish_normal
p6_title_next
        ldd #SCREEN_ATTRACT_CURTAIN*256+P6_SUB_CURTAIN
        lbra p6_start_screen

p6_sync_menu_dirty
        tst P6_MENU_DIRTY
        beq p6_smd_done
        lda FB_BACK_ID
        inca
        bita P6_MENU_DIRTY
        beq p6_smd_done
        eora P6_MENU_DIRTY
        sta P6_MENU_DIRTY
        lda P6_SUBMODE
        lbeq p6_paint_title_menu
        cmpa #P6_SUB_RANK_ENTRY
        lbeq p6_paint_rank_update
        cmpa #P6_SUB_TALLY
        lbeq p6_paint_tally_score
p6_paint_body
        cmpa #P6_SUB_TITLE
        lbeq p6_paint_title_menu
        cmpa #P6_SUB_OPTIONS
        lbeq p6_paint_options_body
        lbra p6_pr_table
p6_smd_done
        rts

; Non-title attract loop screens: curtain -> demo -> ranking -> title
p6_tick_curtain
        ldx #$E003
        stx PHASE6_PTR
        jsr p6_bridge_polish
        tst P6_MENU_EDGE
        lbne p6_attract_open_title
        ldd P6_TIMER
        cmpd #801
        bhs p6_curtain_next
        lda #P6_TRACK_ATTRACT_CURTAIN
        lbsr p6_draw_cached_track
        lbra p6_publish_normal
p6_curtain_next
        ldd #SCREEN_ATTRACT_DEMO_HORIZ*256+P6_SUB_DEMO
        lbra p6_start_screen
p6_tick_demo
        tst P6_MENU_EDGE
        lbne p6_attract_open_title
        lda #P6_TRACK_ATTRACT_DEMO_HORIZ
        ldx #2767
        ldb P6_SCREEN_ID
        cmpb #SCREEN_ATTRACT_DEMO_HORIZ
        beq p6_demo_play
        lda #P6_TRACK_ATTRACT_DEMO_VERT
        ldx #3266
p6_demo_play
        cmpx P6_TIMER
        blo p6_demo_next
        lbsr p6_draw_cached_track
        tsta
        beq p6_demo_work_hold
        lbra p6_publish_normal
p6_demo_work_hold
        rts
p6_demo_next
        lda P6_SCREEN_ID
        cmpa #SCREEN_ATTRACT_DEMO_HORIZ
        bne p6_demo_rank
        ldd #SCREEN_ATTRACT_DEMO_VERT*256+P6_SUB_DEMO
        lbra p6_start_screen
p6_demo_rank
        ldd #SCREEN_HIGHSCORE_ENTRY*256+P6_SUB_RANK_VIEW
        lbra p6_start_screen

; Closing screen runs after Game Over and before ranking.
p6_tick_thanks
        ; Draw each glyph on consecutive BACK buffers, then wait two frames.
        lda P6_TIMER+1
        deca
        bita #2
        bne p6_thanks_hold
        lsra
        lsra
        ldx #P6_THANKS_LINE_1
        ldy #p6_thanks_glyphs_1
        cmpa #P6_THANKS_LENGTH_1
        blo p6_thanks_draw
        suba #P6_THANKS_LENGTH_1
        cmpa #P6_THANKS_LENGTH_2
        bhs p6_thanks_hold
        ldx #P6_THANKS_LINE_2
        ldy #p6_thanks_glyphs_2
p6_thanks_draw
        tfr a,b
        lslb
        lslb
        abx
        lda a,y
        ldb #1
        lbsr p6_draw_glyph
p6_thanks_hold
        lda P6_TIMER+1
        cmpa #240
        lbhs p6_over_check_rank
        lbra p6_publish_normal
p6_tick_rank_view
        ldx #300
        lda #SCREEN_ATTRACT_MENU
        ldb #P6_SUB_TITLE
p6_attract_step
        pshs a,b
        lda P6_MENU_EDGE
        tsta                           ; Any keyboard edge returns to the menu
        bne p6_attract_to_title
        ldd P6_TIMER
        pshs x
        cmpd ,s++
        bhs p6_attract_next
        puls a,b
        lbra p6_publish_normal
p6_attract_next
        puls a,b
        lbra p6_start_screen
p6_attract_to_title
        leas 2,s
p6_attract_open_title
        clr P6_MENU_SELECT
        lda #SCREEN_ATTRACT_MENU
        ldb #P6_SUB_TITLE
        lbra p6_start_screen

; Options Menu Tick
p6_tick_credits
        tst P6_MENU_EDGE
        lbne p6_attract_open_title
        ldd P6_TIMER
        cmpd #300
        lbhs p6_attract_open_title
        lbra p6_publish_normal
p6_paint_credits
        leay p6_credits_rows,pcr
        lda #4
        lbra p6_draw_menu_list
p6_credits_rows
        fcb 6,16,7,GLYPH_C,GLYPH_R,GLYPH_E,GLYPH_D,GLYPH_I,GLYPH_T,GLYPH_S
        fcb 10,11,17,GLYPH_P,GLYPH_E,GLYPH_N,GLYPH_G,GLYPH_O,GLYPH_SPACE,GLYPH_DASH,GLYPH_SPACE,GLYPH_S,GLYPH_E,GLYPH_G,GLYPH_A,GLYPH_SPACE,GLYPH_1,GLYPH_9,GLYPH_8,GLYPH_2
        fcb 14,12,16,GLYPH_C,GLYPH_O,GLYPH_C,GLYPH_O,GLYPH_SPACE,GLYPH_3,GLYPH_SPACE,GLYPH_6,GLYPH_8,GLYPH_0,GLYPH_9,GLYPH_SPACE,GLYPH_P,GLYPH_O,GLYPH_R,GLYPH_T
        fcb 20,10,21,GLYPH_P,GLYPH_R,GLYPH_E,GLYPH_S,GLYPH_S,GLYPH_SPACE,GLYPH_E,GLYPH_N,GLYPH_T,GLYPH_E,GLYPH_R,GLYPH_SPACE,GLYPH_T,GLYPH_O,GLYPH_SPACE,GLYPH_R,GLYPH_E,GLYPH_T,GLYPH_U,GLYPH_R,GLYPH_N

p6_tick_options
        lda P6_MENU_EDGE
        beq p6_opt_idle
        bita #$40                       ; Break/Clear -> Back
        bne p6_opt_back
        bita #$01                       ; Up
        beq p6_opt_chk_down
        tst P6_MENU_SELECT
        beq p6_opt_idle
        dec P6_MENU_SELECT
        bra p6_opt_dirty
p6_opt_chk_down
        bita #$02                       ; Down
        beq p6_opt_chk_lr
        lda P6_MENU_SELECT
        cmpa #3
        bhs p6_opt_idle
        inc P6_MENU_SELECT
        bra p6_opt_dirty
p6_opt_chk_lr
        bita #$3C                       ; Left/Right/Space/Enter
        beq p6_opt_idle
        ldb P6_MENU_SELECT
        beq p6_opt_diff
        cmpb #1
        beq p6_opt_extra
        bita #$30                       ; Space/Enter for Keybinds / Back
        beq p6_opt_idle
        cmpb #2
        beq p6_opt_keybinds
p6_opt_back
        lda #1
        sta P6_MENU_SELECT
        lda #SCREEN_ATTRACT_MENU
        ldb #P6_SUB_TITLE
        lbra p6_start_screen
p6_opt_keybinds
        clr P6_MENU_SELECT
        clr P6_CAPTURE_STATE
        lda #$FF
        ldb #P6_SUB_KEYBINDS
        lbra p6_start_screen
p6_opt_diff
        bita #$04                       ; Left
        bne p6_opt_diff_dec
        lda OPT_DIFFICULTY
        inca
        anda #3
        sta OPT_DIFFICULTY
        bra p6_opt_dirty
p6_opt_diff_dec
        lda OPT_DIFFICULTY
        deca
        anda #3
        sta OPT_DIFFICULTY
        bra p6_opt_dirty
p6_opt_extra
        lda OPT_EXTRA_LIFE
        eora #1
        sta OPT_EXTRA_LIFE
p6_opt_dirty
        lda #3
        sta P6_MENU_DIRTY
p6_opt_idle
        lbsr p6_sync_menu_dirty
        lbra p6_publish_normal

; Keybinds Menu Tick
p6_tick_keybinds
        tst P6_CAPTURE_STATE
        beq p6_kb_nav
        lbsr p6_kb_capture_tick
        bra p6_kb_idle
p6_kb_nav
        lda P6_MENU_EDGE
        beq p6_kb_idle
        bita #$40                       ; Break -> Back
        bne p6_kb_back
        bita #$01                       ; Up
        beq p6_kb_chk_down
        tst P6_MENU_SELECT
        beq p6_kb_idle
        dec P6_MENU_SELECT
        bra p6_kb_dirty
p6_kb_chk_down
        bita #$02                       ; Down
        beq p6_kb_chk_act
        lda P6_MENU_SELECT
        cmpa #6
        bhs p6_kb_idle
        inc P6_MENU_SELECT
        bra p6_kb_dirty
p6_kb_chk_act
        bita #$30                       ; Enter or Space
        beq p6_kb_idle
        lda P6_MENU_SELECT
        cmpa #6
        beq p6_kb_back
        cmpa #5
        beq p6_kb_reset
        ; Start capture for action 0..4
        lda #1
        sta P6_CAPTURE_STATE
        bra p6_kb_values_dirty
p6_kb_reset
        ldx #KEY_BIND
        leay p6_default_binds,pcr
        ldb #5
p6_kb_rst_loop
        lda ,y+
        sta ,x+
        decb
        bne p6_kb_rst_loop
        bra p6_kb_values_dirty
p6_kb_back
        lda #2
        sta P6_MENU_SELECT
        lda #$FF
        ldb #P6_SUB_OPTIONS
        lbra p6_start_screen
p6_kb_dirty
        lda #3
        sta P6_MENU_DIRTY
p6_kb_values_dirty
        lda #3
        sta P6_KEY_VALUES_DIRTY
p6_kb_idle
        lda FB_BACK_ID
        inca
        bita P6_MENU_DIRTY
        beq p6_kb_sync_values
        eora P6_MENU_DIRTY
        sta P6_MENU_DIRTY
        ; Hold the buffer while its field values still need the new highlight.
        lbra p6_paint_key_labels
p6_kb_sync_values
        bita P6_KEY_VALUES_DIRTY
        beq p6_kb_publish
        eora P6_KEY_VALUES_DIRTY
        sta P6_KEY_VALUES_DIRTY
        lbsr p6_paint_key_values
p6_kb_publish
        lbra p6_publish_normal

p6_kb_capture_tick
        lda P6_CAPTURE_STATE
        cmpa #3
        beq p6_kc_check_release
        lda #22                         ; Break cancels capture
        jsr p6_key_down
        bne p6_kc_cancel
        lda P6_CAPTURE_STATE
        cmpa #2
        beq p6_kc_find_key
p6_kc_check_release
        ldx #P6_KEY_ROWS
        clra
p6_kc_or
        ora ,x+
        cmpx #P6_KEY_ROWS+8
        blo p6_kc_or
        tsta
        bne p6_kc_done
        lda P6_CAPTURE_STATE
        cmpa #3
        beq p6_kc_finish
        lda #2
        sta P6_CAPTURE_STATE
        rts
p6_kc_finish
        clr P6_CAPTURE_STATE
        clr P6_MENU_EDGE
        lda #3
        sta P6_KEY_VALUES_DIRTY
        rts
p6_kc_find_key
        lda #$FF
        sta P6_CAPTURE_CAND
        clrb
p6_kc_scan
        tfr b,a
        anda #7
        cmpa #7
        beq p6_kc_next                  ; ignore row 7
        tfr b,a
        jsr p6_key_down
        beq p6_kc_next
        lda P6_CAPTURE_CAND
        cmpa #$FF
        bne p6_kc_reject
        stb P6_CAPTURE_CAND
p6_kc_next
        incb
        cmpb #64
        blo p6_kc_scan
        lda P6_CAPTURE_CAND
        cmpa #$FF
        beq p6_kc_done
        ; Reject duplicate binding on another action
        ldx #KEY_BIND
        clrb
p6_kc_dup
        cmpb P6_MENU_SELECT
        beq p6_kc_dup_next
        lda b,x
        cmpa P6_CAPTURE_CAND
        beq p6_kc_reject
p6_kc_dup_next
        incb
        cmpb #5
        blo p6_kc_dup
        ldb P6_MENU_SELECT
        lda P6_CAPTURE_CAND
        sta b,x
p6_kc_cancel
        lda #3
        sta P6_CAPTURE_STATE
        sta P6_KEY_VALUES_DIRTY
        rts
p6_kc_reject
        lda #1
        sta P6_CAPTURE_STATE
p6_kc_done
        rts

; Player Ready Tick
p6_tick_ready
        tst P6_START_MUSIC_WAIT
        beq p6_ready_timer
        tst AUDIO_SLOTS                 ; wait for music-00 (15 ticks) completion
        lbne p6_publish_normal
        clr P6_START_MUSIC_WAIT
p6_ready_timer
        ldd P6_TIMER
        cmpd #45
        lblo p6_publish_normal
        lbra p6_start_board_hydrate

; Round Clear & Time-Bonus Tally Tick
p6_tick_tally
        lbsr p6_sync_menu_dirty
        lda ACT_NUMBER
        bita #1
        beq p6_tick_tally_even
        ldd P6_TIMER
        cmpd #436
        bhs p6_advance_act
        lda #P6_TRACK_ACT_CLEAR_ODD
        lbsr p6_draw_track
        lbra p6_publish_normal
p6_tick_tally_even
        ldd P6_TIMER
        cmpd #70
        lblo p6_publish_normal
        bra p6_start_intermission
p6_advance_act
        inc ACT_NUMBER
        lda ACT_NUMBER
        cmpa #17
        blo p6_tally_next_act
        lda #1
        sta ACT_NUMBER
p6_tally_next_act
        clr P6_RETRY_FLAG
        lbra p6_start_board_hydrate

p6_start_intermission
        lda #P6_SUB_INTERMISSION
        sta P6_SUBMODE
        clr P6_TIMER
        clr P6_TIMER+1
        clr P6_INT_FRAME
        clr P6_INT_STEP
        ; Clear actor records
        ldx #P6_ACTORS
        ldb #72
p6_int_clr
        clr ,x+
        decb
        bne p6_int_clr
        lda #MUSIC_INTERMISSION|AUDIO_MUSIC_FORCE
        sta AUDIO_PENDING_MUSIC
        lbra p6_publish_normal

; Even-Act Intermissions (Acts 2,4,6,8,10,12,14,16)
p6_tick_intermission
        lda ACT_NUMBER
        lsra
        adda #P6_TRACK_INTERMISSION_ACT_2-1
        lbsr p6_draw_track
        ; Wait for music-07 (763 ticks) to finish
        ldd P6_TIMER
        cmpd #60
        lblo p6_publish_normal
        tst AUDIO_SLOTS
        lbne p6_publish_normal
        inc ACT_NUMBER
        lda ACT_NUMBER
        cmpa #17
        blo p6_int_next_act
        lda #1
        sta ACT_NUMBER
p6_int_next_act
        clr P6_RETRY_FLAG
        lbra p6_start_board_hydrate

p6_draw_cached_track
        sta P6_TRACK_SCENE
        tst P6_EVENT_PENDING
        beq p6_cached_new_time
        lda P6_EVENT_PENDING
        cmpa #2
        beq p6_cached_work_done
        lbra p6_cached_events
p6_cached_work_done
        clr P6_EVENT_PENDING
        lbra p6_cached_restore
p6_cached_new_time
        ldd P6_TRACK_TIME
        addd #1
        cmpd #97
        bne p6_cached_time
        lda P6_TRACK_SCENE
        cmpa #P6_TRACK_ATTRACT_MENU
        bne p6_cached_timer_reload
        ldd #1
        bra p6_cached_time
p6_cached_timer_reload
        ldd P6_TRACK_TIME
        addd #1
p6_cached_time
        std P6_TRACK_TIME
        lda P6_TRACK_SCENE
        cmpa #P6_TRACK_ATTRACT_DEMO_HORIZ
        beq p6_cached_events
        cmpa #P6_TRACK_ATTRACT_DEMO_VERT
        bne p6_cached_restore
p6_cached_events
        ldx #$E009
        stx PHASE6_PTR
        jsr p6_bridge_polish
        tsta
        beq p6_cached_hold
p6_cached_restore
        lda P6_TRACK_SCENE
        pshs a
        ldx #$E009
        stx PHASE6_PTR
        jsr p6_bridge_track
        puls a
        ldb #0
        stb P6_TRACK_RENDER
        ldx #P6_TRACK_TICK
        stx PHASE6_PTR
        jsr p6_bridge_track
        lda P6_TRACK_SCENE
        cmpa #P6_TRACK_ATTRACT_TITLE
        bne p6_cached_logo_done
        ldx #$E00C
        stx PHASE6_PTR
        jsr p6_bridge_polish
p6_cached_logo_done
        lbsr p6_draw_native_setup
        lda #1
        rts
p6_cached_hold
        clra
        rts

p6_draw_track
        ldb #2
        cmpa #P6_TRACK_ACT_CLEAR_ODD
        beq p6_draw_odd_track
        ; The track player erases even scenes. Keep only rectangle metadata.
        bsr p6_step_track
p6_draw_native_setup
        ldy #P6_ACTORS
        ldu #P6_OLD_ACTORS_A
        tst FB_BACK_ID
        beq p6_draw_native_start
        ldu #P6_OLD_ACTORS_B
p6_draw_native_start
        ldx #P6_TRACK_POINTERS
p6_draw_native_actor
        lda 1,y
        beq p6_draw_native_next
        sta 1,u
        ldd 2,y
        std 2,u
        pshs x,y,u
        ldu ,x
        tfr d,x
        ldb ,y
        lda P6_SCREEN_ID
        cmpa #SCREEN_ATTRACT_TITLE
        bne p6_draw_native_sparse
        cmpx #FB_BASE+88*160+52
        beq p6_draw_native_opaque
        cmpx #FB_BASE+112*160+52
        bne p6_draw_native_sparse
p6_draw_native_opaque
        ldy #$E00C
        sty PHASE6_PTR
        jsr p6_bridge_track
        bra p6_draw_native_restore
p6_draw_native_sparse
        jsr p6_bridge_track_sprite
p6_draw_native_restore
        puls x,y,u
p6_draw_native_next
        leax 2,x
        leay 4,y
        leau 4,u
        cmpy #P6_ACTORS+24
        blo p6_draw_native_actor
        rts
p6_draw_odd_track
        pshs a
        jsr p6_restore_back
        puls a
        ldb #1
        bsr p6_step_track
        bra p6_idb_init
p6_step_track
        ldx P6_TIMER
        stx P6_TRACK_TIME
        stb P6_TRACK_RENDER
        ldx #P6_TRACK_TICK
        stx PHASE6_PTR
        jmp p6_bridge_track

p6_int_draw_back
p6_idb_init
        ldy #P6_ACTORS
        ldu #P6_OLD_ACTORS_A
        tst FB_BACK_ID
        beq p6_idb_start
        ldu #P6_OLD_ACTORS_B
p6_idb_start
        clra
p6_idb_loop
        ldb 1,y
        beq p6_idb_next
        pshs a,y,u
        ; Copy 4 bytes to old_actors
        ldd ,y
        std ,u
        ldx 2,y
        stx 2,u
        ldb 1,y
        stb PHASE6_WORK2
        lda ,s                          ; slot 0..5
        ldb FB_BACK_ID
        jsr p6_bridge_save_under
        puls a,y,u
        pshs a,y,u
        lda ,y
        ldx 2,y
p6_idb_track_sprite
        tfr a,b
        lda ,s
        lsla
        ldu #P6_TRACK_POINTERS
        ldu a,u
        jsr p6_bridge_track_sprite
p6_idb_sprite_done
        puls a,y,u
p6_idb_next
        leay 4,y
        leau 4,u
        inca
        cmpa #6
        blo p6_idb_loop
        rts

; Qualifying High-Score Initials Entry Tick
p6_tick_rank_entry
        tst P6_RANK_CONFIRMED
        lbne p6_re_confirmed
        ; Auto-confirm if music-09 finished (AUDIO_SLOTS == 0)
        ldd P6_TIMER
        cmpd #10
        blo p6_re_input
        tst AUDIO_SLOTS
        beq p6_re_do_confirm
p6_re_input
        lda P6_MENU_EDGE
        lbeq p6_re_idle
        bita #$20                       ; Enter -> confirm immediately
        bne p6_re_do_confirm
        bita #$10                       ; Space -> advance letter or confirm
        bne p6_re_space
        bita #$01                       ; Up -> next char A..Z
        bne p6_re_up
        bita #$02                       ; Down -> prev char A..Z
        bne p6_re_down
        bita #$04                       ; Left
        bne p6_re_left
        bita #$08                       ; Right
        beq p6_re_idle
p6_re_right
        lda P6_RANK_CURSOR
        cmpa #2
        bhs p6_re_idle
        inc P6_RANK_CURSOR
        bra p6_re_dirty
p6_re_left
        tst P6_RANK_CURSOR
        beq p6_re_idle
        dec P6_RANK_CURSOR
        bra p6_re_dirty
p6_re_up
        ldx #P6_RANK_INITIALS
        ldb P6_RANK_CURSOR
        lda b,x
        inca
        cmpa #GLYPH_Z+1
        blo p6_re_store_char
        lda #GLYPH_A
        bra p6_re_store_char
p6_re_down
        ldx #P6_RANK_INITIALS
        ldb P6_RANK_CURSOR
        lda b,x
        deca
        cmpa #GLYPH_A
        bhs p6_re_store_char
        lda #GLYPH_Z
p6_re_store_char
        sta b,x
        bra p6_re_dirty
p6_re_space
        lda P6_RANK_CURSOR
        cmpa #2
        blo p6_re_right
p6_re_do_confirm
        inc P6_RANK_CONFIRMED
        ; Write P6_RANK_INITIALS into P6_RANK_TABLE[P6_RANK_IDX]
        lda P6_RANK_IDX
        ldb #7
        mul
        ldx #P6_RANK_TABLE
        leax d,x
        lda P6_RANK_INITIALS
        sta 4,x
        lda P6_RANK_INITIALS+1
        sta 5,x
        lda P6_RANK_INITIALS+2
        sta 6,x
        clr P6_TIMER
        clr P6_TIMER+1
p6_re_dirty
        lda #3
        sta P6_MENU_DIRTY
p6_re_idle
        lbsr p6_sync_menu_dirty
        lbra p6_publish_normal
p6_re_confirmed
        lbsr p6_sync_menu_dirty
        tst AUDIO_SLOTS
        beq p6_re_exit
        ldd P6_TIMER
        cmpd #60
        blo p6_re_wait
        lda P6_MENU_EDGE
        bita #$30                       ; Space or Enter exits early after confirm
        beq p6_re_wait
        lda #MUSIC_GAME_OVER
        sta AUDIO_PENDING_MUSIC
p6_re_exit
        lbra p6_attract_open_title
p6_re_wait
        lbra p6_publish_normal

; ---------------------------------------------------------------------------
; Shared Text & HUD Drawing Helpers (using CORE_PAGE TEXT_MASKS)
; ---------------------------------------------------------------------------
; Input: A=row, B=col -> Output: X=FB_BASE + row*1280 + col*4
p6_cell_addr
        pshs b
        ldb #5
        mul
        tfr b,a
        clrb
        addd #FB_BASE
        tfr d,x
        puls b
        lslb
        lslb
        abx
        rts

; Draw 1 glyph (A=glyph, B=color, X=FB_dst), advances X by 4
p6_draw_glyph
        cmpa #GLYPH_SPACE
        lbeq p6_blank_glyph
        cmpb #3
        beq p6_draw_cached_3
        cmpb #5
        beq p6_draw_cached_5
        pshs x,y,u
        ldy #draw_glyph_at_x
        sty PHASE6_PTR
        jsr p6_bridge_core
        puls x,y,u
        leax 4,x
        rts

p6_draw_cached_3
        pshs y
        ldy #$E000
        sty PHASE6_PTR
        jsr p6_bridge_polish
        puls y,pc

p6_draw_cached_5
        pshs x,y,u
        ldu #p6_menu_font_5
p6_draw_cached
        ldb #32
        mul
        leau d,u
        tfr x,y
p6_copy_glyph_row macro
        pulu d,x
        std \1,y
        stx \1+2,y
        endm
        p6_copy_glyph_row 0
        p6_copy_glyph_row 160
        p6_copy_glyph_row 320
        p6_copy_glyph_row 480
        p6_copy_glyph_row 640
        p6_copy_glyph_row 800
        p6_copy_glyph_row 960
        p6_copy_glyph_row 1120
        puls x,y,u
        leax 4,x
        rts

p6_blank_glyph
        pshs x
        ldd #0
        std ,x
        std 2,x
        std 160,x
        std 162,x
        std 320,x
        std 322,x
        std 480,x
        std 482,x
        std 640,x
        std 642,x
        std 800,x
        std 802,x
        std 960,x
        std 962,x
        std 1120,x
        std 1122,x
        puls x
        leax 4,x
        rts

; Draw length-prefixed glyph string at Y, color B, FB_dst X
p6_draw_len_str
        lda ,y+
        beq p6_dls_done
p6_dls_loop
        pshs a,b
        lda ,y+
        lbsr p6_draw_glyph
        puls a,b
        deca
        bne p6_dls_loop
p6_dls_done
        rts

; Draw menu list: A=count, Y=records [row, col, len, glyphs...]
p6_draw_menu_list
        sta P6_SLICE_COUNT
        clr P6_INT_FRAME
p6_dml_loop
        lda ,y+                         ; row
        ldb ,y+                         ; col
        lbsr p6_cell_addr
        lda P6_INT_FRAME
        ldb #3                          ; white
        cmpa P6_MENU_SELECT
        bne p6_dml_col_ok
        ldb #5                          ; yellow selected
p6_dml_col_ok
        lda P6_NEXT_SUBMODE
        bne p6_dml_color_ready
        ldb #4
        lda P6_INT_FRAME
        cmpa P6_MENU_SELECT
        bne p6_dml_color_ready
        ldb #2
p6_dml_color_ready
        lbsr p6_draw_len_str
        inc P6_INT_FRAME
        lda P6_INT_FRAME
        cmpa P6_SLICE_COUNT
        blo p6_dml_loop
        rts

; Draw 6-digit BCD score at Y (3 bytes), color B, FB_dst X (leading zero blanked, ones zero kept)
p6_draw_score_at
        pshs b
        clr P6_INT_FRAME                ; leading-nonzero flag
        ldb #3
p6_dsa_pair
        pshs b
        lda ,y+
        pshs a
        lsra
        lsra
        lsra
        lsra
        ldb 2,s                         ; color
        bsr p6_dsa_digit
        puls a
        anda #15
        ldb 1,s                         ; color
        bsr p6_dsa_digit
        puls b
        decb
        bne p6_dsa_pair
        tst P6_INT_FRAME
        bne p6_dsa_done
        leax -4,x
        lda #GLYPH_0
        ldb ,s
        lbsr p6_draw_glyph
p6_dsa_done
        puls b,pc

p6_dsa_digit
        tsta
        bne p6_dsa_show
        tst P6_INT_FRAME
        bne p6_dsa_show
        lda #GLYPH_SPACE
        lbra p6_draw_glyph
p6_dsa_show
        inc P6_INT_FRAME
        lbra p6_draw_glyph

; Draw top 1P/HI strip on centered screens (B = white palette color)
p6_draw_top_strip
        pshs b
        ldy #SCORE_1P
        ldx #FB_BASE+9*4
        bsr p6_draw_score_at
        puls b
        ldy #SCORE_HI
        ldx #FB_BASE+18*4
        bra p6_draw_score_at

; Draw life icons on rows 1-2 cols 6..13 (A = color)
p6_draw_life_icons_top
        pshs a
        lda LIVES
        beq p6_dlit_zero
        deca
        cmpa #4
        bls p6_dlit_cnt_ok
        lda #4
p6_dlit_cnt_ok
p6_dlit_zero
        sta P6_SLICE_COUNT
        ldx #FB_BASE+1*1280+6*4
        ldu #FB_BASE+2*1280+6*4
        clrb
p6_dlit_loop
        pshs b
        cmpb P6_SLICE_COUNT
        bhs p6_dlit_blank
        lda #GLYPH_LIFE_TL
        ldb 1,s
        lbsr p6_draw_glyph
        lda #GLYPH_LIFE_TR
        ldb 1,s
        lbsr p6_draw_glyph
        exg x,u
        lda #GLYPH_LIFE_BL
        ldb 1,s
        lbsr p6_draw_glyph
        lda #GLYPH_LIFE_BR
        ldb 1,s
        lbsr p6_draw_glyph
        exg x,u
        bra p6_dlit_next
p6_dlit_blank
        lda #GLYPH_SPACE
        ldb 1,s
        lbsr p6_draw_glyph
        lda #GLYPH_SPACE
        ldb 1,s
        lbsr p6_draw_glyph
        exg x,u
        lda #GLYPH_SPACE
        ldb 1,s
        lbsr p6_draw_glyph
        lda #GLYPH_SPACE
        ldb 1,s
        lbsr p6_draw_glyph
        exg x,u
p6_dlit_next
        puls b
        incb
        cmpb #4
        blo p6_dlit_loop
        puls a,pc

; Draw ACT_NUMBER at X with color A
p6_draw_act_num
        tfr a,b
        lda ACT_NUMBER
p6_draw_act_val
        cmpa #10
        bhs p6_dan_tens
        pshs a,b
        lda #GLYPH_SPACE
        lbsr p6_draw_glyph
        puls a,b
        lbra p6_draw_glyph
p6_dan_tens
        suba #10
        pshs a,b
        lda #GLYPH_1
        lbsr p6_draw_glyph
        puls a,b
        lbra p6_draw_glyph

; Draw 2-digit number 00..59 in A, color B, FB_dst X
p6_draw_two_digits_zero
        pshs b
        clrb
p6_dtd_loop
        cmpa #10
        blo p6_dtd_done
        suba #10
        incb
        bra p6_dtd_loop
p6_dtd_done
        pshs a
        tfr b,a
        ldb 1,s
        lbsr p6_draw_glyph
        puls a
        puls b
        lbra p6_draw_glyph

        include "pengo-phase6-menu-selected.inc"
p6_page32_end
        end


