#include <assert.h>
#include <stdatomic.h>
#include <stdlib.h>
#include <string.h>
#include "dnd_managed.h"
#include "native-frame-counters.h"
#include "native-model-memory.inc"
extern void animaltown_frame_memory(DndArray*,DndManagedHeap*);
extern void animaltown_frame_dump(DndArray*,int,int,DndArray*,uint32_t,uint32_t);
extern void animaltown_frame_dump_metrics(DndArray*,DndArray*,DndArray*,int,int,uint32_t);
extern void animaltown_frame_reset(int,DndManagedHeap*);
extern void animaltown_frame_allocation_window(int);
extern uint32_t animaltown_frame_allocation_count(void);
extern int animaltown_frame_allocation_valid(void);
static void continuous_allocation_checks(DndManagedHeap *heap){
    assert(!animaltown_frame_allocation_valid());
    animaltown_frame_allocation_window(1);
    town_count_managed_allocation();animaltown_frame_reset(0,heap);
    town_count_managed_allocation();animaltown_frame_reset(1,heap);
    town_count_managed_allocation();animaltown_frame_allocation_window(0);
    assert(animaltown_frame_allocation_valid()&&animaltown_frame_allocation_count()==3);
    town_count_managed_allocation();animaltown_frame_reset(0,heap);animaltown_frame_allocation_window(0);
    assert(animaltown_frame_allocation_valid()&&animaltown_frame_allocation_count()==3);
    animaltown_frame_allocation_window(1);animaltown_frame_allocation_window(0);
    assert(animaltown_frame_allocation_valid()&&animaltown_frame_allocation_count()==0);
    animaltown_frame_allocation_window(1);town_frame_counters.managed_allocations+=(uint64_t)UINT32_MAX+1u;animaltown_frame_allocation_window(0);
    assert(!animaltown_frame_allocation_valid()&&animaltown_frame_allocation_count()==UINT32_MAX);
    town_frame_counters.managed_allocations=UINT64_MAX;animaltown_frame_allocation_window(1);town_count_managed_allocation();animaltown_frame_allocation_window(0);
    assert(town_frame_counters.managed_allocation_overflow&&!animaltown_frame_allocation_valid());
    town_frame_counters.managed_allocations=0;town_frame_counters.managed_allocation_overflow=0;
}
int dnd_draw_total_bytes(void){return 123456;}
int animaltown_terrain_stat(int kind){return kind==0?32768:kind==6?14:kind==12?2:0;}
static DndArray *array(unsigned count){DndArray *a=calloc(1,sizeof(*a)+count*4);assert(a);a->length=count;a->element_size=4;return a;}
static unsigned qualification_calls;
static DndManagedHeap *qualification_heap;
static int device_active;
static const uint32_t qualification_values[16]={
    2,TOWN_QUAL_MANAGED_VALID,4096,8192,65536,61408,57328,0,0,0,0,0,0,0,91,6000
};
int dnd_device_active(void){return device_active;}
/* Allocator correctness is covered by native-managed-allocator.c. This stub
 * isolates wrapper admission/array bounds from that independently tested walk. */
uint32_t animaltown_managed_qualification(DndManagedHeap *heap,uint32_t out[16]){
    qualification_calls++;qualification_heap=heap;memcpy(out,qualification_values,sizeof(qualification_values));return out[1];
}
static void invalid_qualification(DndArray *data,DndManagedHeap *heap){
    uint8_t before[sizeof(DndArray)+20*4];unsigned calls=qualification_calls;
    if(data)memcpy(before,data,sizeof(before));
    assert(animaltown_frame_qualification_memory(data,heap)==0&&qualification_calls==calls);
    if(data)assert(!memcmp(before,data,sizeof(before)));
}
static void qualification_wrapper_checks(DndManagedHeap *heap){
    DndArray *data=array(20);uint32_t *out=(uint32_t*)data->data;
    DndManagedHeap before;memcpy(&before,heap,sizeof(before));
    memset(out,0x5a,20*4);device_active=0;
    assert(animaltown_frame_qualification_memory(data,heap)==TOWN_QUAL_MANAGED_VALID);
    assert(qualification_calls==1&&qualification_heap==heap&&!memcmp(out,qualification_values,sizeof(qualification_values)));
    assert(!(out[1]&(TOWN_QUAL_MEM1_VALID|TOWN_QUAL_MEM1_LARGEST_VALID))&&out[9]==0&&out[10]==0&&out[11]==0);
    for(int i=16;i<20;i++)assert(out[i]==0x5a5a5a5au);
    assert(!memcmp(&before,heap,sizeof(before)));
    device_active=1;memset(out,0xa5,20*4);
    assert(animaltown_frame_qualification_memory(data,heap)==TOWN_QUAL_UNSAFE_CONTEXT&&qualification_calls==1);
    assert(out[0]==2&&out[1]==TOWN_QUAL_UNSAFE_CONTEXT);
    for(int i=2;i<16;i++)assert(out[i]==0);
    for(int i=16;i<20;i++)assert(out[i]==0xa5a5a5a5u);
    assert(!memcmp(&before,heap,sizeof(before)));device_active=0;
    data->elements_are_references=1;invalid_qualification(data,heap);data->elements_are_references=0;
    data->element_size=8;invalid_qualification(data,heap);data->element_size=4;
    data->length=15;invalid_qualification(data,heap);data->length=20;
    invalid_qualification(NULL,heap);assert(!memcmp(&before,heap,sizeof(before)));free(data);
}
int main(void){
    // Allocate before sampling and free while the profiler is off: ownership
    // remains correct without a session-dependent pointer map or double count.
    town_model_allocated(1024);town_model_allocated(2048);
    atomic_fetch_sub(&town_model_live,1024);
    assert(animaltown_model_memory(0)==2048&&animaltown_model_memory(1)==3072);
    DndManagedHeap heap={0};heap.used=100;heap.capacity=1048576;town_frame_counters.heap_peak=200;
    continuous_allocation_checks(&heap);
    DndArray *memory=array(32);animaltown_frame_memory(memory,&heap);uint32_t *m=(uint32_t*)memory->data;
    assert(m[0]==1&&m[1]==0&&m[7]==100&&m[8]==200&&m[9]==1048576&&m[11]==123456&&m[13]==2048&&m[14]==3072&&m[26]==12);
    qualification_wrapper_checks(&heap);
    DndArray *words=array(4096),*hist=array(32),*peaks=array(16),*events=array(256);
    uint32_t *w=(uint32_t*)words->data;
    for(unsigned i=0;i<256;i++){w[i*16]=65535+i;w[i*16+1]=33333;}
    ((uint32_t*)hist->data)[15]=300;
    animaltown_frame_dump(words,256,256,memory,42,300);
    animaltown_frame_dump_metrics(hist,peaks,events,0,0,42);
    animaltown_frame_dump(words,240,240,memory,43,300);
    animaltown_frame_dump(words,240,0,memory,44,300);
    animaltown_frame_dump(words,256,257,memory,44,300);
    free(memory);free(words);free(hist);free(peaks);free(events);
    return 0;
}
