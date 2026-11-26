        pragma nodollarlocal,6809
        include "dp.inc"
        include "pengo-resident-symbols.inc"
        include "pengo-p6low-symbols.inc"
        include "pengo-phase6-polish.inc"
        org $E000
        setdp $00
        lbra p6_polish_glyph
        lbra p6_aurora_tick
        lbra p6_event_tile
        lbra p6_event_tick
        lbra p6_logo_tick
        include "pengo-phase6-polish-data.inc"

p6_polish_glyph
p6_draw_cached_3
        pshs x,y,u
        ldu #p6_menu_font_3
p6_draw_cached
        ldb #32
        mul
        leau d,u
        tfr x,y
p6_copy_glyph_row macro
        pulu d,x
        std \1,y
        stx \1+2,y
        endm
        p6_copy_glyph_row 0
        p6_copy_glyph_row 160
        p6_copy_glyph_row 320
        p6_copy_glyph_row 480
        p6_copy_glyph_row 640
        p6_copy_glyph_row 800
        p6_copy_glyph_row 960
        p6_copy_glyph_row 1120
        puls x,y,u
        leax 4,x
        rts

p6_aurora_tick
        ldx P6_AURORA_CURSOR
        bne p6_aurora_ready
        ldx #p6_aurora_steps
p6_aurora_ready
        ldd P6_TIMER
        cmpd ,x
        blo p6_aurora_hold
        leax 2,x
        ldy #NEXT_PALETTE
p6_aurora_copy
        ldd ,x++
        std ,y++
        cmpy #NEXT_PALETTE+16
        blo p6_aurora_copy
        stx P6_AURORA_CURSOR
        lda #1
        sta PALETTE_DIRTY
p6_aurora_hold
        rts
p6_event_tick
        lda #12
        sta P6_EVENT_BUDGET
        tst P6_EVENT_PENDING
        beq p6_event_fresh
        ldx #P6_EVENT_A
        tst FB_BACK_ID
        beq p6_event_continue_owner
        ldx #P6_EVENT_B
p6_event_continue_owner
        pshs x
        lbra p6_event_quarter
p6_event_fresh
        clr P6_EVENT_WRITES
        lda GIME_PAR+5
        sta P6_EVENT_FB_PAGE
        ldx #P6_EVENT_A
        tst FB_BACK_ID
        beq p6_event_owner
        ldx #P6_EVENT_B
p6_event_owner
        pshs x
        lda ,x
        bne p6_event_resume
        ldu #p6_events_attract_demo_horiz
        lda P6_SCREEN_ID
        cmpa #SCREEN_ATTRACT_DEMO_HORIZ
        beq p6_event_begin
        ldu #p6_events_attract_demo_vert
p6_event_begin
        lda ,u+
        sta ,x
        ldd ,u
        std 1,x
p6_event_resume
        lda ,x
        sta P6_EVENT_PAGE
        sta GIME_PAR+5
        ldu 1,x
p6_event_frame
        ldd ,u
        cmpd #$FFFE
        lbeq p6_event_chain
        cmpd P6_TRACK_TIME
        lbhi p6_event_done
        leau 2,u
        lda ,u+
        sta P6_EVENT_COUNT
        beq p6_event_frame
        lda #1
        sta P6_EVENT_WRITES
p6_event_patch
        lda ,u+
        pshs a
        anda #15
        ldb #10
        mul
        tfr b,a
        puls b
        andb #$F0
        lsrb
        addd #FB_BASE+1280+8
        std P6_EVENT_BOX
        lda ,u+
        ldb #5
        mul
        addd #p6_event_patterns
        std P6_EVENT_PATTERN
        stu P6_EVENT_PTR
        lda P6_EVENT_FB_PAGE
        sta GIME_PAR+5
        ldu P6_EVENT_PATTERN
        lda ,u+
        sta P6_EVENT_MASK
        stu P6_EVENT_PATTERN
        clr P6_EVENT_QUARTER
p6_event_quarter
        lda P6_EVENT_QUARTER
        cmpa #4
        bhs p6_event_block_done
        lsr P6_EVENT_MASK
        bcc p6_event_quarter_next
        ldu P6_EVENT_PATTERN
        lda ,u
        ldb #32
        mul
        addd #p6_event_tiles
        std P6_EVENT_TILE
        ldx P6_EVENT_BOX
        lda P6_EVENT_QUARTER
        bita #2
        beq p6_event_top
        leax 1280,x
p6_event_top
        bita #1
        beq p6_event_left
        leax 4,x
