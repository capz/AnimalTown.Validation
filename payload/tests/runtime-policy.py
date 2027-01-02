"""Host regressions for the source and artifact gates. No guest instrumentation."""
import runpy
import tempfile
from pathlib import Path

check = runpy.run_path('tools/check-runtime.py')
# Menu transitions may hide the panel, but only /stats can request it.
game = Path('game/AnimalTown.GameCube')
writers = [(p.name, line.strip()) for p in game.glob('*.cs') for line in p.read_text().splitlines()
           if 'session.StatsRequested=' in line.replace(' ', '')]
assert writers == [('TownGame.Chat.cs', 'session.StatsRequested=line.Value==1;')]
with tempfile.TemporaryDirectory() as work:
    root = Path(work)
    (root/'source').mkdir()
    makefile = root/'Makefile'
    makefile.write_text('DND_HEAP_STORAGE := dynamic\n'
                        'DND_MANAGED_HEAP_BYTES ?= 5373952\n')
    (root/'build').mkdir()
    flags = root/'build/.dnd-native-flags'
    good = 'powerpc-eabi-gcc\n-O3 -DDND_MANAGED_HEAP_BYTES=5373952 -flto'
    flags.write_text(good)
    assert check['audit_flags'](root) == 5373952
    for invalid in [good.replace('5373952','6291456'), good+' -DDND_SAMPLE_CONTROLS',
                    good+' -DDND_MANAGED_HEAP_BYTES=8192', good+' -DDND_NO_TELEMETRY']:
        flags.write_text(invalid)
        try:
            check['audit_flags'](root)
        except ValueError:
            continue
        raise AssertionError('Accepted conflicting build flags')
    program = root/'source/generated_program.c'
    control = ('dnd_performance_set_visible(0);\ndnd_application_poll();\ndnd_gc_frame_push_compact(&frame, NULL, 0, roots, 8);\n'
               'dnd_value_AnimalTown_Domain_AnimalTown_ProfileCodec_Decode();\n'
               'intptr_t dnd_value_Game_TitleScreen_SubmitFramePart_abcdef(void) {\n'
               '  v1 = 0;\n  (void)dnd_value_SDK_DebugOverlay_set_PerformanceVisible_abcdef(v1);\n}\n'
               'intptr_t dnd_value_Game_TownGame_RunDebugCommand_abcdef(void) {\n'
               '  (void)dnd_value_Game_TownGame_ApplyStatsVisibility_abc(v1);\n}\n'
               'intptr_t dnd_value_Game_TownGame_Input_abcdef(void) {\n'
               '  (void)dnd_value_Game_TownGame_ApplyStatsVisibility_abc(v1);\n}\n'
               'intptr_t dnd_value_Game_TownGame_ApplyStatsVisibility_abc(void) {\n'
               '  (void)dnd_value_SDK_DebugOverlay_set_PerformanceVisible_abcdef(v2);\n}\n')
    program.write_text(control)
    assert check['audit_generated'](root) == dict(shared=1, compact=1, overlay=1)
    for negative in [control + owner + '();\n' for owner in
                     ['dnd_value_AnimalTown_GameCube_FrameProfile_Draw_abcdef',
                      'dnd_value_AnimalTown_Domain_AnimalTown_ProfileCapture_Begin_abcdef',
                      'dnd_value_Hypercube_Core_Hypercube_RenderCounters_Reset_abcdef',
                      'animaltown_frame_dump', 'animaltown_water_probe_enable']] + [
            control.replace('v1 = 0;', 'v1 = 1;'),
            control.replace('TownGame_RunDebugCommand', 'TownGame_DebugMenu'),
            control + 'dnd_performance_set_visible(1);',
            control + 'dnd_async_timer_late(5);',
            control.replace('dnd_application_poll();', ''),
            control.replace('dnd_gc_frame_push_compact', 'dnd_gc_frame_push')]:
        program.write_text(negative)
        try:
            check['audit_generated'](root)
        except ValueError:
            continue
        raise AssertionError('Invalid runtime candidate accepted')
    for needle in ('ANIMALTOWN QUALIFICATION', 'Export profiling capture'):
        assert needle in check['MARKERS']
print('Runtime policy rejects profiling roots and missing compiler optimizations')
