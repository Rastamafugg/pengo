input_scan
        clr INPUT_PHYSICAL
        ldx #key_matrix
input_column
        lda ,x+
        sta PIA_COLUMNS
        lda PIA_ROWS
        anda #$7F
        bita #$08
        bne input_next_key
        lda ,x
        ora INPUT_PHYSICAL
        sta INPUT_PHYSICAL
input_next_key
        leax 1,x
        cmpx #key_matrix_end
        blo input_column
        lda #$FF
        sta PIA_COLUMNS
        lda INPUT_OVERRIDE
        bita #KEY_OVERRIDE
        bne input_normalize
        lda INPUT_PHYSICAL
input_normalize
        anda #$1F
        tfr a,b
        eora INPUT_HELD
        anda #KEY_PUSH
        stb INPUT_HELD
        pshs b
        anda ,s+
        sta INPUT_PUSH_EDGE
        clra
        andb #$0F
        beq input_no_direction
input_direction
        lsrb
        bcs input_direction_ready
        inca
        bra input_direction
input_no_direction
        lda #DIR_NONE
input_direction_ready
        sta REQUEST_DIR
        rts

key_matrix
        fcb $F7,KEY_UP,$EF,KEY_DOWN,$DF,KEY_LEFT,$BF,KEY_RIGHT
        fcb $7F,KEY_PUSH,$FB,KEY_PUSH
key_matrix_end
