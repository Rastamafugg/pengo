; Three-voice GMC stream player for a fixed PAR6 caller with DP=$00.
; audio_reset_state follows the caller's cold hardware mute. audio_request
; takes a descriptor index in A. audio_service advances one foreground tick.
; audio_stop clears all tracks and mutes immediately. A, B, X, Y and U are
; scratch. The caller owns IRQ scheduling and supplies audio_write/audio_mute.

AUDIO_SLOT_BYTES equ 8
AUDIO_SLOTS      equ $CF
AUDIO_MUSIC      equ AUDIO_SLOTS+3*AUDIO_SLOT_BYTES
AUDIO_EFFECTS    equ AUDIO_MUSIC+9
AUDIO_OUTPUT     equ AUDIO_EFFECTS+6
AUDIO_STATE_END  equ AUDIO_OUTPUT+9
AUDIO_BANK       equ GIME_PAR+7
AUDIO_TABLE_PAGE equ $25
AUDIO_TABLE      equ $E000
AUDIO_CUE_LIMIT  equ 64
AUDIO_STOP_FLAG  equ $40

AS_PAGE          equ 0
AS_FLAGS         equ 1
AS_CURSOR        equ 2
AS_START         equ 4
AS_WAIT          equ 6

audio_engine_start
audio_stop
        bsr audio_reset_state
        jmp audio_mute

audio_reset_state
        ldx #AUDIO_SLOTS
audio_clear_slots
        clr ,x+
        cmpx #AUDIO_MUSIC
        blo audio_clear_slots
        ldy #audio_defaults
audio_init_shadows
        ldd ,y++
        std ,x++
        cmpx #AUDIO_STATE_END
        blo audio_init_shadows
        rts

audio_request
        cmpa #AUDIO_CUE_LIMIT
        bhs audio_restore_scope
        ldb #4
        mul
        ldx #AUDIO_TABLE
        leax d,x
        lda #AUDIO_TABLE_PAGE
        sta AUDIO_BANK
        tst AS_PAGE,x
        beq audio_restore_scope
        lda 3,x
        tfr a,b
        andb #$30
        lsrb
        ldu #AUDIO_SLOTS
        leau b,u
        bita #AUDIO_STOP_FLAG
        bne audio_stop_family
        tst AS_PAGE,u
        beq audio_admit_clean
        anda #$0F
        ldb AS_FLAGS,u
        andb #$0F
        pshs b
        cmpa ,s+
        bhi audio_restore_scope
audio_admit
        bsr audio_release
audio_admit_clean
        lda ,x
        sta AS_PAGE,u
        lda 3,x
        sta AS_FLAGS,u
        ldd 1,x
        std AS_CURSOR,u
        std AS_START,u
        clr AS_WAIT,u
        bra audio_restore_scope
audio_stop_family
        bsr audio_release
audio_restore_scope
        lda #CORE_PAGE
        sta AUDIO_BANK
        rts

audio_release
        clr AS_PAGE,u
        cmpu #AUDIO_SLOTS
        bne audio_release_effect
        lda #$9F
        sta <AUDIO_MUSIC+2
        lda #$BF
        sta <AUDIO_MUSIC+5
        lda #$DF
        sta <AUDIO_MUSIC+8
        rts
audio_release_effect
        cmpu #AUDIO_SLOTS+AUDIO_SLOT_BYTES
        bne audio_release_b
        lda #$BF
        sta <AUDIO_EFFECTS+2
        rts
audio_release_b
        lda #$DF
        sta <AUDIO_EFFECTS+5
        rts

        ifdef PHASE5
audio_service
        lda <AUDIO_SLOTS+AS_PAGE
        lbeq audio_svc_eff_a
        tst <AUDIO_SLOTS+AS_WAIT
        beq audio_music_decode
        ifdef PHASE6
        tst <AUDIO_SLOTS+AS_FLAGS
        bpl audio_music_wait_tick
        ldd <ROUND_TICKS
        cmpd #ROUND_HURRY_TICKS
        bhs audio_music_full_rate
        ldx #BEES
audio_music_flee_check
        lda BEE_MODE,x
        cmpa #BEE_FLEE
        beq audio_music_full_rate
        leax BEE_BYTES,x
        cmpx #BEES+4*BEE_BYTES
        blo audio_music_flee_check
        ldb <FRAMES+1
        bitb #1
        beq audio_svc_eff_a
audio_music_full_rate
        lda <AUDIO_SLOTS+AS_PAGE
