        pragma nodollarlocal,6809
        include "dp.inc"

PRESENTATION_STATE equ $10
SPACE_HELD         equ $11
STATE_TUNING       equ 0
STATE_LOCK_PENDING equ 1
STATE_LOCKED       equ 2
STATE_REPLAY       equ 3
TUNING_CUE         equ 0
LOCK_CUE           equ 1

        org $C000
        fdb 0
presentation_entry
        orcc #$50
        lds #STACK_TOP
        clra
        tfr a,dp
        setdp $00
        clr <SPACE_HELD

        clr PIA_CRA
        clr PIA_CRB
        clr PIA_ROWS
        lda #$FF
        sta PIA_COLUMNS
        lda #$34
        sta PIA_CRA
        sta PIA2_CRB
        lda #$3C
        sta PIA_CRB
        lbsr audio_mute
        lda #$3C
        sta PIA2_CRB
        lbsr audio_mute
        lbsr audio_reset_state

        ; Pages $38-$3B back the display at $0800-$7FFF.
        ldx #GIME_PAR+1
        lda #$39
presentation_map
        sta ,x+
        inca
        cmpa #$3C
        blo presentation_map
        lda #$80
        sta GIME_VMODE
        lda #$1E                 ; 320 pixels, 192 lines, 16 colours.
        sta GIME_VRES
        clr GIME_BORDER
        clr GIME_VSCROLL
        clr GIME_HOFF
        ldd #$E100               ; Physical $70800 / 8.
        std GIME_VOFF1
        ldx #presentation_palette
        ldy #GIME_PALETTE
presentation_load_palette
        lda ,x+
        sta ,y+
        cmpy #GIME_PALETTE+16
        blo presentation_load_palette
        bsr presentation_start
        lda #VBORD_IRQ
        sta GIME_IRQ
        lda GIME_IRQ

presentation_wait
        lda GIME_IRQ
        bita #VBORD_IRQ
        beq presentation_wait
presentation_tick
        ; Sample Space in every state so a key held through playback cannot replay it.
        lda #$7F
presentation_scan_column
        sta PIA_COLUMNS
        lda PIA_ROWS
        coma
        anda #$08
        tfr a,b
        eora <SPACE_HELD
        stb <SPACE_HELD
        anda <SPACE_HELD
        tfr a,b                 ; Press edge.
        lda #$FF
        sta PIA_COLUMNS

        lda <PRESENTATION_STATE
        cmpa #STATE_LOCK_PENDING
        beq presentation_start_lock
        cmpa #STATE_REPLAY
        bne presentation_service
        tstb
        beq presentation_service
        bsr presentation_start
        bra presentation_service
presentation_start_lock
        lda #STATE_LOCKED
        sta <PRESENTATION_STATE
        lda #LOCK_CUE
        lbsr audio_request
presentation_service
        lbsr audio_service
presentation_check_cue
        tst <AUDIO_SLOTS+AS_PAGE
        bne presentation_frame_done
        lda <PRESENTATION_STATE
        beq presentation_show_lock
        cmpa #STATE_LOCKED
        bne presentation_frame_done
        lda #STATE_REPLAY
        sta <PRESENTATION_STATE
        lda #REPLAY_ACTIVE
        sta GIME_PALETTE+14
        bra presentation_frame_done
presentation_show_lock
        ; Finish the opening cue and commit the visual lock. The answer starts
        ; on the following VBlank, after this frame's final PSG writes.
        lda #STATE_LOCK_PENDING
        sta <PRESENTATION_STATE
        ldd #TUNING_DIM*256+LOCK_ACTIVE
        std GIME_PALETTE+12
        lda #BEAM_ACTIVE
        sta GIME_PALETTE+15
presentation_frame_done
        bra presentation_wait

presentation_start
        clr <PRESENTATION_STATE
        ldd #TUNING_ACTIVE*256+LOCK_DIM
        std GIME_PALETTE+12
        ldd #REPLAY_DIM*256+BEAM_DIM
        std GIME_PALETTE+14
        lda #TUNING_CUE
        lbra audio_request

        include "audio_hardware.inc"
        include "audio.s"
        include "presentation-palette.inc"
        end
