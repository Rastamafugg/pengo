PIA_DRA equ $FF00
PIA_DDRB equ $FF02

kbd_scan_and_publish
        leas    -8,s
        tfr     s,u
        clrb
        leax    tester_column_drive,pcr
ats_scan
        lda     b,x
        sta     PIA_DDRB
        lda     PIA_DRA
        sta     b,u
        incb
        cmpb    #8
        blo     ats_scan
        leax    tester_key_table,pcr
        ldy     #tester_kbd_prev
        ldb     #TESTER_KEY_COUNT
ats_keys
        pshs    b
        ldb     ,x
        lda     b,u
        coma
        sta     tester_key_scratch
        lda     b,y
        anda    tester_key_scratch
        anda    1,x
        beq     ats_next
        lda     2,x
        sta     tester_pending
        inc     tester_ui_dirty
ats_next
        puls    b
        leax    3,x
        decb
        bne     ats_keys
        tfr     u,x
        ldy     #tester_kbd_prev
        ldb     #8
ats_copy
        lda     ,x+
        sta     ,y+
        decb
        bne     ats_copy
        leas    8,s
        rts

tester_column_drive fcb $FE,$FD,$FB,$F7,$EF,$DF,$BF,$7F

; Record: column, active-low row bit, cue ID. SPACE uses $FE stop marker.
tester_key_table
        include "keymap.inc"
TESTER_KEY_COUNT equ (*-tester_key_table)/3
