; TY=0 exposes ROM at $8000-$BFFF, so the full 30,720-byte framebuffer must
; remain in writable low RAM.  $0800-$7FFF leaves DP and render state below it.
FB_VIRT equ $0800
RENDER_COL equ $0300
RENDER_ROW equ $0301
RENDER_PTR equ $0302
RENDER_DST equ $0304

draw_screen
        lda #$1F
        sta GIME_VRES
        lda #$80
        sta GIME_VMODE
        lda #$28
        sta GIME_BORDER
        ; MMU-off virtual $0800 is physical $70800: $70800 >> 11 = $E1.
ats_video_offset
        lda #$E1
        sta GIME_VOFF1
        clr GIME_VOFF0
        ldx #FB_VIRT
        ; 320x192 at four bits per pixel uses 30720 bytes.
        ldy #30720
        tfr y,u
ats_clear
        clr ,x+
        leau -1,u
        cmpu #0
        bne ats_clear
        ldx #screen_title
        lda #1
        ldb #0
        jsr draw_text
        ldx #screen_help
        lda #1
        ldb #22
        jsr draw_text
        ldx #screen_name_help
        lda #1
        ldb #20
        jsr draw_text
        include "menu.inc"
        jsr draw_selected_meta
        lda #$1E
        sta GIME_VRES
        rts

draw_selected_meta
        lda tester_selected
        ; tester_cue_meta_ptrs contains two-byte addresses, one per cue.
ats_meta_ptr_stride
        ldb #2
        mul
        leax tester_cue_meta_ptrs,pcr
        leax d,x
        ldx ,x
        lda #1
        ldb #20
        jsr draw_text
        rts

; X=zero-terminated string, A=column, B=character row.
draw_text
        sta RENDER_COL
        stb RENDER_ROW
        tfr x,u
        ldb RENDER_ROW
        aslb
        clra
        leay ats_row_offsets,pcr
        leay d,y
        ldd ,y
        addd #FB_VIRT
        tfr d,x
        ldb RENDER_COL
        clra
        ; One 8-pixel character occupies four packed 4bpp bytes.
        aslb
        aslb
        leax d,x
        stx RENDER_DST
ats_char
        lda ,u+
        beq ats_text_done
        suba #32
        tfr a,b
        clra
        aslb
        rola
        aslb
        rola
        aslb
        rola
        leay tester_glyphs,pcr
        leay d,y
        ldx RENDER_DST
        jsr draw_glyph
        ldx RENDER_DST
        leax 4,x
        stx RENDER_DST
        bra ats_char
ats_text_done
        rts

; X=destination framebuffer byte address, Y=source glyph data.
draw_glyph
        lda #8
        sta RENDER_COL
ats_glyph
        lda ,y+
        sta RENDER_ROW
        ldb #4
ats_glyph_pair
        clr RENDER_PTR
        asl RENDER_ROW
        bcc ats_glyph_low
        lda #$F0
        sta RENDER_PTR
ats_glyph_low
        asl RENDER_ROW
        bcc ats_glyph_store
        lda RENDER_PTR
        ora #$0F
        sta RENDER_PTR
ats_glyph_store
        lda RENDER_PTR
        sta ,x+
        decb
        bne ats_glyph_pair
        leax 156,x
        dec RENDER_COL
        bne ats_glyph
        rts

ats_row_offsets
        fdb $0000,$0500,$0A00,$0F00,$1400,$1900,$1E00,$2300
        fdb $2800,$2D00,$3200,$3700,$3C00,$4100,$4600,$4B00
        fdb $5000,$5500,$5A00,$5F00,$6400,$6900,$6E00,$7300
