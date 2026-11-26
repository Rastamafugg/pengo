        pragma nodollarlocal,6809
        include "dp.inc"

        org $C000
        fdb 0
resident_entry
        orcc #$50
        lds #STACK_TOP
        clra
        tfr a,dp
        setdp $00
        ldx #PHASE1_STATE_START
clear_state
        clr ,x+
        cmpx #PHASE1_STATE_END
        blo clear_state
        lda BOOT_FLAG
        cmpa #$A5
        bne bad_boot_flag
        lda BOOT_PROOF
        cmpa #$5A
        beq init_audio
bad_boot_flag
        lda #1
        lbra runtime_fault

init_audio
        clr PIA_CRA
        clr PIA_CRB
        clr $FF00
        lda #$FF
        sta $FF02
        lda #$34
        sta PIA_CRA
        sta PIA2_CRB
        lda #$3C
        sta PIA_CRB
        lbsr audio_mute
        lda #$3C
        sta PIA2_CRB
        lbsr audio_mute
        ifdef PHASE5
        lbsr audio_reset_state
        endc

        ifdef PHASE2
        ifdef PHASE3
        lbsr init_game
        else
        lbsr init_fixture
        endc
        bra init_video
        else
        ldx #FB_BLACK_ROW
check_a_black
        tst ,x+
        bne bad_a_black
        cmpx #FB_GUARD
        blo check_a_black
        lda #$A0
        bsr seed_guard
        lda #FB_B_PAGE
        lbsr map_back
        ldx #FB_BASE
        ldy #224
fill_b_row
        lda FB_PATTERN_ROW
        anda #$0F
        adda #$20
        ldb #160
fill_b_pixel_pair
        sta ,x+
        inca
        decb
        bne fill_b_pixel_pair
        inc FB_PATTERN_ROW
        leay -1,y
        bne fill_b_row
fill_b_black
        clr ,x+
        cmpx #FB_GUARD
        blo fill_b_black
        lda #$B0
        bsr seed_guard
        lda #1
        sta FB_BACK_ID
        bra init_video
bad_a_black
        lda #2
        lbra runtime_fault
        endc

seed_guard
        ldx #FB_GUARD
write_guard
        sta ,x+
        inca
        cmpx #FB_GUARD_END
        blo write_guard
        rts

init_video
        lda #$80
        sta GIME_VMODE
        lda #$7E
        sta GIME_VRES
        clr GIME_BORDER
        clr GIME_VSCROLL
        clr GIME_VOFF0
        clr GIME_HOFF
        ifdef PHASE2
        ldx #NEXT_PALETTE
        clr PALETTE_DIRTY
        else
        ldx #$E000
        endc
        ldy #GIME_PALETTE
load_palette
        lda ,x+
        sta ,y+
        cmpy #GIME_PALETTE+16
        blo load_palette
        lda #FB_A_VOFF
        sta GIME_VOFF1
        lda #$7E
        sta IRQ_VECTOR
        ldx #vbord_irq
        stx IRQ_VECTOR+1
        lda #VBORD_IRQ
        sta GIME_IRQ
        lda GIME_IRQ
        lda #$A5
        sta RUNTIME_READY
phase1_ready
align_first_vbord
        lda GIME_IRQ
        bita #VBORD_IRQ
        beq align_first_vbord
        andcc #$EF

        ifdef PHASE3
        ifdef PHASE4
phase4_loop
        endc
        ifdef PHASE5
phase5_loop
        endc
        ifdef PHASE6
phase6_loop
        endc
phase3_loop
        else
        ifdef PHASE2
phase2_loop
        else
phase1_loop
        endc
        endc
calibration_start
        nop
        nop
        nop
        nop
calibration_end
        ifdef PHASE3
game_active_start
        ifdef PHASE6
        lda ROUND_MODE
        cmpa #ROUND_PRESENTATION_BASE
        blo game_active_play
        lbsr P6_FRAME_STEP_VEC
        bra game_active_audio
game_active_play
        endc
        lbsr game_step
        ifdef PHASE5
        lbsr frame_compose
        lbsr frame_publish
game_active_audio
        lbsr game_audio_step
frame_render_end
        else
        lbsr frame_render
        endc
game_committed
        tst FB_RENDER_PENDING
        bne game_committed
        bra phase3_loop
        else
        ifdef PHASE2
        lbsr fixture_step
        lbsr frame_render
fixture_committed
        tst FB_RENDER_PENDING
        bne fixture_committed
        bra phase2_loop
        else
        lda GIME_PAR+7
        anda #$3F
        sta SCOPE_SAVED_PAR
        lda #SCOPE_PAGE
        sta GIME_PAR+7
        ldd SCOPE_SEQ
        std $E000
        inc FB_RENDER_PENDING
scope_irq_window
        sync
scope_irq_return
        lda GIME_PAR+7
        anda #$3F
        cmpa #SCOPE_PAGE
        bne scope_fault
        ldd $E000
        cmpd SCOPE_SEQ
        bne scope_fault
        lda SCOPE_SAVED_PAR
        sta GIME_PAR+7
        ldd SCOPE_SEQ
        addd #1
        std SCOPE_SEQ
        cmpd FRAMES
        bne scope_fault
        cmpd SCOPE_IRQ_HITS
        bne scope_fault
        cmpd FB_COMMIT_SEQ
        bne scope_fault
scope_restored
        bra phase1_loop
