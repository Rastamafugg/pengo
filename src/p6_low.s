        pragma nodollarlocal,6809
        include "dp.inc"
        include "pengo-resident-symbols.inc"
        include "pengo-phase6-tracks.inc"

        org P6_LOW_BASE
        setdp $00

; Fixed entry vectors ($1900..$1914)
        lbra p6_frame_step_impl         ; $1900
        lbra p6_input_scan_impl         ; $1903
        lbra p6_init_game_impl          ; $1906
        lbra p6_enter_ready_impl        ; $1909
        lbra p6_enter_tally_impl        ; $190C
        lbra p6_enter_over_impl         ; $190F
        lbra p6_boot_title_impl         ; $1912

; Fixed shared state ($1915..)
p6_opt_difficulty    fcb 1              ; $1915: 0=Easy,1=Medium,2=Hard,3=Hardest
p6_opt_extra_life    fcb 0              ; $1916: 0=30000,1=50000
p6_key_bind          fcb 27,35,43,51,59 ; $1917..$191B: Up,Down,Left,Right,Push
P6_SUBMODE           fcb 0              ; $191C
P6_NEXT_SUBMODE      fcb 0              ; $191D
P6_SCREEN_ID         fcb 0              ; $191E
P6_LOAD_PHASE        fcb 0              ; $191F: 0=idle, otherwise P6_LOAD_*
P6_LOAD_BUF          fcb 0              ; $1920: 0=first buf, 1=second buf
P6_MENU_SELECT       fcb 0              ; $1921
P6_MENU_DIRTY        fcb 0              ; $1922: bit0=A, bit1=B
P6_CAPTURE_STATE     fcb 0              ; $1923: 0=nav,1=wait_rel,2=capture,3=post_rel
P6_CAPTURE_CAND      fcb $FF            ; $1924
P6_MENU_HELD         fcb 0              ; $1925
P6_MENU_PREV         fcb 0              ; $1926
P6_MENU_EDGE         fcb 0              ; $1927
P6_KEY_ROWS          rmb 8              ; $1928..$192F
P6_TIMER             fdb 0              ; $1930..$1931
P6_WAIT_MUSIC        fcb 0              ; $1932
P6_RETRY_FLAG        fcb 0              ; $1933
P6_RANK_IDX          fcb $FF            ; $1934
P6_RANK_CURSOR       fcb 0              ; $1935
P6_RANK_CONFIRMED    fcb 0              ; $1936
P6_RANK_INITIALS     fcb 10,10,10       ; $1937..$1939
P6_RANK_TABLE        rmb 35             ; $193A..$195C (5 * 7 bytes)
P6_FB_CURSOR         fdb 0              ; $195D..$195E
P6_SLICE_COUNT       fcb 0              ; $195F
P6_STAGED_PAL        rmb 16             ; $1960..$196F
P6_COLD_PAGE         fcb 0              ; $1970
P6_TALLY_MIN         fcb 0              ; $1971
P6_TALLY_SEC         fcb 0              ; $1972
P6_TALLY_BAND        fcb 0              ; $1973
P6_TALLY_PAID        fcb 0              ; $1974
P6_PUBLISH_REQ       fcb 0              ; $1975: 1=swap, 2=hold
P6_INT_FRAME         fcb 0              ; $1976
P6_INT_DIRTY         fcb 0              ; $1977: bit0=A, bit1=B
P6_INT_STEP          fcb 0              ; $1978
P6_TITLE_ANIM        fcb 0              ; $1979
P6_ACTORS            rmb 24             ; $197A..$1991: 6 * (spr, active, fb_hi, fb_lo)
P6_OLD_ACTORS_A      rmb 24             ; $1992..$19A9
P6_OLD_ACTORS_B      rmb 24             ; $19AA..$19C1
P6_SCORE_TMP         fcb 0,0,0          ; $19C2..$19C4
P6_KEY_VALUES_DIRTY  fcb 0              ; $19C5
P6_START_MUSIC_WAIT  fcb 0              ; $19C6
P6_MOVIE_CURSOR      fdb 0
P6_DEMO_PHASE        fcb 0
P6_DEMO_KILLS        fcb 0
P6_DEMO_BONUS        fcb 0
P6_PATCH_COUNT       fcb 0
P6_PATCHES           rmb 8

