; FEAT-004 audio tester direct-page state. DP=$02, audio state <= 24 bytes.
        org     $0200
tester_pending          rmb 1
tester_selected         rmb 1
tester_frame_ctr        rmb 2
tester_serviced_ctr     rmb 2
tester_kbd_prev         rmb 8
tester_audio_ptr        rmb 2
tester_audio_wait       rmb 1
tester_audio_active     rmb 1
tester_audio_opcode     rmb 1
tester_audio_writes     rmb 1
tester_audio_missed     rmb 1
tester_ui_dirty         rmb 1
tester_key_scratch      rmb 1
tester_dp_end           equ *
TESTER_AUDIO_DP_BYTES   equ tester_dp_end-tester_pending