scope_fault
        inc SCOPE_FAULTS
        lda #3
        endc
        endc
runtime_fault
        orcc #$50
        sta RUNTIME_ERROR
runtime_fault_halt
        bra runtime_fault_halt

vbord_irq
        lda GIME_IRQ
        bita #VBORD_IRQ
        beq vbord_done
        ldd FRAMES
        addd #1
        std FRAMES
        lda GIME_PAR+7
        anda #$3F
        cmpa #SCOPE_PAGE
        bne vbord_pending
        ldd SCOPE_IRQ_HITS
        addd #1
        std SCOPE_IRQ_HITS
vbord_pending
        tst FB_RENDER_PENDING
        beq vbord_missed
        ifdef PHASE6
        lda FB_RENDER_PENDING
        cmpa #2
        beq vbord_clear_pending
        endc
        lda #FB_A_VOFF
        tst FB_BACK_ID
        beq vbord_offset_write
        lda #FB_B_VOFF
vbord_offset_write
        sta GIME_VOFF1
        ifdef PHASE2
        tst PALETTE_DIRTY
        beq vbord_owners
        ldx #NEXT_PALETTE
        ldy #GIME_PALETTE
vbord_palette
        ldd ,x++
        std ,y++
        cmpy #GIME_PALETTE+16
        blo vbord_palette
        clr PALETTE_DIRTY
vbord_owners
        endc
        lda FB_BACK_ID
        ldb FB_FRONT_ID
        sta FB_FRONT_ID
        stb FB_BACK_ID
        lda #FB_A_PAGE
        tstb
        beq vbord_map
        lda #FB_B_PAGE
vbord_map
        bsr map_back
vbord_clear_pending
        clr FB_RENDER_PENDING
        ldd FB_COMMIT_SEQ
        addd #1
        std FB_COMMIT_SEQ
        ldd FB_SIM_SEQ
        addd #1
        std FB_SIM_SEQ
vbord_done
        rti
vbord_missed
        ldd FB_MISSED_COMMITS
        addd #1
        std FB_MISSED_COMMITS
        rti

map_back
        sta GIME_PAR+1
        inca
        sta GIME_PAR+2
        inca
        sta GIME_PAR+3
        inca
        sta GIME_PAR+4
        inca
        sta GIME_PAR+5
        rts

        include "audio_hardware.inc"
        ifdef PHASE5
game_audio_step
        lda AUDIO_PENDING_MUSIC
        beq game_audio_sfx_a
        clr AUDIO_PENDING_MUSIC
        tsta
        bpl game_audio_music_req
        pshs a
        lda #MUSIC_GAME_OVER
        bsr audio_request
        puls a
        anda #$7F
game_audio_music_req
        bsr audio_request
game_audio_sfx_a
        lda AUDIO_PENDING_SFX_A
        beq game_audio_sfx_b
        clr AUDIO_PENDING_SFX_A
        adda #9
        bsr audio_request
game_audio_sfx_b
        lda AUDIO_PENDING_SFX_B
        beq game_audio_run
        clr AUDIO_PENDING_SFX_B
        adda #16
        bsr audio_request
game_audio_run
        lbra audio_service

        include "audio.s"
        endc
        ifdef PHASE2
        include "compositor.s"
        ifdef PHASE3
        include "maze.s"
        include "input.s"
        include "gameplay.s"
        else
        include "phase2_fixture.s"
        endc
        include "pengo-phase2-assets.inc"
        endc
        ifdef PHASE4
        ifdef PHASE6
; Fully visible presentation sprites avoid a clipping test for every packet.
; The fixed low bridge proves the complete 16-row rectangle is in bounds.
p6_sparse_fast
        ldy #p6_fast_runs
p6_sparse_fast_next
        ldd ,u++
        abx
        bmi p6_sparse_fast_mask
        lsla
        jmp [a,y]
p6_sparse_fast_mask
        lsra
        bcs p6_sparse_fast_low
        lsra
        bcc p6_sparse_fast_next
        lda ,x
        anda #$F0
        bra p6_sparse_fast_store
p6_sparse_fast_low
        lda ,x
        anda #$0F
p6_sparse_fast_store
        ora ,u+
        sta ,x+
        bra p6_sparse_fast_next
p6_sparse_fast_done
        lda #P6_CODE_PAGE
        sta GIME_PAR+7
        rts
        endc
resident_end
        org $0800
low_module_start
        include "bees.s"
        include "round.s"
fast_pengo_walks
        includebin "pengo-opaque-walks.bin"
        ifdef PHASE6
p6_fast_runs
        fdb p6_sparse_fast_done,p6_fast_1,p6_fast_2,p6_fast_3,p6_fast_4
        fdb p6_fast_5,p6_fast_6,p6_fast_7,p6_fast_8
p6_fast_7
        lda ,u+
        sta ,x+
        bra p6_fast_6
p6_fast_5
        lda ,u+
        sta ,x+
        bra p6_fast_4
p6_fast_3
        lda ,u+
        sta ,x+
        bra p6_fast_2
p6_fast_8
        ldd ,u++
        std ,x++
p6_fast_6
        ldd ,u++
        std ,x++
p6_fast_4
        ldd ,u++
        std ,x++
p6_fast_2
        ldd ,u++
        std ,x++
        jmp p6_sparse_fast_next
p6_fast_1
        lda ,u+
        sta ,x+
        jmp p6_sparse_fast_next
        endc
        align 2
low_module_end
        endc
        end