audio_music_wait_tick
        endc
        dec <AUDIO_SLOTS+AS_WAIT
        bne audio_svc_eff_a
audio_music_decode
        sta AUDIO_BANK
        ldx <AUDIO_SLOTS+AS_CURSOR
audio_music_next
        lda ,x+
        bpl audio_music_ctrl
        ldy #AUDIO_MUSIC
        cmpa #$A0
        blo audio_m_store
        leay 3,y
        cmpa #$C0
        blo audio_m_store
        leay 3,y
audio_m_store
        sta ,y
        ldd ,x++
        std 1,y
        bra audio_music_next
audio_music_ctrl
        beq audio_music_end
        cmpa #2
        beq audio_music_wait
        lda ,x+
        bita #1
        beq audio_mm_v1
        ldb #$9F
        stb <AUDIO_MUSIC+2
audio_mm_v1
        bita #2
        beq audio_mm_v2
        ldb #$BF
        stb <AUDIO_MUSIC+5
audio_mm_v2
        bita #4
        beq audio_music_next
        ldb #$DF
        stb <AUDIO_MUSIC+8
        bra audio_music_next
audio_music_wait
        lda ,x+
        sta <AUDIO_SLOTS+AS_WAIT
        stx <AUDIO_SLOTS+AS_CURSOR
        bra audio_svc_eff_a
audio_music_end
        lda <AUDIO_SLOTS+AS_FLAGS
        bpl audio_music_stop
        ldx <AUDIO_SLOTS+AS_START
        bra audio_music_next
audio_music_stop
        ldu #AUDIO_SLOTS
        lbsr audio_release

audio_svc_eff_a
        lda <AUDIO_SLOTS+AUDIO_SLOT_BYTES+AS_PAGE
        beq audio_svc_eff_b
        tst <AUDIO_SLOTS+AUDIO_SLOT_BYTES+AS_WAIT
        beq audio_eff_a_decode
        dec <AUDIO_SLOTS+AUDIO_SLOT_BYTES+AS_WAIT
        bne audio_svc_eff_b
audio_eff_a_decode
        sta AUDIO_BANK
        ldx <AUDIO_SLOTS+AUDIO_SLOT_BYTES+AS_CURSOR
audio_eff_a_next
        lda ,x+
        bpl audio_eff_a_ctrl
        sta <AUDIO_EFFECTS
        ldd ,x++
        std <AUDIO_EFFECTS+1
        bra audio_eff_a_next
audio_eff_a_ctrl
        beq audio_eff_a_end
        cmpa #2
        beq audio_eff_a_wait
        leax 1,x
        lda #$BF
        sta <AUDIO_EFFECTS+2
        bra audio_eff_a_next
audio_eff_a_wait
        lda ,x+
        sta <AUDIO_SLOTS+AUDIO_SLOT_BYTES+AS_WAIT
        stx <AUDIO_SLOTS+AUDIO_SLOT_BYTES+AS_CURSOR
        bra audio_svc_eff_b
audio_eff_a_end
        lda <AUDIO_SLOTS+AUDIO_SLOT_BYTES+AS_FLAGS
        bpl audio_eff_a_stop
        ldx <AUDIO_SLOTS+AUDIO_SLOT_BYTES+AS_START
        bra audio_eff_a_next
audio_eff_a_stop
        clr <AUDIO_SLOTS+AUDIO_SLOT_BYTES+AS_PAGE
        lda #$BF
        sta <AUDIO_EFFECTS+2

audio_svc_eff_b
        lda <AUDIO_SLOTS+2*AUDIO_SLOT_BYTES+AS_PAGE
        beq audio_mix_all
        tst <AUDIO_SLOTS+2*AUDIO_SLOT_BYTES+AS_WAIT
        beq audio_eff_b_decode
        dec <AUDIO_SLOTS+2*AUDIO_SLOT_BYTES+AS_WAIT
        bne audio_mix_all
audio_eff_b_decode
        sta AUDIO_BANK
        ldx <AUDIO_SLOTS+2*AUDIO_SLOT_BYTES+AS_CURSOR
audio_eff_b_next
        lda ,x+
        bpl audio_eff_b_ctrl
        sta <AUDIO_EFFECTS+3
        ldd ,x++
        std <AUDIO_EFFECTS+4
        bra audio_eff_b_next
audio_eff_b_ctrl
        beq audio_eff_b_end
        cmpa #2
        beq audio_eff_b_wait
        leax 1,x
        lda #$DF
        sta <AUDIO_EFFECTS+5
        bra audio_eff_b_next
