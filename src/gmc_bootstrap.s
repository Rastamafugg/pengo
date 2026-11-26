        pragma nodollarlocal,6809
        include "dp.inc"

RESIDENT_STAGE  equ $21
ASSETS_STAGE    equ $22
OVERLAY_STAGE   equ $23

        org $C000
        fcc "DK"
boot_entry
        orcc #$50
        clr GIME_INIT1
        lda #$38
        sta GIME_PAR
        lda #RESIDENT_PAGE
        sta GIME_PAR+6
        lda #CORE_PAGE
        sta GIME_PAR+7
        lda #INIT0_NATIVE
        sta GIME_INIT0
        sta SAM_CART
        clr GIME_IRQ
        clr GIME_FIRQ
        lds #STACK_TOP
        clra
        tfr a,dp
        setdp $00
        ldx #BOOT_FLAG
boot_clear_proof
        clr ,x+
        cmpx #BOOT_STREAMS_DONE+1
        blo boot_clear_proof
        lda #$34
        sta PIA2_CRB
        sta SAM_FAST
        lda #$9F
        bsr boot_psg_write
        lda #$BF
        bsr boot_psg_write
        lda #$DF
        bsr boot_psg_write
        lda #$FF
        bsr boot_psg_write
        leax loader_start,pcr
        ldy #LOADER_RAM
boot_relocate
        lda ,x+
        sta ,y+
        cmpy #LOADER_RAM+loader_end-loader_start
        blo boot_relocate
        jmp LOADER_RAM

boot_psg_write
        sta GMC_PSG
        nop
        nop
        nop
        nop
        rts

loader_start
        lda #2
boot_select_signature2
        sta GMC_BANK
        ldd BANK_SIGNATURE_ADDRESS
        std BOOT_SIG2
        cmpd #BANK_2_SIGNATURE
        lbne bad_signature2
        lda #3
boot_select_signature3
        sta GMC_BANK
        ldd BANK_SIGNATURE_ADDRESS
        std BOOT_SIG3
        cmpd #BANK_3_SIGNATURE
        lbne bad_signature3
        lda #$5A
        sta BOOT_PROOF

        ifndef PHASE6
        lda #RESIDENT_STAGE
        sta GIME_PAR+5
        lda #1
boot_select_resident
        sta GMC_BANK
        ldx #$C000
        ldy #$A000
        ldu #$2000
        lbsr copy_words
        lda #ASSETS_STAGE
        sta GIME_PAR+5
        ldx #$E000
        ldy #$A000
        ifdef PHASE2
        ldu #CORE_ASSET_BYTES
        else
        ldu #$1E00
        endc
        lbsr copy_words

        ifdef PHASE4
        ldx #LOW_MODULE_ROM
        ldy #LOW_MODULE_RAM
        ldu #LOW_MODULE_BYTES
        lbsr copy_words
        endc
        endc
        ifndef PHASE2
        lda #FB_A_PAGE
        sta GIME_PAR+1
        inca
        sta GIME_PAR+2
        inca
        sta GIME_PAR+3
        inca
        sta GIME_PAR+4
        inca
        sta GIME_PAR+5
        endc
        leax boot_stream_table,pcr
boot_next_stream
        lda ,x+
boot_select_stream
        sta GMC_BANK
        ifdef PHASE2
        lda ,x+
        ifdef PHASE4
        cmpa #$3C
        blo boot_stream_page_ok
        suba #$19
boot_stream_page_ok
        endc
        sta GIME_PAR+5
        endc
        ldd 2,x
        std BOOT_SRC_END
        ldd 4,x
        std BOOT_DST_START
        ldd 6,x
        std BOOT_DST_END
        ldy 4,x
        ldu ,x
        leax 8,x
        pshs x
        tfr u,x
        bsr expand_stream
        puls x
        inc BOOT_STREAMS_DONE
        lda BOOT_STREAMS_DONE
        cmpa #BOOT_STREAM_COUNT
        blo boot_next_stream

boot_allram
        sta SAM_ALLRAM
        lda #RESIDENT_STAGE
        sta GIME_PAR+4
        lda #ASSETS_STAGE
        sta GIME_PAR+5
        ldx #$8000
        ldy #$C000
        ldu #$2000
        bsr copy_words
        ldx #$A000
        ldy #$E000
        ifdef PHASE2
        ldu #CORE_ASSET_BYTES
        else
        ldu #$1E00
        endc
        bsr copy_words
        ifdef PHASE4
        lda #OVERLAY_STAGE
        sta GIME_PAR+4
        lda #$3C
        sta GIME_PAR+5
        ldx #$8000
        ldy #$A000
        ldu #$1E00
        bsr copy_words
        lda #OVERLAY_STAGE+1
        sta GIME_PAR+4
        lda #$3D
        sta GIME_PAR+5
        ldx #$8000
        ldy #$A000
        ldu #$1E00
        bsr copy_words
        endc
        lda #FB_A_PAGE+3
        sta GIME_PAR+4
        inca
        sta GIME_PAR+5
        lda #CORE_PAGE
        sta GIME_PAR+7
        lda #$A5
        sta BOOT_FLAG
        jmp $C002

copy_words
        ldd ,x++
        std ,y++
        leau -2,u
        cmpu #0
        bne copy_words
        rts

        ifdef PHASE6
expand_stream
        tfr y,u
        lbsr zx0_decompress
        tfr u,y
        cmpx BOOT_SRC_END
        lbne bad_stream
        cmpy BOOT_DST_END
        lbne bad_stream
        rts
ZX0_VAR1 equ BOOT_LZ_FLAGS
ZX0_VAR2 equ BOOT_LZ_BITS
        include "zx0.s"
        else
expand_stream
        clr BOOT_LZ_BITS
lz_token
        cmpy BOOT_DST_END
        beq lz_end
        tst BOOT_LZ_BITS
        bne lz_have_flags
        cmpx BOOT_SRC_END
        bhs bad_stream
        lda ,x+
        sta BOOT_LZ_FLAGS
        lda #8
        sta BOOT_LZ_BITS
lz_have_flags
        dec BOOT_LZ_BITS
        lsr BOOT_LZ_FLAGS
        bcc lz_match
        cmpx BOOT_SRC_END
        bhs bad_stream
        lda ,x+
        sta ,y+
        bra lz_token
lz_match
        leau 2,x
        cmpu BOOT_SRC_END
        bhi bad_stream
        ldd ,x++
        andb #$0F
        addb #3
        stb BOOT_LZ_LENGTH
        ldd -2,x
        lsra
        rorb
        lsra
        rorb
        lsra
        rorb
        lsra
        rorb
        cmpd #0
        beq bad_stream
        coma
        comb
        addd #1
        leau d,y
        cmpu BOOT_DST_START
        blo bad_stream
lz_copy_match
        cmpy BOOT_DST_END
        bhs bad_stream
        lda ,u+
        sta ,y+
        dec BOOT_LZ_LENGTH
        bne lz_copy_match
        bra lz_token
lz_end
        cmpx BOOT_SRC_END
        bne bad_stream
        rts

        endc
bad_signature2
        lda #2
        bra boot_failed
bad_signature3
        lda #3
        bra boot_failed
bad_stream
        lda #4
boot_failed
        sta BOOT_ERROR
boot_halt
        bra boot_halt

        include "pengo-boot-streams.inc"
loader_end
        end
