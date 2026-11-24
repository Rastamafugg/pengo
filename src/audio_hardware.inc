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

audio_write
        sta GMC_PSG
        nop
        nop
        nop
        nop
        rts