audio_eff_b_wait
        lda ,x+
        sta <AUDIO_SLOTS+2*AUDIO_SLOT_BYTES+AS_WAIT
        stx <AUDIO_SLOTS+2*AUDIO_SLOT_BYTES+AS_CURSOR
        bra audio_mix_all
audio_eff_b_end
        lda <AUDIO_SLOTS+2*AUDIO_SLOT_BYTES+AS_FLAGS
        bpl audio_eff_b_stop
        ldx <AUDIO_SLOTS+2*AUDIO_SLOT_BYTES+AS_START
        bra audio_eff_b_next
audio_eff_b_stop
        clr <AUDIO_SLOTS+2*AUDIO_SLOT_BYTES+AS_PAGE
        lda #$DF
        sta <AUDIO_EFFECTS+5

        else

audio_service
        lda <AUDIO_SLOTS+AS_PAGE
        lbeq audio_svc_eff_a
        tst <AUDIO_SLOTS+AS_WAIT
        beq audio_music_decode
        dec <AUDIO_SLOTS+AS_WAIT
        lbne audio_svc_eff_a
audio_music_decode
        sta AUDIO_BANK
        ldx <AUDIO_SLOTS+AS_CURSOR
audio_music_next
        lda ,x+
        beq audio_music_end
        cmpa #$10
        blo audio_music_wait
        cmpa #$11
        blo audio_m_v0
        beq audio_m_v1
        cmpa #$12
        beq audio_m_v2
        lda ,x+
        bita #1
        beq audio_mm_v1
        ldb #$9F
        stb <AUDIO_MUSIC+2
audio_mm_v1
        bita #2
        beq audio_mm_v2
        ldb #$BF
        stb <AUDIO_MUSIC+5
audio_mm_v2
        bita #4
        beq audio_music_next
        ldb #$DF
        stb <AUDIO_MUSIC+8
        bra audio_music_next
audio_music_wait
        lda ,x+
        sta <AUDIO_SLOTS+AS_WAIT
        stx <AUDIO_SLOTS+AS_CURSOR
        bra audio_svc_eff_a
audio_music_end
        lda <AUDIO_SLOTS+AS_FLAGS
        bpl audio_music_stop
        ldx <AUDIO_SLOTS+AS_START
        bra audio_music_next
audio_music_stop
        ldu #AUDIO_SLOTS
        lbsr audio_release
        bra audio_svc_eff_a

audio_m_v0
        ldd #$8090
        ldy #AUDIO_MUSIC
        bra audio_music_tone
audio_m_v1
        ldd #$A0B0
        ldy #AUDIO_MUSIC+3
        bra audio_music_tone
audio_m_v2
        ldd #$C0D0
        ldy #AUDIO_MUSIC+6
audio_music_tone
        pshs d
        lda ,x
        anda #$0F
        ora ,s+
        sta ,y
        ldd ,x++
        lsrb
        rora
        lsrb
        rora
        lsrb
        rora
        lsrb
        rora
        sta 1,y
        lda ,x+
        ora ,s+
        sta 2,y
        bra audio_music_next

audio_svc_eff_a
        lda <AUDIO_SLOTS+AUDIO_SLOT_BYTES+AS_PAGE
        beq audio_svc_eff_b
        tst <AUDIO_SLOTS+AUDIO_SLOT_BYTES+AS_WAIT
        beq audio_eff_a_decode
        dec <AUDIO_SLOTS+AUDIO_SLOT_BYTES+AS_WAIT
        bne audio_svc_eff_b
audio_eff_a_decode
        sta AUDIO_BANK
        ldx <AUDIO_SLOTS+AUDIO_SLOT_BYTES+AS_CURSOR
audio_eff_a_next
        lda ,x+
        beq audio_eff_a_end
        cmpa #$10
        blo audio_eff_a_wait
        cmpa #$1E
        beq audio_eff_a_mute
        lda ,x
        anda #$0F
        ora #$A0
        sta <AUDIO_EFFECTS
        ldd ,x++
        lsrb
        rora
        lsrb
        rora
        lsrb
        rora
        lsrb
        rora
        sta <AUDIO_EFFECTS+1
        lda ,x+
        ora #$B0
        sta <AUDIO_EFFECTS+2
        bra audio_eff_a_next
audio_eff_a_mute
        leax 1,x
        lda #$BF
        sta <AUDIO_EFFECTS+2
        bra audio_eff_a_next