; ---------------------------------------------------------------------------
; Trampolines from PAR6 / low_module into page $32 ($E000)
; ---------------------------------------------------------------------------
p6_frame_step_impl
        bsr p6_presentation_input
        lda #2                          ; hold FRONT unless the tick requests a swap
        sta P6_PUBLISH_REQ
        ldx #$E000
        bsr p6_call_page32
        orcc #$50
        lda P6_PUBLISH_REQ
        sta FB_RENDER_PENDING
        andcc #$EF
        rts

p6_call_page32
        lda #P6_CODE_PAGE
        sta GIME_PAR+7
        jsr ,x
        lda #CORE_PAGE
        sta GIME_PAR+7
        rts

p6_init_game_impl
        ldx #$E006
        bra p6_call_page32

p6_enter_ready_impl
        ldx #$E009
        bra p6_call_page32

p6_enter_tally_impl
        ldx #$E00C
        bra p6_call_page32

p6_enter_over_impl
        ldx #$E00F
        bra p6_call_page32

p6_boot_title_impl
        ldx #$E012
        bra p6_call_page32

; ---------------------------------------------------------------------------
; Full 8-column PIA1 keyboard matrix scan (never touches analog joysticks!)
; ---------------------------------------------------------------------------
p6_input_scan_impl
        bsr p6_scan_matrix
        lbra p6_gameplay_keys

p6_scan_matrix
        ldx #P6_KEY_ROWS
        lda #$FE
p6_scan_col
        sta PIA_COLUMNS
        pshs a
        lda PIA_ROWS
        coma
        anda #$7F
        sta ,x+
        puls a
        lsla
        ora #1
        cmpx #P6_KEY_ROWS+8
        blo p6_scan_col
        lda #$FF
        sta PIA_COLUMNS
p6_scan_matrix_done
        rts

p6_presentation_input
        bsr p6_scan_matrix
        ; Compute fixed menu held bits
        clr P6_MENU_HELD
        ldx #p6_menu_keys
p6_menu_key_loop
        lda ,x+
        bmi p6_menu_any_key
        lbsr p6_key_down
        beq p6_menu_key_next
        lda ,x
        ora P6_MENU_HELD
        sta P6_MENU_HELD
p6_menu_key_next
        leax 1,x
        bra p6_menu_key_loop
p6_menu_any_key
        ldx #P6_KEY_ROWS
        clra
p6_any_or
        ora ,x+
        cmpx #P6_KEY_ROWS+8
        blo p6_any_or
        tsta
        beq p6_menu_override_chk
        lda P6_MENU_HELD
        ora #$80
        sta P6_MENU_HELD
p6_menu_override_chk
        lda INPUT_OVERRIDE
        bita #KEY_OVERRIDE
        beq p6_menu_edges
        anda #$7F
        sta P6_MENU_HELD
p6_menu_edges
        lda P6_MENU_PREV
        coma
        anda P6_MENU_HELD
        sta P6_MENU_EDGE
        lda P6_MENU_HELD
        sta P6_MENU_PREV

p6_gameplay_keys
        ; Build configurable gameplay INPUT_PHYSICAL
        clr INPUT_PHYSICAL
        ldx #p6_key_bind
        ldy #p6_key_bits
        clrb
p6_bind_loop
        lda b,x
        bsr p6_key_down
        beq p6_bind_next
        lda INPUT_PHYSICAL
        ora b,y
        sta INPUT_PHYSICAL
p6_bind_next
        incb
        cmpb #5
        blo p6_bind_loop
        ; Secondary Z (switch 19) push when Push=default(59) and Z not bound to dirs
        lda p6_key_bind+4
        cmpa #59
        bne p6_apply_override
        clrb
p6_chk_z_conflict
        lda b,x
        cmpa #19
        beq p6_apply_override
        incb
        cmpb #4
        blo p6_chk_z_conflict
        lda #19
        bsr p6_key_down
        beq p6_apply_override
        lda INPUT_PHYSICAL
        ora #KEY_PUSH
        sta INPUT_PHYSICAL

