        pragma nodollarlocal,6809
        include "dp.inc"
        include "pengo-p6low-symbols.inc"
        org $E000
        setdp $00
        lbra p6_track_prepare

p6_track_prepare
        ldd GIME_PAR+4
        pshs d
        ldx #p6_track_sprite_recipes
p6_track_prepare_page
        lda ,x+
        sta GIME_PAR+5
        lda ,x+
        sta PHASE6_WORK
        ldy #$A000
p6_track_prepare_next
        lda ,x+
        sta GIME_PAR+4
        ldu ,x++
        pshs x,y
        ldx ,x
        ldy #GRID
p6_bitmap_decode
        lda ,u+
        pshs a
        lsra
        lsra
        lsra
        lsra
        lda a,x
        sta ,y+
        puls a
        anda #15
        lda a,x
        sta ,y+
        cmpy #GRID+128
        blo p6_bitmap_decode
        puls x,y
        lda 2,x
        sta $1818
        pshs x
        ldx #GRID
        ldd #0
        std $1810
        lda #16
        sta $1812
p6_bitmap_row
        pshs y
        ldy #$1800
        tst $1818
        bne p6_bitmap_odd
        ldd ,x++
        std ,y++
        ldd ,x++
        std ,y++
        ldd ,x++
        std ,y++
        ldd ,x++
        std ,y++
        bra p6_bitmap_row_ready
p6_bitmap_odd
        clrb
        lda #8
        sta $1813
p6_bitmap_shift
        lda ,x+
        pshs a
        lsra
        lsra
        lsra
        lsra
        pshs b
        ora ,s+
        sta ,y+
        puls b
        lslb
        lslb
        lslb
        lslb
        dec $1813
        bne p6_bitmap_shift
        stb ,y+
p6_bitmap_row_ready
        sty $1816
        puls y
        pshs x
        ldx #$1800
p6_bitmap_pair
        lda ,x
        beq p6_bitmap_skip
        ldd $1810
p6_bitmap_long_delta
        cmpd #255
        blo p6_bitmap_delta_ready
        pshs d
        ldd #$80FF
        std ,y++
        puls d
        subd #255
        bra p6_bitmap_long_delta
p6_bitmap_delta_ready
        stb 1,y
        clr $1810
        clr $1811
        lda ,x
        bita #$F0
        beq p6_bitmap_low
        bita #$0F
        beq p6_bitmap_high
        pshs y
        leay 2,y
        clrb
p6_bitmap_run
        lda ,x+
        sta ,y+
        incb
        cmpx $1816
        bhs p6_bitmap_run_done
        lda ,x
        bita #$F0
        beq p6_bitmap_run_done
        bita #$0F
        bne p6_bitmap_run
p6_bitmap_run_done
        pshs x
        ldx 2,s
        stb ,x
        puls x
        leas 2,s
        bra p6_bitmap_pair_next
p6_bitmap_low
        ldb #$82
        bra p6_bitmap_mask
p6_bitmap_high
        ldb #$81
p6_bitmap_mask
        stb ,y
        sta 2,y
        leay 3,y
        leax 1,x
        bra p6_bitmap_pair_next
p6_bitmap_skip
        ldd $1810
        addd #1
        std $1810
        leax 1,x
p6_bitmap_pair_next
        cmpx $1816
        blo p6_bitmap_pair
        puls x
        ldd $1810
        addd #152
        tst $1818
        beq p6_bitmap_stride
        subd #1
p6_bitmap_stride
        std $1810
        dec $1812
        lbne p6_bitmap_row
        ldd #0
        std ,y++
        puls x
        leax 3,x
        dec PHASE6_WORK
        lbne p6_track_prepare_next
        cmpx #p6_track_sprite_recipes_end
        lblo p6_track_prepare_page
        puls d
        std GIME_PAR+4
        rts

        include "pengo-phase6-prepare-data.inc"
        end