audio_eff_a_wait
        lda ,x+
        sta <AUDIO_SLOTS+AUDIO_SLOT_BYTES+AS_WAIT
        stx <AUDIO_SLOTS+AUDIO_SLOT_BYTES+AS_CURSOR
        bra audio_svc_eff_b
audio_eff_a_end
        lda <AUDIO_SLOTS+AUDIO_SLOT_BYTES+AS_FLAGS
        bpl audio_eff_a_stop
        ldx <AUDIO_SLOTS+AUDIO_SLOT_BYTES+AS_START
        bra audio_eff_a_next
audio_eff_a_stop
        clr <AUDIO_SLOTS+AUDIO_SLOT_BYTES+AS_PAGE
        lda #$BF
        sta <AUDIO_EFFECTS+2

audio_svc_eff_b
        lda <AUDIO_SLOTS+2*AUDIO_SLOT_BYTES+AS_PAGE
        beq audio_mix_all
        tst <AUDIO_SLOTS+2*AUDIO_SLOT_BYTES+AS_WAIT
        beq audio_eff_b_decode
        dec <AUDIO_SLOTS+2*AUDIO_SLOT_BYTES+AS_WAIT
        bne audio_mix_all
audio_eff_b_decode
        sta AUDIO_BANK
        ldx <AUDIO_SLOTS+2*AUDIO_SLOT_BYTES+AS_CURSOR
audio_eff_b_next
        lda ,x+
        beq audio_eff_b_end
        cmpa #$10
        blo audio_eff_b_wait
        cmpa #$1E
        beq audio_eff_b_mute
        lda ,x
        anda #$0F
        ora #$C0
        sta <AUDIO_EFFECTS+3
        ldd ,x++
        lsrb
        rora
        lsrb
        rora
        lsrb
        rora
        lsrb
        rora
        sta <AUDIO_EFFECTS+4
        lda ,x+
        ora #$D0
        sta <AUDIO_EFFECTS+5
        bra audio_eff_b_next
audio_eff_b_mute
        leax 1,x
        lda #$DF
        sta <AUDIO_EFFECTS+5
        bra audio_eff_b_next
audio_eff_b_wait
        lda ,x+
        sta <AUDIO_SLOTS+2*AUDIO_SLOT_BYTES+AS_WAIT
        stx <AUDIO_SLOTS+2*AUDIO_SLOT_BYTES+AS_CURSOR
        bra audio_mix_all
audio_eff_b_end
        lda <AUDIO_SLOTS+2*AUDIO_SLOT_BYTES+AS_FLAGS
        bpl audio_eff_b_stop
        ldx <AUDIO_SLOTS+2*AUDIO_SLOT_BYTES+AS_START
        bra audio_eff_b_next
audio_eff_b_stop
        clr <AUDIO_SLOTS+2*AUDIO_SLOT_BYTES+AS_PAGE
        lda #$DF
        sta <AUDIO_EFFECTS+5
        endc

audio_mix_all
        lda #CORE_PAGE
        sta AUDIO_BANK
        ldy #AUDIO_OUTPUT
        ldx #AUDIO_MUSIC
        bsr audio_mix_voice
        ldx #AUDIO_MUSIC+3
        tst <AUDIO_SLOTS+AUDIO_SLOT_BYTES
        beq audio_mix_a
        ldx #AUDIO_EFFECTS
audio_mix_a
        bsr audio_mix_voice
        ldx #AUDIO_MUSIC+6
        tst <AUDIO_SLOTS+2*AUDIO_SLOT_BYTES
        beq audio_mix_voice
        ldx #AUDIO_EFFECTS+3

; Y is the last committed tone and volume for the physical voice.
; Keep the cached tone during mute so an unmute can reuse unchanged registers.
audio_mix_voice
        lda 2,x
        anda #$0F
        cmpa #$0F
        beq audio_mix_volume
        ldd ,x
        cmpd ,y
        beq audio_mix_volume
        std ,y
        jsr audio_write
        lda 1,x
        jsr audio_write
audio_mix_volume
        lda 2,x
        cmpa 2,y
        beq audio_mix_done
        sta 2,y
        jsr audio_write
audio_mix_done
        leay 3,y
        rts

audio_defaults
        fcb $80,0,$9F,$A0,0,$BF,$C0,0,$DF
        fcb $A0,0,$BF,$C0,0,$DF
        fcb 0,0,$9F,0,0,$BF,0,0,$DF
audio_engine_end