p6_event_left
        lbsr p6_event_tile
        dec P6_EVENT_BUDGET
p6_event_quarter_next
        ldd P6_EVENT_PATTERN
        addd #1
        std P6_EVENT_PATTERN
        inc P6_EVENT_QUARTER
        tst P6_EVENT_BUDGET
        beq p6_event_yield
        bra p6_event_quarter
p6_event_block_done
        lda P6_EVENT_PAGE
        sta GIME_PAR+5
        ldu P6_EVENT_PTR
        dec P6_EVENT_COUNT
        lbne p6_event_patch
        lbra p6_event_frame
p6_event_chain
        lda 2,u
        sta P6_EVENT_PAGE
        ldu 3,u
        sta GIME_PAR+5
        lbra p6_event_frame
p6_event_done
        puls x
        lda P6_EVENT_PAGE
        sta ,x
        stu 1,x
        lda P6_EVENT_FB_PAGE
        sta GIME_PAR+5
        tst P6_EVENT_WRITES
        beq p6_event_complete
        lda #2
        sta P6_EVENT_PENDING
        clra
        rts
p6_event_complete
        clra
        sta P6_EVENT_PENDING
        inca
        rts
p6_event_yield
        ; Store the owner's pointer while the quarter loop retains its own cursor.
        leas 2,s
p6_event_yield_saved
        lda #1
        sta P6_EVENT_PENDING
        lda P6_EVENT_FB_PAGE
        sta GIME_PAR+5
        clra
        rts

; Copy the 8x8 cell to BACK and its immutable-background cache. Restore PAR5.
p6_event_tile
        pshs x
        ldu P6_EVENT_TILE
        bsr p6_event_rows
        puls d
        suba #$20
        pshs b
        tfr a,b
        lsrb
        lsrb
        lsrb
        lsrb
        lsrb
        addb #$17
        stb GIME_PAR+5
        anda #$1F
        adda #$A0
        puls b
        tfr d,x
        ldu P6_EVENT_TILE
        bsr p6_event_rows
        lda P6_EVENT_FB_PAGE
        sta GIME_PAR+5
        rts
p6_event_rows
        ldy #8
p6_event_row
        ldd ,u++
        std ,x
        ldd ,u++
        std 2,x
        leax 160,x
        cmpx #$C000
        blo p6_event_no_cross
        leax -$2000,x
        inc GIME_PAR+5
p6_event_no_cross
        leay -1,y
        bne p6_event_row
        rts
p6_logo_tick
        ldd P6_TRACK_TIME
        cmpd #429
        lblo p6_logo_hold
        ldd P6_TRACK_STATE+6
        subd #88
        lblo p6_logo_hold
        lsra
        rorb
        lsra
        rorb
        lsra
        rorb
        cmpb #18
        bls p6_logo_target
        ldb #18
p6_logo_target
        ldu #P6_LOGO_A
        tst FB_BACK_ID
        beq p6_logo_owner
        ldu #P6_LOGO_B
p6_logo_owner
        cmpb ,u
        lbls p6_logo_hold
        pshs u
        lda ,u
        inc ,u
        pshs a
        ldd GIME_PAR+4
        pshs d
        lda #$17
        sta GIME_PAR+4
        lda #$14
        sta GIME_PAR+5
        lda 2,s
        clrb
        addd #$A000
        tfr d,u
        ldb 2,s
        lslb
        lslb
        clra
        addd #FB_BASE+16*160+44
        tfr d,x
        addd #$6000
        tfr d,y
        ; Every one of the 18 logo columns crosses the cache page after
        ; 35 rows (screen rows 16..50), then uses 29 rows in the next page.
        ; Unroll within each span instead of testing the MMU boundary per row.
        lda #7
        sta PHASE6_WORK
p6_logo_row macro
        pulu d
        std ,x
        std ,y
        pulu d
        std 2,x
        std 2,y
        leax 160,x
        leay 160,y
        endm
p6_logo_copy
        p6_logo_row
        p6_logo_row
        p6_logo_row
        p6_logo_row
        p6_logo_row
        dec PHASE6_WORK
        bne p6_logo_copy
        leay -$2000,y
        inc GIME_PAR+4
        lda #7
        sta PHASE6_WORK
p6_logo_copy_second
        p6_logo_row
        p6_logo_row
        p6_logo_row
        p6_logo_row
        dec PHASE6_WORK
        bne p6_logo_copy_second
        p6_logo_row
        puls d
        std GIME_PAR+4
        leas 3,s
p6_logo_hold
        rts
        end