p6_apply_override
        lda INPUT_OVERRIDE
        bita #KEY_OVERRIDE
        bne p6_normalize
        lda INPUT_PHYSICAL
p6_normalize
        anda #$1F
        tfr a,b
        eora INPUT_HELD
        anda #KEY_PUSH
        stb INPUT_HELD
        pshs b
        anda ,s+
        sta INPUT_PUSH_EDGE
        clra
        andb #$0F
        beq p6_no_dir
p6_dir_loop
        lsrb
        bcs p6_dir_ready
        inca
        bra p6_dir_loop
p6_dir_ready
        sta REQUEST_DIR
        rts
p6_no_dir
        lda #DIR_NONE
        sta REQUEST_DIR
        rts

; A = switch id (col*8 + row). Z=1 if released, Z=0 if pressed. Preserves B,X,Y,U.
p6_key_down
        pshs b,x
        tfr a,b
        anda #7
        leax p6_key_bits,pcr
        lda a,x
        pshs a
        lsrb
        lsrb
        lsrb
        ldx #P6_KEY_ROWS
        lda b,x
        anda ,s+
        puls b,x,pc

p6_key_bits
        fcb 1,2,4,8,16,32,64,128
p6_menu_keys
        fcb 27,$01,35,$02,43,$04,51,$08,59,$10,6,$20,22,$40,14,$40,$FF

; ---------------------------------------------------------------------------
; Bridges callable from page $32 (restore PAR7=P6_CODE_PAGE before rts)
; ---------------------------------------------------------------------------
; Call PHASE6_PTR with CORE_PAGE mapped, then return the routine's results.
p6_bridge_core
        pshs a
        lda #CORE_PAGE
        sta GIME_PAR+7
        puls a
        jsr [PHASE6_PTR]
        pshs cc,a
        lda #P6_CODE_PAGE
        sta GIME_PAR+7
        puls cc,a,pc

; Paint two full HUD rows into the cleared BACK buffer. The normal
; compositor handles later changes through the per-buffer damage ledger.
p6_draw_hud_slice
        lda #CORE_PAGE
        sta GIME_PAR+7
        lda #14
        sta P6_SLICE_COUNT
p6_hud_cell_loop
        ldb INIT_CELL
        clra
        lslb
        rola
        ldy #hud_pixel_offsets
        ldx d,y
        ldy #HUD
        ldd d,y
        cmpa #GLYPH_SPACE
        beq p6_hud_cell_next
        jsr draw_glyph_at_x
p6_hud_cell_next
        inc INIT_CELL
        dec P6_SLICE_COUNT
        bne p6_hud_cell_loop
        lda #P6_CODE_PAGE
        sta GIME_PAR+7
        rts

p6_bridge_polish
        pshs a
        lda #$20
        bra p6_bridge_overlay
p6_bridge_prepare
        pshs a
        lda #$33
        bra p6_bridge_overlay
p6_bridge_track
        pshs a
        lda #P6_TRACK_PLAYER_PAGE
p6_bridge_overlay
        sta GIME_PAR+7
        puls a
        jsr [PHASE6_PTR]
        pshs cc,a
        lda #P6_CODE_PAGE
        sta GIME_PAR+7
        puls cc,a,pc

p6_bridge_logo_tile
        lda #$3A
        sta GIME_PAR+7
        tfr x,y
        lda #8
        sta ROW_COUNT
p6_logo_tile_row
        ldx ,u++
        ldd ,x
        std ,y
        ldd 2,x
        std 2,y
        leay 160,y
        dec ROW_COUNT
        bne p6_logo_tile_row
        leax -1276,y
        lda #P6_CODE_PAGE
        sta GIME_PAR+7
        rts

; A = corner index into the gameplay compositor's table in CORE_PAGE.
p6_bridge_wall_corner
        pshs a
        lda #CORE_PAGE
        sta GIME_PAR+7
        puls a
        asla
        ldx #wall_corners
        ldy a,x
        ldx #WALL_CORNER
        lda #8
        jsr wall_rows_4bytes
        lda #P6_CODE_PAGE
        sta GIME_PAR+7
        rts

