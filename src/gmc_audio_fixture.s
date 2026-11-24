        pragma nodollarlocal,6809
        include "dp.inc"

FIXTURE_CUES   equ $10
FIXTURE_TICKS  equ $13
FIXTURE_STOP   equ $15

        org $C000
        fdb 0
fixture_entry
        orcc #$50
        lds #STACK_TOP
        clra
        tfr a,dp
        setdp $00
        clr PIA_CRA
        clr PIA_CRB
        clr PIA_ROWS
        lda #$FF
        sta PIA_COLUMNS
        sta <FIXTURE_CUES
        sta <FIXTURE_CUES+1
        sta <FIXTURE_CUES+2
        clr <FIXTURE_TICKS
        clr <FIXTURE_TICKS+1
        clr <FIXTURE_STOP
        lda #$34
        sta PIA_CRA
        sta PIA2_CRB
        lda #$3C
        sta PIA_CRB
        jsr audio_mute
        lda #$3C
        sta PIA2_CRB
        jsr audio_mute
        jsr audio_reset_state
        lda #VBORD_IRQ
        sta GIME_IRQ
fixture_wait
        lda GIME_IRQ
        bita #VBORD_IRQ
        beq fixture_wait
fixture_tick
        tst <FIXTURE_STOP
        beq fixture_requests
        clr <FIXTURE_STOP
        jsr audio_stop
fixture_requests
        lda <FIXTURE_CUES
        bmi fixture_request_a
        jsr audio_request
fixture_request_a
        lda <FIXTURE_CUES+1
        bmi fixture_request_b
        jsr audio_request
fixture_request_b
        lda <FIXTURE_CUES+2
        bmi fixture_service
        jsr audio_request
fixture_service
        lda #$FF
        sta <FIXTURE_CUES
        sta <FIXTURE_CUES+1
        sta <FIXTURE_CUES+2
        jsr audio_service
        ldd <FIXTURE_TICKS
        addd #1
fixture_publish
        std <FIXTURE_TICKS
fixture_break
        bra fixture_wait

        include "audio_hardware.inc"
        include "audio.s"
        end
