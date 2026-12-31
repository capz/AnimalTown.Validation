"""Prove capture storage from fresh C emitted by the pinned SDK, without a hardware claim.

PowerPC assertions use its real compiler/ABI. The emitted constructor then runs
unchanged with the actual game allocator on the host ABI, normally and under GC
stress, against bump allocation and separated free holes. Host execution is
reported separately and is never presented as PowerPC execution.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import struct
import subprocess


def run(args):
    result = subprocess.run([str(x) for x in args], text=True, capture_output=True)
    if result.returncode:
        raise RuntimeError(f"{args[0]} failed ({result.returncode}):\n{result.stdout[-4000:]}{result.stderr[-4000:]}")
    return result.stdout.strip()


def body(text, pattern):
    matches = list(re.finditer(pattern, text, re.M))
    if len(matches) != 1:
        raise RuntimeError(f"Expected one emitted definition: {pattern}")
    start = matches[0].start()
    opening = text.index('{', matches[0].end() - 1)
    depth = 1
    at = opening + 1
    while depth:
        depth += (text[at] == '{') - (text[at] == '}')
        at += 1
    return text[start:at], matches[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-root', type=Path, required=True)
    parser.add_argument('--native-root', type=Path, required=True, help='Fresh --bundle output from the pinned SDK')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    root, native, output = (x.resolve() for x in (args.source_root, args.native_root, args.output))
    sdk_version = json.loads((root / 'global.json').read_text())['msbuild-sdks']['DolphinDotNet.Sdk']
    reviewed_sdks = {'0.1.0-preview.392.1', '0.1.0-preview.398.1', '0.1.0-preview.416.1',
                     '0.1.0-preview.419.1', '0.1.0-preview.424.1', '0.1.0-preview.426.1',
                     '0.1.0-preview.431.1', '0.1.0-preview.433.1', '0.1.0-preview.441.1', '0.3.0'}
    if sdk_version not in reviewed_sdks:
        raise RuntimeError(f'Review the capture footprint proof before changing to SDK {sdk_version}')
    if output == native or native in output.parents:
        raise RuntimeError('Proof output must be separate from the emitted bundle')
    output.mkdir(parents=True, exist_ok=True)
    generated = native / 'source/generated_program.c'
    text = generated.read_text()
    ctor, match = body(text, r'^intptr_t (dnd_value_[A-Za-z0-9_]*ProfileCapture__ctor_[a-f0-9]+)\(intptr_t a0, intptr_t a1, intptr_t a2\) \{')
    ctor_name = match[1]
    descriptors = re.findall(r'^(?:static const uint32_t dnd_refs_AnimalTown_ProfileCapture\[\] = .*;|const DndType dnd_type_AnimalTown_ProfileCapture = .*;)$', text, re.M)
    assert len(descriptors) == 2, 'Actual capture descriptor/reference map missing'
    shape = re.search(r'dnd_type_AnimalTown_ProfileCapture = \{"AnimalTown.ProfileCapture", &DND_TYPE_OBJECT, (sizeof\(DndObject\)\+\d+u),', descriptors[1])
    assert shape, 'Unknown emitted capture object-size expression'
    object_size = shape[1]
    arrays = re.findall(r'(v\d+) = (\d+);\s+v\d+ = \(intptr_t\)dnd_managed_array_new_typed\(dnd_value_heap, \(uint32_t\)\1, (\d+)u, &(DND_TYPE_[A-Z0-9_]+), false\);', ctor)
    lengths = [int(x[1]) for x in arrays]
    elements = [int(x[2]) for x in arrays]
    assert lengths == [3840, 32, 16, 32, 256, 512, 32], 'Capture array shape changed; review its reserve'
    assert elements == [4] * 7 and ctor.count('dnd_managed_array_new_typed(') == 7
    assert not re.search(r'dnd_(?:object_new|string_[a-z_]+|managed_array_new_shaped)\(', ctor), 'Unexpected constructor allocation'
    assert re.search(r'dnd_object_new\(dnd_value_heap, &dnd_type_AnimalTown_ProfileCapture\);\s+\(void\)' + re.escape(ctor_name), text)

    includes = output / 'include'
    shutil.copytree(native / 'include', includes, dirs_exist_ok=True)
    header = includes / 'dnd_managed.h'
    header_text = header.read_text()
    assert header_text.count('    void *free_list;') == 1
    assert 'qualification_occupied' not in header_text, 'Expected a fresh, unpatched SDK bundle'
    header.write_text(header_text.replace('    void *free_list;', '    void *free_list;\n    void *allocation_tail;\n    size_t qualification_occupied;\n    size_t qualification_peak;\n    uint32_t qualification_epoch;'))
    runtime = (native / 'source/managed_runtime.c').read_text()
    block, _ = body(runtime, r'^typedef struct DndHeapBlock \{')
    block += ' DndHeapBlock;'
    start = runtime.index('static void rebuild_free_list(DndManagedHeap *heap) {')
    end = runtime.index('DndObject *dnd_object_new(', start)
    runtime_file = output / 'managed_runtime.c'
    runtime_file.write_text(runtime[:start] + '#include "native-managed-allocator.inc"\n\n' + runtime[end:])
    for name in ('native-managed-allocator.inc', 'native-frame-counters.h', 'native-qualification-memory.inc'):
        shutil.copyfile(root / 'tools' / name, includes / name)

    common = '#include "dnd_managed.h"\n' + block + '\n#define A8(n) (((n)+7u)&~7u)\n'
    expression = '+'.join(f'(A8(sizeof(DndArray)+{n}u*{e}u)+H)' for n, e in zip(lengths, elements))
    proof = common + f'''
enum {{ H=A8(sizeof(DndHeapBlock)), MINIMUM_TAIL=H+A8(sizeof(DndObject)+8u),
 CAPTURE_SIZE={object_size}, FRESH=H+A8(CAPTURE_SIZE)+{expression},
 SLACK=MINIMUM_TAIL-8u, WORST=FRESH+8u*SLACK, RESERVE=20480u }};
_Static_assert(sizeof(void*)==4,"Requires the PowerPC32 ABI");
_Static_assert(sizeof(DndObject)==8&&sizeof(DndArray)==24&&H==16,"Pinned SDK layout changed");
_Static_assert(CAPTURE_SIZE==368,"Review changed emitted object layout");
_Static_assert(FRESH==19544&&SLACK==24&&WORST==19736,"Capture footprint changed");
_Static_assert(WORST<=RESERVE,"Capture exceeds its unchanged reserve");
__attribute__((used,section(".capture_proof"))) const uint32_t capture_proof[]={{
 1,sizeof(void*),sizeof(DndObject),sizeof(DndArray),H,CAPTURE_SIZE,FRESH,8,SLACK,WORST,RESERVE,RESERVE-WORST
}};
'''
    ppc_source = output / 'capture-layout-ppc.c'
    ppc_source.write_text(proof)
    ppc_object, ppc_binary = output / 'capture-layout-ppc.o', output / 'capture-layout-ppc.bin'
    cross = shutil.which('powerpc-eabi-gcc')
    objcopy = shutil.which('powerpc-eabi-objcopy')
    assert cross and objcopy, 'Pinned PowerPC toolchain required'
    run([cross, '-std=c11', '-Wall', '-Wextra', '-Werror', '-I' + str(includes), '-c', ppc_source, '-o', ppc_object])
    run([objcopy, '-O', 'binary', '--only-section=.capture_proof', ppc_object, ppc_binary])
    values = struct.unpack('>12I', ppc_binary.read_bytes())
    assert values == (1, 4, 8, 24, 16, 368, 19544, 8, 24, 19736, 20480, 744)

    requests = ','.join(f'A8(sizeof(DndArray)+{n}u*{e}u)' for n, e in zip(lengths, elements))
    host = common + '#include "native-frame-counters.h"\n#include <assert.h>\n#include <stdio.h>\n#include <stdlib.h>\n#include <string.h>\n'
    host += '\n'.join(descriptors) + '\nstatic DndManagedHeap *dnd_value_heap;\nTownFrameCounters town_frame_counters;\nvoid dnd_async_poll(void){}\n' + ctor
    host += f'''
static const size_t requests[]={{ A8({object_size}),{requests} }};
static void check_case(int fragmented,int stress){{
 const size_t capacity=6u*1024u*1024u,H=A8(sizeof(DndHeapBlock));
 uint8_t *memory=calloc(1,capacity);assert(memory);DndManagedHeap heap;
 DndObject *kept[11]={{0}};DndObject **slots[11];
 for(int i=0;i<11;i++){{slots[i]=&kept[i];}}
 DndRootSet roots;
 dnd_roots_init(&roots,slots,11);for(int i=0;i<11;i++)assert(dnd_root_add(&roots,&kept[i]));
 DndGcRootRegistration registration={{0}};assert(dnd_gc_register_roots(&registration,&roots));
 dnd_managed_heap_init(&heap,memory,capacity);dnd_value_heap=&heap;
 if(fragmented){{
  size_t slack=H+A8(sizeof(DndObject)+8)-8;
  for(int i=0;i<9;i++){{
   size_t payload=i==8?65536:requests[i]+slack;
   assert(payload>=sizeof(DndArray));assert(dnd_managed_array_new(&heap,(uint32_t)(payload-sizeof(DndArray)),1));
   kept[i]=dnd_object_new(&heap,&DND_TYPE_OBJECT);assert(kept[i]);
  }}
  size_t boundary=capacity-H-26u*65536u;
  kept[9]=(DndObject*)dnd_managed_array_new(&heap,(uint32_t)(boundary-heap.used-H-sizeof(DndArray)),1);assert(kept[9]);
  dnd_gc_collect(&heap,&roots);uint32_t q[16];assert(animaltown_managed_qualification(&heap,q)&TOWN_QUAL_MANAGED_VALID);
  assert(q[6]>=20480+32768); /* Actual ordinary admission margin, not virtual coalescing. */
 }}
 size_t before=heap.qualification_occupied;uint64_t total_before=town_frame_counters.managed_allocations;
 town_frame_counters.enabled=1;town_frame_counters.count[TOWN_ALLOCATIONS]=0;dnd_gc_set_stress(stress!=0);
 kept[10]=dnd_object_new(&heap,&dnd_type_AnimalTown_ProfileCapture);assert(kept[10]);
 (void){ctor_name}((intptr_t)kept[10],42,1);dnd_gc_set_stress(false);
 assert(!dnd_exception_pending());assert(town_frame_counters.count[TOWN_ALLOCATIONS]==8);
 assert(town_frame_counters.managed_allocations-total_before==8);
 size_t consumed=heap.qualification_occupied-before,expected=H+A8({object_size});
 for(int i=0;i<7;i++){{
  DndArray *array=NULL;memcpy(&array,(uint8_t*)kept[10]+dnd_refs_AnimalTown_ProfileCapture[i],sizeof(array));
  assert(array&&array->length==((uint32_t[]){{3840,32,16,32,256,512,32}})[i]&&array->element_size==4&&!array->elements_are_references);
  expected+=H+A8(sizeof(DndArray)+(size_t)array->length*array->element_size);
 }}
 size_t bound=expected+8*(H+A8(sizeof(DndObject)+8)-8);
 assert(consumed>=expected&&consumed<=bound&&bound<=20480);
 if(!fragmented)assert(consumed==expected);
 dnd_gc_collect(&heap,&roots);assert(heap.qualification_occupied-before==consumed);
 printf("{{\\"fragmented\\":%d,\\"gc_stress\\":%d,\\"pointer_bytes\\":%zu,\\"fresh_bytes\\":%zu,\\"consumed_bytes\\":%zu,\\"bound_bytes\\":%zu,\\"allocations\\":8}}\\n",fragmented,stress,sizeof(void*),expected,consumed,bound);
 dnd_gc_unregister_roots(&registration);dnd_value_heap=NULL;free(memory);
}}
int main(void){{for(int fragmented=0;fragmented<2;fragmented++)for(int stress=0;stress<2;stress++)check_case(fragmented,stress);return 0;}}
'''
    host_source, host_binary = output / 'capture-constructor-host.c', output / 'capture-constructor-host'
    host_source.write_text(host)
    run(['cc', '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror', '-I' + str(includes), host_source, runtime_file, '-o', host_binary])
    results = [json.loads(line) for line in run([host_binary]).splitlines()]
    identity_files = (generated, root/'shared/AnimalTown.Domain/ProfileCapture.cs', root/'shared/AnimalTown.Domain/ProfileCapture.Observations.cs', root/'shared/AnimalTown.Domain/ProfileQualificationExport.cs',
                      root/'tools/native-managed-allocator.inc', root/'global.json', root/'game/AnimalTown.GameCube/bin/Release/net8.0/AnimalTown.Domain.dll', ppc_object)
    report = {'schema': 1, 'passed': True, 'powerpc_execution': False, 'sdk_version': sdk_version,
              'ppc_compilation': {'pointer_bytes': values[1], 'object_bytes': values[2], 'array_header_bytes': values[3],
                                  'block_header_bytes': values[4], 'capture_object_bytes': values[5], 'fresh_bytes': values[6],
                                  'allocation_count': values[7], 'max_unsplit_slack_each': values[8], 'bound_bytes': values[9],
                                  'reserve_bytes': values[10], 'margin_bytes': values[11]},
              'host_constructor_execution': results, 'constructor_symbol': ctor_name, 'array_lengths': lengths,
              'hashes': {str(p.relative_to(root)) if p.is_relative_to(root) else p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                         for p in identity_files},
              'freshness_contract': 'Caller runs immediately after the normal clean source build and SDK --bundle generation, before patch-managed-allocator.py; native bundle and actual input assembly hashes are retained.',
              'scope': 'Actual emitted constructor executed only on the host ABI; PPC footprint proven by cross-compiled static assertions and worst-block-slack bound.'}
    (output / 'capture-size-proof.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
