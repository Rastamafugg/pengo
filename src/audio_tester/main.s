; FEAT-004 independent GMC cue validation cartridge.
        pragma  nodollarlocal,6809
GIME_INIT0 equ $FF90
GIME_IRQEN equ $FF92
GIME_VMODE equ $FF98
GIME_VRES equ $FF99
GIME_BORDER equ $FF9A
GIME_VOFF1 equ $FF9D
GIME_VOFF0 equ $FF9E
PAL_BASE equ $FFB0
PIA_CRA equ $FF01
PIA_CRB equ $FF03
PIA2_CRB equ $FF23
IRQ_VEC equ $FEF7
VBORD_IRQ equ $08
INIT0_RUN equ $28
SAM_ROMRAM equ $FFDE
TESTER_STACK_TOP equ $07FE

        include "dp.inc"
        org $C000
        fcc "DK"
entry
        orcc #$50
        ; Keep the stack below the low-RAM framebuffer at $0800-$7FFF.
        lds #TESTER_STACK_TOP
        lda #$02
        tfr a,dp
        setdp $02
        ; Keep the proven MMU-off cart mapping and force the $FExx
        ; RAM-backed register/vector window used by the CoCo 3 boot path.
        ; Enable the ACVC status latch, force the $FExx window, and enable SCS
        ; so odd $FF5x writes reach the GMC SN76489.  CPU IRQ remains masked;
        ; foreground code polls the Vbord status at exactly 60 Hz.
ats_init0
        lda #$2C
        sta GIME_INIT0
        ; BASIC cartridge autorun leaves TY=1 selected.  Return to the
        ; cartridge before executing through the reset-ROM shadow patches at
        ; $C0D9-$C0DB and $C8B4-$C8BE.
ats_force_cart
        sta SAM_ROMRAM
        clr PIA_CRA
        clr PIA_CRB
        clr $FF00
        lda #$FF
        sta $FF02
        ; Select cartridge SND (position 2) while holding the analog master
        ; off until the physical PSG has been muted.  Bit 2 remains set for
        ; keyboard data access.
ats_audio_route
        lda #$34
        sta PIA_CRA
        lda #$3C
        sta PIA_CRB
        lda #$34
        sta PIA2_CRB
        clr tester_selected
        lda #$FF
        sta tester_pending
        ldx #tester_pending
        ldy #tester_dp_end-tester_pending
ats_zero
        clr ,x+
        leay -1,y
        cmpy #0
        bne ats_zero
        lda #$FF
        sta tester_pending
        clr tester_selected
        leax tester_palette,pcr
        ldy #PAL_BASE
        ldb #16
ats_palette
        lda ,x+
        sta ,y+
        decb
        bne ats_palette
        jsr audio_mute
ats_audio_master_on
        lda #$3C
        sta PIA2_CRB
        ; Some GMC/PSG paths retain the prior oscillator state across reset
        ; while the master is disabled.  Repeat the volume attenuation after
        ; enabling the master, matching the proven cue-start mute path.
        jsr audio_mute
ats_vbord_enable
        lda #VBORD_IRQ
        sta GIME_IRQEN
        lda GIME_IRQEN
        jsr draw_screen
ats_main
        jsr tester_wait_vbord
        jsr kbd_scan_and_publish
        ; Publish selection and mute replacement audio before redrawing.  The
        ; first command byte is emitted only after the potentially long draw.
        jsr audio_start_pending
        tst tester_ui_dirty
        beq ats_no_redraw
        clr tester_ui_dirty
        jsr draw_screen
ats_no_redraw
        ldd tester_frame_ctr
        addd #1
        std tester_serviced_ctr
        std tester_frame_ctr
        jsr audio_service
        bra ats_main

vbord_isr
        ldb GIME_IRQEN
        ldd tester_frame_ctr
        addd #1
        std tester_frame_ctr
        jsr kbd_scan_and_publish
        rti

tester_wait_vbord
        lda GIME_IRQEN
        bita #VBORD_IRQ
        beq tester_wait_vbord
        rts

        include "input.s"
        include "audio.s"
        include "render.s"
        include "audio-tester-assets.inc"
        include "gmc_sound_data.inc"

screen_title fcc "PENGO GMC CUE TESTER"
        fcb 0
screen_help fcc "KEY 0-9 PLAY CUE   SPACE STOP"
        fcb 0
screen_name_help fcc "SELECTED CUE"
        fcb 0

tester_palette
        fcb $00,$20,$10,$08,$30,$18,$28,$38
        fcb $04,$02,$01,$06,$03,$05,$07,$3F
tester_image_end
        end
