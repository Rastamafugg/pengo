MAZE_DEFAULT_SEED equ $1235

maze_generate
        ldx #GRID
        lda #BLOCK_ICE
maze_fill
        sta ,x+
        cmpx #GRID+GRID_SIZE
        blo maze_fill
        clr GRID
        ldx #MAZE_MASK
        ldd #$003F
        std ,x++
        ldd #$7F7F
        std ,x++
        std ,x++
        std ,x++
        std ,x
        clr 1,x
        ldd #$0101
        std MAZE_SWEEP
maze_sweep_cell
        ldd MAZE_SWEEP
        std MAZE_WALK
        bsr maze_available
        bne maze_sweep_next
        lda #3
        bsr maze_scan_directions
        beq maze_sweep_next
maze_pick_direction
        lbsr maze_random
        anda #3
        pshs a
        bsr maze_neighbor
        puls a
        beq maze_pick_direction
        ldx #maze_cell_offsets
        lda a,x
        pshs a
        ldd MAZE_WALK
        bsr maze_coarse_index
        ldx #GRID
        abx
        puls a
        leax a,x
        clr ,x
        clr a,x
        ldd MAZE_NEXT
        std MAZE_WALK
        bsr maze_mask_pointer
        coma
        anda ,x
        sta ,x
        lda #2
        bsr maze_scan_directions
        bne maze_pick_direction
maze_sweep_next
        inc MAZE_SWEEP+1
        lda MAZE_SWEEP+1
        cmpa #8
        blo maze_sweep_cell
        lda #1
        sta MAZE_SWEEP+1
        inc MAZE_SWEEP
        lda MAZE_SWEEP
        cmpa #9
        blo maze_sweep_cell
        bra maze_place_objects

maze_scan_directions
        pshs a
        bsr maze_neighbor
        puls a
        bne maze_direction_found
        deca
        bpl maze_scan_directions
        clra
maze_direction_found
        rts

maze_neighbor
        lsla
        ldx #maze_coarse_offsets
        leax a,x
        ldd MAZE_WALK
        adda ,x
        addb 1,x
        std MAZE_NEXT
maze_available
        bsr maze_mask_pointer
        bita ,x
        rts

maze_mask_pointer
        ldx #MAZE_MASK
        leax a,x
        ldu #maze_bits
        lda b,u
        rts

maze_coarse_index
        deca
        lsla
        decb
        lslb
        exg a,b
maze_cell_index
        pshs b
        ldb #15
        mul
        addb ,s+
        rts

maze_random
        ldd MAZE_SEED
        aslb
        rola
        addd MAZE_SEED
        adda MAZE_SEED+1
        std MAZE_SEED
        rts

maze_place_objects
        lda #6
        sta MAZE_COUNT
maze_place_egg
        bsr maze_sample
        cmpa #5
        beq maze_egg_middle
        cmpa #7
        bne maze_egg_slot
maze_egg_middle
        cmpb #7
        beq maze_place_egg
        cmpb #9
        beq maze_place_egg
maze_egg_slot
        bsr maze_cell_index
        ldx #GRID
        abx
        lda ,x
        cmpa #BLOCK_ICE
        bne maze_place_egg
        lda #BLOCK_EGG_FLASH
        sta ,x
        dec MAZE_COUNT
        bne maze_place_egg
        lda #3
        sta MAZE_COUNT
maze_place_diamond
        bsr maze_sample
        bsr maze_cell_index
        ldx #GRID
        abx
        lda ,x
        cmpa #BLOCK_ICE
        bne maze_place_diamond
        lda #BLOCK_DIAMOND
        sta ,x
        dec MAZE_COUNT
        bne maze_place_diamond
        ldy #maze_spawn_candidates
maze_spawn_next
        ldd ,y++
        pshs d
        exg a,b
        bsr maze_cell_index
        ldx #GRID
        abx
        lda ,x
        puls d
        beq maze_spawn_ready
        cmpy #maze_spawn_end
        blo maze_spawn_next
        ldd #0
maze_spawn_ready
        lsla
        lsla
        lsla
        lsla
        lslb
        lslb
        lslb
        lslb
        std PLAYER_X
        rts

maze_sample
        bsr maze_random
        anda #7
        cmpa #6
        bhs maze_sample
        lsla
        inca
        sta MAZE_SAMPLE_Y
maze_sample_b
        lbsr maze_random
        anda #7
        cmpa #7
        bhs maze_sample_b
        lsla
        nega
        adda #13
        tfr a,b
        lda MAZE_SAMPLE_Y
        rts

maze_coarse_offsets
        fdb $0100,$FF00,$00FF,$0001
maze_cell_offsets
        fcb 1,-1,-15,15
maze_bits
        fcb 0,$40,$20,$10,$08,$04,$02,$01,0
maze_spawn_candidates
        fcb 8,6,9,6,7,6,8,5,8,7,7,5,7,7,9,5,9,7
maze_spawn_end
