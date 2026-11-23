GMC_AUDIO equ $FF51

; XRoar's GMC SN76489 requires at least 32 reference-clock cycles between
; writes.  At the CoCo 3 CPU rate, four NOPs plus call/return overhead exceed
; that interval while preserving A, B, X, and Y for the caller.
audio_write
        sta GMC_AUDIO
        nop
        nop
        nop
        nop
        rts

audio_mute
        lda #$9F
        jsr audio_write
        lda #$BF
        jsr audio_write
        lda #$DF
        jsr audio_write
        lda #$FF
        jsr audio_write
        rts

audio_start_pending
        lda tester_pending
        cmpa #$FF
        beq ats_no_pending
        cmpa #$FE
        beq ats_stop
        sta tester_selected
        jsr audio_mute
        lda tester_selected
        ldb #8
        mul
        leax gmc_cue_descriptors,pcr
        leax d,x
        ldd 4,x
        std tester_audio_ptr
        clr tester_audio_wait
        lda #1
        sta tester_audio_active
        bra ats_consume_pending
ats_stop
        jsr audio_mute
        clr tester_audio_active
ats_consume_pending
        lda #$FF
        sta tester_pending
ats_no_pending
        rts

audio_service
        jsr audio_start_pending
        tst tester_audio_active
        lbeq ats_done
        tst tester_audio_wait
        beq ats_decode
        dec tester_audio_wait
        lbne ats_done
ats_decode
        ldx tester_audio_ptr
ats_next_command
        lda ,x+
        cmpa #0
        lbeq ats_end
        cmpa #2
        lbeq ats_wait
        sta tester_audio_opcode
        cmpa #$10
        blo ats_special
        cmpa #$12
        bhi ats_special
        suba #$10
        tfr a,b
        lda ,x+
        sta tester_key_scratch
        lda tester_key_scratch
        anda #$0F
        leay tester_tone_latches,pcr
        ora b,y
        jsr audio_write
        lda tester_key_scratch
        lsra
        lsra
        lsra
        lsra
        sta tester_key_scratch
        lda ,x+
        lsla
        lsla
        lsla
        lsla
        ora tester_key_scratch
        ; The packed stream stores period little-endian.  The SN76489
        ; continuation byte needs period bits 4-9, not the raw high byte.
        ; Reconstructing here turns 0x0356 into latch 0x6 plus data 0x35.
        jsr audio_write
        lda ,x+
        leay tester_volume_latches,pcr
        ora b,y
        jsr audio_write
        lbra ats_next_command
ats_special
        cmpa #$1C
        beq ats_noise
        cmpa #$1D
        beq ats_noise_volume
        cmpa #$1E
        beq ats_mute_mask
        bra ats_end
ats_noise
        lda ,x+
        ora #$E0
        jsr audio_write
        lda ,x+
        ora #$F0
        jsr audio_write
        lbra ats_next_command
ats_noise_volume
        lda ,x+
        ora #$F0
        jsr audio_write
        bra ats_next_command
ats_mute_mask
        lda ,x+
        sta tester_key_scratch
        ldb #0
ats_mute_loop
        lda tester_key_scratch
        lsra
        sta tester_key_scratch
        bcc ats_mute_next
        leay tester_volume_latches,pcr
        lda b,y
        ora #$0F
        jsr audio_write
ats_mute_next
        incb
        cmpb #4
        blo ats_mute_loop
        lbra ats_next_command
ats_wait
        lda ,x+
        sta tester_audio_wait
        stx tester_audio_ptr
        bra ats_done
ats_end
        stx tester_audio_ptr
        jsr audio_mute
        clr tester_audio_active
ats_done
        rts

tester_tone_latches fcb $80,$A0,$C0
tester_volume_latches fcb $90,$B0,$D0,$F0