; Stage palette from cold screen header & initialize recipe slice cursor
; Input: A = SCREEN_*
p6_bridge_cold_init
        pshs a
        lda #CORE_PAGE
        sta GIME_PAR+7
        puls a
        ldb #3
        mul
        ldu #screen_table
        leau d,u
        lda ,u+
        sta P6_COLD_PAGE
        ldu ,u
        lda P6_COLD_PAGE
        sta GIME_PAR+7
        ldx #P6_STAGED_PAL
p6_pal_copy
        ldd ,u++
        std ,x++
        cmpx #P6_STAGED_PAL+16
        blo p6_pal_copy
        ldd ,u++
        std RECIPE_ATLAS
        lda ,u+
        sta RECIPE_WIDTH
        stu RECIPE_CURSOR
        clr RECIPE_RUN
        lda #28
        sta RECIPE_ROWS
        lda #40
        sta RECIPE_COLUMNS
        ldd #FB_BASE
        std P6_FB_CURSOR
        lda #P6_CODE_PAGE
        sta GIME_PAR+7
        rts

; Decode up to 40 tiles of the active cold screen into BACK.
; Output: Z=1 if all 28 rows finished, Z=0 if more slices remain.
p6_bridge_cold_slice
        lda P6_COLD_PAGE
        sta GIME_PAR+7
        lda #40
        sta P6_SLICE_COUNT
        ldx P6_FB_CURSOR
p6_cold_next_token
        tst RECIPE_RUN
        bne p6_cold_copy_tile
        ldu RECIPE_CURSOR
        lda #1
        sta RECIPE_RUN
        ldb ,u+
        cmpb #$FF
        bne p6_cold_index
        lda ,u+
        sta RECIPE_RUN
        ldb ,u+
p6_cold_index
        clra
        dec RECIPE_WIDTH
        beq p6_cold_narrow
        tfr b,a
        ldb ,u+
p6_cold_narrow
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
p6_cold_copy_tile
        ldu RECIPE_TILE
        tfr x,y
        lda #8
        sta ROW_COUNT
p6_cold_copy_row
        ldx ,u++
        ldd ,x
        std ,y
        ldd 2,x
        std 2,y
        leay 160,y
        dec ROW_COUNT
        bne p6_cold_copy_row
        leax -1276,y
        dec RECIPE_RUN
        dec RECIPE_COLUMNS
        bne p6_cold_same_row
        leax 1120,x
        lda #40
        sta RECIPE_COLUMNS
        dec RECIPE_ROWS
        beq p6_cold_all_done
p6_cold_same_row
        dec P6_SLICE_COUNT
        bne p6_cold_next_token
        stx P6_FB_CURSOR
        lda #P6_CODE_PAGE
        sta GIME_PAR+7
        lda #1                          ; Z=0: more slices
        rts
p6_cold_all_done
        lda #P6_CODE_PAGE
        sta GIME_PAR+7
        clra                            ; Z=1: finished
        rts

; Clear 2,250 bytes of BACK per frame (16 slices -> 36,000 bytes).
; Output: Z=1 when finished.
p6_clear_fb_slice
        ldx P6_FB_CURSOR
        ldy #1125
        ldd #0
p6_clear_word
        std ,x++
        leay -1,y
        bne p6_clear_word
        stx P6_FB_CURSOR
        cmpx #FB_GUARD
        blo p6_clear_more
        clra
        rts
p6_clear_more
        lda #1
        rts

p6_bridge_track_sprite
        stb GIME_PAR+7
        cmpx #FB_BLACK_ROW-15*160-9
        bhi p6_sprite_ready
        jmp p6_sparse_fast
p6_sprite_ready
        ldy #p6_sparse_runs
p6_sp_next
        ldd ,u++
        abx
        cmpx #FB_BLACK_ROW
        bhs p6_sp_done
        tsta                            ; recover the command sign after CMPX
        bmi p6_sp_mask
        lsla
        jmp [a,y]
p6_sp_mask
        lsra
        bcs p6_sp_keep_low
        lsra
        bcc p6_sp_next
        lda ,x
        anda #$F0
        bra p6_sp_store
