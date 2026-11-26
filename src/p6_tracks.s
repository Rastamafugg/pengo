        pragma nodollarlocal,6809
        include "dp.inc"
        include "pengo-resident-symbols.inc"
        include "pengo-p6low-symbols.inc"
        include "pengo-phase6-tracks.inc"
        org $E000
        setdp $00
        lbra p6_track_step
        rts
        nop
        nop
        lbra p6_cache_slice
        lbra p6_cache_restore
        lbra p6_title_blit

; Opaque legend rectangles are verified black and never intersect the logo.
; The table binds each normal sparse source to identical packed pixels.
p6_title_blit
        stb PHASE6_WORK2
        ldy #p6_title_opaque
p6_title_bitmap_find
        lda ,y
        beq p6_title_bitmap_fault
        cmpa PHASE6_WORK2
        bne p6_title_bitmap_next
        cmpu 1,y
        beq p6_title_bitmap_found
p6_title_bitmap_next
        leay 5,y
        bra p6_title_bitmap_find
p6_title_bitmap_fault
        lda #6
        jmp runtime_fault
p6_title_bitmap_found
        ldu 3,y
        lda #16
        sta ROW_COUNT
p6_title_bitmap_row
        ldd ,u++
        std ,x
        ldd ,u++
        std 2,x
        ldd ,u++
        std 4,x
        ldd ,u++
        std 6,x
        leax 160,x
        dec ROW_COUNT
        bne p6_title_bitmap_row
        rts

p6_track_step
        ldx P6_TRACK_TIME
        cmpx #1
        bne p6_track_started
        lbsr p6_track_init
p6_track_started
        lda P6_TRACK_RENDER
        cmpa #2
        bne p6_track_erased
        pshs x
        lbsr p6_track_erase
        puls x
p6_track_erased
        cmpx P6_TRACK_LENGTH
        lbhi p6_track_clear
        lda GIME_PAR+5
        pshs a
        ldu #P6_TRACK_STATE
        ldy #P6_ACTORS
p6_track_actor
        ldx 1,u
        tst 3,u
        beq p6_track_command
        dec 3,u
        bra p6_track_move
p6_track_command
        lda ,u
        sta GIME_PAR+5
        lda ,x+
        bmi p6_track_special
        tfr a,b
        andb #7
        stb 3,u
        lsra
        lsra
        lsra
p6_track_vector
        asla
        pshs x
        ldx #p6_track_vectors
        ldd a,x
        std 4,u
        puls x
p6_track_move
        ldb 4,u
        sex
        addd 6,u
        std 6,u
        lda 8,u
        adda 5,u
        sta 8,u
        bra p6_track_store
p6_track_special
        cmpa #$F0
        bhs p6_track_control
        ldb ,x+
        stb 9,u
        anda #15
        bra p6_track_vector
p6_track_control
        beq p6_track_absolute
        cmpa #$F1
        beq p6_track_hold
        clr 6,u
        clr 7,u
        clr 8,u
        clr 9,u
        bra p6_track_store
p6_track_absolute
        ldd ,x++
        std 6,u
        ldd ,x++
        std 8,u
        bra p6_track_store
p6_track_hold
        lda ,x+
        sta 3,u
        clr 4,u
        clr 5,u
p6_track_store
        stx 1,u
        tst 13,u
        beq p6_track_pose_next
        dec 13,u
        bra p6_track_pose_ready
p6_track_pose_next
        lda 10,u
        sta GIME_PAR+5
        ldx 11,u
        lda ,x+
        sta 14,u
        lda ,x+
        sta 13,u
        stx 11,u
p6_track_pose_ready
        lda 14,u
        sta 9,u
        beq p6_track_hide
        deca
        ldb #6
        mul
        ldx P6_TRACK_POSES
        leax d,x
        ldd 6,u
        lsra
        rorb
        pshs b
        bcc p6_track_even
        leax 3,x
        lda #2
        bra p6_track_position
p6_track_even
        lda #1
p6_track_position
        sta 1,y
        lda ,x+
        sta ,y
        ldd ,x
        ldx P6_TRACK_OUT
        std ,x++
        stx P6_TRACK_OUT
        lda 8,u
        ldb #160
        mul
        addb ,s+
        adca #$20
        std 2,y
        bra p6_track_next
p6_track_hide
        clr 1,y
        ldd P6_TRACK_OUT
        addd #2
        std P6_TRACK_OUT
p6_track_next
        leay 4,y
        leau 15,u
        cmpy #P6_ACTORS+24
        lblo p6_track_actor
        ldx #P6_TRACK_POINTERS
        stx P6_TRACK_OUT
        puls a
        sta GIME_PAR+5
        rts

