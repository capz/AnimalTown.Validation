#include <assert.h>
#include <limits.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "dnd_managed.h"
#include "dnd_draw.h"
#include <malloc.h>

static int active,fail,libc_free,fragmented,releases,spare_held,spare_releases;
static size_t arena_free,observed_count,observed_bytes,observed_alignment;
static unsigned calls,probes,reads;
static unsigned char allocation[64],spare[32];
static void *observed_previous;

bool dnd_device_active(void){return active!=0;}
size_t SYS_GetArena1Size(void){return arena_free;}
struct mallinfo town_test_mallinfo(void){reads++;return (struct mallinfo){libc_free};}
static void *town_test_malloc(size_t bytes){calls++;observed_bytes=bytes;return fail?NULL:allocation;}
static void *town_test_calloc(size_t count,size_t bytes){calls++;observed_count=count;observed_bytes=bytes;return fail?NULL:allocation;}
static void *town_test_realloc(void *previous,size_t bytes){
    assert(spare_held);
    calls++;observed_previous=previous;observed_bytes=bytes;
    return fail?NULL:allocation;
}
void *town_test_memalign(size_t alignment,size_t bytes){
    if(bytes==819200){
        assert(alignment==32&&!spare_held);
        probes++;
        if(fragmented)return NULL;
        spare_held=1;
        return spare;
    }
    calls++;observed_alignment=alignment;observed_bytes=bytes;
    return fail?NULL:allocation;
}

static void town_test_free(void *ptr){
    if(ptr==spare){
        assert(spare_held);
        spare_held=0;
        spare_releases++;
    }else{
        assert(ptr==allocation);
        releases++;
    }
}
#define free town_test_free
#define ANIMALTOWN_MEMORY_TEST
#define malloc town_test_malloc
#define calloc town_test_calloc
#define realloc town_test_realloc
#include "../tools/native-memory-pressure.c"
#undef malloc
#undef calloc
#undef realloc

int main(void){
    libc_free=128*1024;arena_free=384*1024;
    assert(animaltown_memory_free_bytes()==512*1024&&calls==0);
    assert(!animaltown_memory_malloc(32)&&calls==0);
    assert(animaltown_memory_take_failure()==32&&animaltown_memory_take_failure()==0);
    active=1;assert(animaltown_memory_free_bytes()==-1);active=0;
    libc_free=-1;assert(animaltown_memory_free_bytes()==-1);
    libc_free=INT_MAX;arena_free=SIZE_MAX;assert(animaltown_memory_free_bytes()==INT_MAX);
    libc_free=128*1024;arena_free=10*1024*1024;
    unsigned walks=reads;
    assert(animaltown_memory_malloc(32)==allocation&&observed_bytes==32);
    assert(animaltown_memory_calloc(4,8)==allocation&&observed_count==4&&observed_bytes==8);
    assert(animaltown_memory_realloc(allocation,48)==allocation&&observed_previous==allocation&&observed_bytes==48);
    assert(animaltown_memory_memalign(32,64)==allocation&&observed_alignment==32&&observed_bytes==64);
    assert(reads==walks&&probes==4&&spare_releases==4&&!spare_held&&!releases);
    assert(animaltown_memory_take_failure()==0);
    fail=1;
    assert(!animaltown_memory_malloc(65536));
    assert(!animaltown_memory_calloc(SIZE_MAX,2));
    assert(animaltown_memory_take_failure()==INT_MAX);
    assert(!animaltown_memory_realloc(allocation,131072)&&observed_previous==allocation);
    assert(!spare_held&&!releases);
    assert(!animaltown_memory_memalign(32,262144));
    assert(animaltown_memory_free_bytes()>0&&animaltown_memory_take_failure()==262144);
    assert(!animaltown_memory_malloc(0)&&!animaltown_memory_realloc(allocation,0)&&!animaltown_memory_calloc(0,32));
    assert(animaltown_memory_take_failure()==0);
    /* A large aggregate made of holes cannot satisfy the aligned reserve.
     * Roll back each new allocation. A refused realloc cannot take ownership. */
    fail=0;fragmented=1;arena_free=4096;libc_free=2625320;
    assert(!animaltown_memory_malloc(32)&&releases==1);
    assert(!animaltown_memory_calloc(2,32)&&releases==2);
    assert(!animaltown_memory_memalign(64,128)&&releases==3);
    unsigned before=calls;
    assert(!animaltown_memory_realloc(allocation,256)&&calls==before&&releases==3);
    assert(animaltown_memory_take_failure()==256&&!spare_held);
    fragmented=0;
    assert(animaltown_memory_realloc(allocation,256)==allocation&&!spare_held);
    /* The loader has already computed the real DOL image plus plan, stub,
     * arguments, overlap and alignment padding by the time it reaches us. */
    libc_free=0;arena_free=3466655;
    before=calls;
    assert(!animaltown_memory_stage(2647423)&&calls==before);
    arena_free++;
    unsigned previous_probes=probes;
    assert(animaltown_memory_stage(2647423)==allocation&&releases==3);
    assert(probes==previous_probes+1&&!spare_held);
    fragmented=1;
    assert(!animaltown_memory_stage(2647423)&&releases==4);
    assert(animaltown_memory_take_failure()==2647423);
    fragmented=0;
    assert(animaltown_memory_stage(2647423)==allocation&&releases==4&&!spare_held);
    puts("MEM1 floor, fragmented rollback, realloc ownership and contiguous updater admission passed.");
    return 0;
}