p6_sp_keep_low
        lda ,x
        anda #$0F
p6_sp_store
        ora ,u+
        sta ,x+
        bra p6_sp_next
p6_sp_done
        lda #P6_CODE_PAGE
        sta GIME_PAR+7
        rts
p6_sparse_runs
        fdb p6_sp_done,p6_sp_1,p6_sp_2,p6_sp_3,p6_sp_4,p6_sp_5,p6_sp_6,p6_sp_7,p6_sp_8
p6_sp_7
        lda ,u+
        sta ,x+
        bra p6_sp_6
p6_sp_5
        lda ,u+
        sta ,x+
        bra p6_sp_4
p6_sp_3
        lda ,u+
        sta ,x+
        bra p6_sp_2
p6_sp_8
        ldd ,u++
        std ,x++
p6_sp_6
        ldd ,u++
        std ,x++
p6_sp_4
        ldd ,u++
        std ,x++
p6_sp_2
        ldd ,u++
        std ,x++
        bra p6_sp_next
p6_sp_1
        lda ,u+
        sta ,x+
        bra p6_sp_next

; Save/restore 16x16 underlays in SCOPE_PAGE ($34) at $F000 + owner*768 + slot*128
; Input: A = slot (0..5), B = owner (0..1), X = FB addr
p6_bridge_save_under
        bsr p6_under_ptr
        lda #SCOPE_PAGE
        sta GIME_PAR+7
        jsr capture_box
        lsr PHASE6_WORK2
        bcs p6_sprite_unmap
        leau -2552,u
        leay $0580,y
        ldb #16
p6_under_capture_edge
        lda ,u
        sta ,y+
        leau 160,u
        decb
        bne p6_under_capture_edge
        bra p6_sprite_unmap

p6_bridge_restore_under
        bsr p6_under_ptr
        exg x,y                         ; Y = FB dst, X = under src
        lda #SCOPE_PAGE
        sta GIME_PAR+7
        jsr write_opaque_box
        lsr PHASE6_WORK2
        bcs p6_sprite_unmap
        leau $0580,u
        leay -2552,y
        ldb #16
p6_under_restore_edge
        lda ,u+
        sta ,y
        leay 160,y
        decb
        bne p6_under_restore_edge
p6_sprite_unmap
        lda #P6_CODE_PAGE
        sta GIME_PAR+7
        rts

; Restore old actors in reverse draw order since their saved regions may overlap.
p6_restore_back
        ldx #P6_OLD_ACTORS_A
        tst FB_BACK_ID
        beq p6_restore_start
        ldx #P6_OLD_ACTORS_B
p6_restore_start
        leax 5*4,x
        lda #5
p6_restore_loop
        tst 1,x
        beq p6_restore_next
        pshs a,x
        ldb 1,x
        stb PHASE6_WORK2
        ldx 2,x
        ldb FB_BACK_ID
        bsr p6_bridge_restore_under
        puls a,x
p6_restore_next
        clr 1,x
        leax -4,x
        deca
        bpl p6_restore_loop
        rts

p6_under_ptr
        pshs a
        tstb
        beq p6_under_zero
        ldd #768
        bra p6_under_slot
p6_under_zero
        clra
        clrb
p6_under_slot
        std PHASE6_PTR2
        puls a
        ldb #128
        mul
        addd #$F000
        addd PHASE6_PTR2
        tfr d,y
        rts

; Record the swap for the frame trampoline (A = 1 swap, A = 2 hold).

; Boot-time synchronous render of cold screen A onto BACK
p6_bridge_cold_sync
        lda #CORE_PAGE
        sta GIME_PAR+7
        lda P6_SCREEN_ID
        jsr render_cold_screen
        lda #P6_CODE_PAGE
        sta GIME_PAR+7
        rts

; Map FB_A_PAGE / FB_B_PAGE at boot
p6_bridge_map_back
        pshs a
        lda #CORE_PAGE
        sta GIME_PAR+7
        puls a
        jsr map_back
        lda #P6_CODE_PAGE
        sta GIME_PAR+7
        rts

p6_low_end
        end