p6_track_clear
        ldx #P6_ACTORS+1
p6_track_clear_next
        clr ,x
        leax 4,x
        cmpx #P6_ACTORS+25
        blo p6_track_clear_next
        rts

p6_track_init
        asla
        ldy #p6_track_scenes
        ldy a,y
        ldd ,y++
        std P6_TRACK_LENGTH
        ldd ,y++
        std P6_TRACK_POSES
        ldd ,y++
        std P6_TRACK_DECOR
        ldx #P6_TRACK_POINTERS
        stx P6_TRACK_OUT
        ldu #P6_TRACK_STATE
p6_track_init_next
        lda ,y+
        sta ,u
        ldd ,y++
        std 1,u
        lda ,y+
        sta 10,u
        ldd ,y++
        std 11,u
        clr 13,u
        clr 14,u
        ldd #0
        std 3,u
        std 5,u
        std 7,u
        clr 9,u
        leau 15,u
        cmpu #P6_TRACK_STATE+90
        blo p6_track_init_next
        ldx P6_TRACK_TIME
        rts

p6_track_erase
        ldy #P6_OLD_ACTORS_A
        tst FB_BACK_ID
        beq p6_track_erase_actor
        ldy #P6_OLD_ACTORS_B
p6_track_erase_actor
        leau 24,y
        pshs u
p6_track_erase_next
        tst 1,y
        beq p6_track_erase_skip
        clr 1,y
        ldx 2,y
        ldu #0
        clra
        ldb #8
p6_track_erase_row
        stu ,x
        stu 2,x
        stu 4,x
        stu 6,x
        sta 8,x
        leax 160,x
        stu ,x
        stu 2,x
        stu 4,x
        stu 6,x
        sta 8,x
        leax 160,x
        decb
        bne p6_track_erase_row
p6_track_erase_skip
        leay 4,y
        cmpy ,s
        blo p6_track_erase_next
        leas 2,s
        ldu P6_TRACK_DECOR
        beq p6_track_erase_done
        jmp ,u
p6_track_erase_done
        rts

; A background snapshot reuses neutral sprite-template pages $17-$1B after boot.
; One 1024-byte copy per video frame; both MMU registers are restored.
p6_cache_slice
        ldd GIME_PAR+4
        pshs d
        lda P6_CACHE_SLICE
        lsra
        lsra
        lsra
        pshs a
        adda #$17
        sta GIME_PAR+5
        lda FB_BACK_ID
        ldb #FB_A_PAGE
        tsta
        beq p6_cache_source
        ldb #FB_B_PAGE
p6_cache_source
        addb ,s+
        stb GIME_PAR+4
        lda P6_CACHE_SLICE
        anda #7
        lsla
        lsla
        clrb
        addd #$8000
        tfr d,u
        adda #$20
        tfr d,y
        ldx #256
p6_cache_copy
        ldd ,u++
        std ,y++
        ldd ,u++
        std ,y++
        leax -1,x
        bne p6_cache_copy
        inc P6_CACHE_SLICE
        puls d
        std GIME_PAR+4
        lda P6_CACHE_SLICE
        cmpa #36
        rts

p6_cache_restore
        ldd GIME_PAR+4
        pshs d
        lda #6
        sta PHASE6_TMP
        ldy #P6_OLD_ACTORS_A
        tst FB_BACK_ID
        beq p6_cache_actor
        ldy #P6_OLD_ACTORS_B
p6_cache_actor
        lda 1,y
        lbeq p6_cache_next
        sta PHASE6_WORK2
        clr 1,y
        pshs y
        ldy 2,y
        ; These two even-aligned title legend actors have proven black
        ; underlays outside the changing logo. Avoid copying cached zeros.
        lda P6_SCREEN_ID
        cmpa #SCREEN_ATTRACT_TITLE
        bne p6_cache_rectangle
        cmpy #FB_BASE+88*160+52
        lbeq p6_cache_black
        cmpy #FB_BASE+112*160+52
        lbeq p6_cache_black
p6_cache_rectangle
        lda #16
        sta PHASE6_WORK
p6_cache_row
        cmpy #FB_BLACK_ROW
        lbhs p6_cache_done_actor
        tfr y,d
        suba #$20
        pshs b
        tfr a,b
        lsrb
        lsrb
        lsrb
        lsrb
        lsrb
        addb #$17
        cmpy #$A000
        bhs p6_cache_source4
        stb GIME_PAR+5
        anda #$1F
        adda #$A0
        bra p6_cache_source_set
p6_cache_source4
        stb GIME_PAR+4
        anda #$1F
        adda #$80
p6_cache_source_set
        puls b
        tfr d,x
        ; Map once per cache-page span. Recalculate only at a page crossing
        ; or in the clipped final rows of the display.
        cmpy #FB_BLACK_ROW-15*160-8
        lbhi p6_cache_slow_row
        cmpx #$BFF7
        lbhi p6_cache_slow_row
        lda PHASE6_WORK
        cmpa #16
        lbne p6_cache_span
        cmpx #$2000-15*160-9+$A000
        lbhi p6_cache_span
        tfr x,u
        lda PHASE6_WORK2
        cmpa #1
        lbeq p6_cache_full_even
p6_cache_copy8 macro
        pulu d,x
        std ,y
        stx 2,y
        pulu d,x
        std 4,y
        stx 6,y
        endm
p6_cache_row8 macro
        p6_cache_copy8
        leau 152,u
        leay 160,y
        endm
p6_cache_row9 macro
        p6_cache_copy8
        lda ,u+
        sta 8,y
        leau 151,u
        leay 160,y
        endm
; One complete in-page rectangle, with no row-loop or boundary overhead.
p6_cache_full_odd
        p6_cache_row9
        p6_cache_row9
        p6_cache_row9
        p6_cache_row9
        p6_cache_row9
        p6_cache_row9
        p6_cache_row9
        p6_cache_row9
        p6_cache_row9
        p6_cache_row9
        p6_cache_row9
        p6_cache_row9
        p6_cache_row9
        p6_cache_row9
        p6_cache_row9
        p6_cache_row9
        lbra p6_cache_fast_done
p6_cache_full_even
        p6_cache_row8
        p6_cache_row8
        p6_cache_row8
        p6_cache_row8
        p6_cache_row8
        p6_cache_row8
        p6_cache_row8
        p6_cache_row8
        p6_cache_row8
        p6_cache_row8
        p6_cache_row8
        p6_cache_row8
        p6_cache_row8
        p6_cache_row8
        p6_cache_row8
        p6_cache_row8
        lbra p6_cache_fast_done
p6_cache_span
        lda PHASE6_WORK2
        cmpa #1
        beq p6_cache_even_begin
        tfr x,u
p6_cache_fast_row
        pulu d,x
        std ,y
        stx 2,y
        pulu d,x
        std 4,y
        stx 6,y
        lda ,u+
        sta 8,y
        leau 151,u
        leay 160,y
        dec PHASE6_WORK
        beq p6_cache_fast_done
        cmpu #$BFF7
        bls p6_cache_fast_row
        ldd 2,s
        std GIME_PAR+4
        lbra p6_cache_row
p6_cache_fast_done
        ldd 2,s
        std GIME_PAR+4
        bra p6_cache_done_actor
p6_cache_even_begin
        tfr x,u
p6_cache_even_row
        pulu d,x
        std ,y
        stx 2,y
        pulu d,x
        std 4,y
        stx 6,y
        leau 152,u
        leay 160,y
        dec PHASE6_WORK
        beq p6_cache_fast_done
        cmpu #$BFF7
        bls p6_cache_even_row
        ldd 2,s
        std GIME_PAR+4
        lbra p6_cache_row
p6_cache_slow_row
        cmpx #$BFF7
        bhi p6_cache_boundary
        ldd ,x
        std ,y
        ldd 2,x
        std 2,y
        ldd 4,x
        std 4,y
        ldd 6,x
        std 6,y
        lda 8,x
        sta 8,y
        bra p6_cache_row_done
p6_cache_boundary
        ldb #9
p6_cache_byte
        lda ,x+
        sta ,y+
        cmpx #$C000
        bne p6_cache_byte_next
        inc GIME_PAR+5
        ldx #$A000
p6_cache_byte_next
        decb
        bne p6_cache_byte
        leay -9,y
p6_cache_row_done
        ldd 2,s
        std GIME_PAR+4
        leay 160,y
        dec PHASE6_WORK
        lbne p6_cache_row
p6_cache_done_actor
        puls y
        bra p6_cache_next
p6_cache_black
        tfr y,x
        ldu #0
        ldb #16
p6_cache_black_row
        stu ,x
        stu 2,x
        stu 4,x
        stu 6,x
        leax 160,x
        decb
        bne p6_cache_black_row
        puls y
p6_cache_next
        leay 4,y
        dec PHASE6_TMP
        lbne p6_cache_actor
p6_cache_done
        puls d
        std GIME_PAR+4
        rts

        include "pengo-phase6-tracks-data.inc"
        end

