#include "dnd_managed.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef struct {DndObject base;DndObject *next;int value;} Node;
static const uint32_t refs[]={(uint32_t)offsetof(Node,next)};
static const DndType type={"Node",&DND_TYPE_OBJECT,sizeof(Node),0,NULL,1,refs,0,0,NULL,0,NULL};

extern int animaltown_managed_largest_ordinary(DndManagedHeap *heap);
extern DndArray *animaltown_save_array(DndManagedHeap *heap,uint32_t length);

static void staged_records(bool stress){
    const size_t capacity=5248*1024,ordinary=4736*1024;
    unsigned char *memory=calloc(1,capacity);assert(memory);DndManagedHeap heap;
    dnd_managed_heap_init(&heap,memory,capacity);dnd_gc_set_stress(stress);
    assert(animaltown_managed_largest_ordinary(NULL)==-1);
    int largest=animaltown_managed_largest_ordinary(&heap);
    assert(largest>(int)ordinary-64&&largest<(int)ordinary);
    DndObject *held[6]={0};DndObject **slots[6];DndRootSet roots;
    dnd_roots_init(&roots,slots,6);for(int i=0;i<6;i++)assert(dnd_root_add(&roots,&held[i]));
    DndGcRootRegistration registration={0};assert(dnd_gc_register_roots(&registration,&roots));
    DndArray *world=dnd_managed_array_new(&heap,2*1024*1024,1);held[0]=(DndObject*)world;
    assert(world);world->data[world->length-1]=91;
    DndArray *plain=dnd_managed_array_new(&heap,435040,1);held[1]=(DndObject*)plain;
    assert(plain&&plain->data+plain->length<=memory+ordinary);
    DndArray *pending=animaltown_save_array(&heap,435040);held[2]=(DndObject*)pending;
    assert(pending&&(unsigned char*)pending>=memory+ordinary&&pending->element_type==&DND_TYPE_BYTE);
    pending->data[0]=71;pending->data[435039]=79;
    DndArray *other=animaltown_save_array(&heap,338016);held[3]=(DndObject*)other;
    assert(other&&other->data+other->length<=memory+ordinary&&other->data[0]==0);
    for(int pass=0;pass<30;pass++){
        DndArray *legacy=animaltown_save_array(&heap,1669744+pass*8);held[4]=(DndObject*)legacy;
        assert(legacy&&legacy->length==1669744u+(unsigned)pass*8&&legacy->data+legacy->length<=memory+ordinary);
        legacy->data[0]=73;legacy->data[legacy->length-1]=91;
        dnd_gc_collect(&heap,NULL);
        assert(legacy->data[0]==73&&legacy->data[legacy->length-1]==91&&world->data[world->length-1]==91);
        assert(pending->data[0]==71&&pending->data[435039]==79);
        held[4]=NULL;dnd_gc_collect(&heap,NULL);
    }
    held[2]=NULL; /* Completion, cancellation and exception unwind drop the last owner. */
    DndArray *replacement=animaltown_save_array(&heap,435040);held[2]=(DndObject*)replacement;
    assert(replacement==pending&&replacement->data[0]==0&&replacement->data[435039]==0);
    for(int i=1;i<6;i++)held[i]=NULL;
    dnd_gc_collect(&heap,NULL);
    int before=animaltown_managed_largest_ordinary(&heap);
    assert(before>(int)(ordinary-world->length)-256);
    /* A live sentinel splits the free list. A corrupted cycle must not hang. */
    held[1]=(DndObject*)dnd_managed_array_new(&heap,800000,1);
    held[2]=dnd_object_new(&heap,&type);held[1]=NULL;dnd_gc_collect(&heap,NULL);
    assert(heap.free_list&&animaltown_managed_largest_ordinary(&heap)<before);
    void *hole=heap.free_list;memcpy((unsigned char*)hole+16,&hole,sizeof(hole));
    assert(animaltown_managed_largest_ordinary(&heap)==-1);
    dnd_gc_unregister_roots(&registration);dnd_gc_collect(&heap,NULL);assert(!heap.used);
    free(memory);dnd_gc_set_stress(false);
}
int main(void){
    staged_records(false);staged_records(true);
    const int size=4*1024*1024;void *memory=malloc(size);DndManagedHeap heap;dnd_managed_heap_init(&heap,memory,size);
    DndObject *root=NULL;DndObject **slots[]={&root};DndRootSet roots;dnd_roots_init(&roots,slots,1);assert(dnd_root_add(&roots,&root));
    for(int i=0;i<16000;i++){Node *n=(Node*)dnd_object_new(&heap,&type);assert(n);n->value=i;n->next=root;root=(DndObject*)n;}
    for(int i=0;i<100;i++)assert(dnd_object_new(&heap,&DND_TYPE_OBJECT));
    dnd_gc_collect(&heap,&roots);Node *n=(Node*)root;for(int i=15999;i>=0;i--){assert(n&&n->value==i);n=(Node*)n->next;}assert(!n);
    root=NULL;dnd_gc_collect(&heap,&roots);assert(heap.used==0&&!heap.blocks&&!heap.free_list&&!heap.allocation_tail);
    // Keep isolated live sentinels around holes, exercising split/free-chain
    // removal, coalescing and append after reclaiming the physical tail.
    DndObject *live[8]={0};DndObject **liveSlots[8];for(int i=0;i<8;i++)liveSlots[i]=&live[i];DndRootSet liveRoots;dnd_roots_init(&liveRoots,liveSlots,8);for(int i=0;i<8;i++)assert(dnd_root_add(&liveRoots,&live[i]));
    for(int pass=0;pass<200;pass++){
        for(int i=0;i<8;i++){live[i]=dnd_object_new(&heap,&type);assert(live[i]);((Node*)live[i])->value=i;assert(dnd_managed_array_new(&heap,64+i*7,1));}
        dnd_gc_collect(&heap,&liveRoots);
        for(int i=0;i<8;i++){assert(((Node*)live[i])->value==i);for(int j=0;j<i;j++)assert(live[i]!=live[j]);}
        for(int i=0;i<30;i++)assert(dnd_object_new(&heap,&DND_TYPE_OBJECT));
        for(int i=0;i<8;i++)live[i]=NULL;
        dnd_gc_collect(&heap,&liveRoots);assert(heap.used==0);
    }
    // Automatic collections retain registered roots and exception machinery.
    DndGcRootRegistration registration={0};assert(dnd_gc_register_roots(&registration,&roots));
    root=dnd_object_new(&heap,&type);((Node*)root)->value=73;dnd_gc_set_stress(true);
    for(int i=0;i<100;i++){assert(dnd_object_new(&heap,&DND_TYPE_OBJECT));assert(((Node*)root)->value==73);}
    dnd_gc_set_stress(false);dnd_gc_unregister_roots(&registration);root=NULL;dnd_gc_collect(&heap,NULL);assert(!heap.used);
    // A small retained allocation must use the smaller hole. Consuming the
    // large hole first strands enough total free memory for the next save-sized
    // array, but leaves no contiguous block that can hold it.
    DndGcRootRegistration fragments={0};assert(dnd_gc_register_roots(&fragments,&liveRoots));
    assert(dnd_managed_array_new(&heap,32000,1));live[0]=dnd_object_new(&heap,&type);
    assert(dnd_managed_array_new(&heap,4000,1));live[1]=dnd_object_new(&heap,&type);
    live[2]=(DndObject*)dnd_managed_array_new(&heap,(int)(heap.capacity-heap.used-256),1);assert(live[2]);
    dnd_gc_collect(&heap,&liveRoots);
    live[3]=(DndObject*)dnd_managed_array_new(&heap,3000,1);assert(live[3]);
    live[4]=(DndObject*)dnd_managed_array_new(&heap,32000,1);assert(live[4]);
    for(int i=0;i<8;i++)live[i]=NULL;
    dnd_gc_unregister_roots(&fragments);dnd_gc_collect(&heap,NULL);assert(!heap.used);
    // Preserve an existing large size class while smaller retained objects can
    // still append into unused tail space.
    assert(dnd_gc_register_roots(&fragments,&liveRoots));
    DndArray *preserved=dnd_managed_array_new(&heap,1600000,1);assert(preserved);
    live[0]=dnd_object_new(&heap,&type);assert(live[0]);
    live[1]=(DndObject*)dnd_managed_array_new(&heap,2100000,1);assert(live[1]);
    dnd_gc_collect(&heap,&liveRoots);size_t used_before_small=heap.used;
    live[2]=(DndObject*)dnd_managed_array_new(&heap,4096,1);assert(live[2]&&(uint8_t*)live[2]>=heap.start+used_before_small);
    live[3]=(DndObject*)dnd_managed_array_new(&heap,1600300,1);assert(live[3]==(DndObject*)preserved);
    for(int i=0;i<8;i++)live[i]=NULL;
    dnd_gc_unregister_roots(&fragments);dnd_gc_collect(&heap,NULL);assert(!heap.used);
    // A transient array followed by a small retained allocation must leave a
    // reusable large region when collected. Carving the array from the front
    // strands two individually insufficient holes on either side of the node.
    assert(dnd_gc_register_roots(&fragments,&liveRoots));
    DndArray *region=dnd_managed_array_new(&heap,700000,1);assert(region);
    live[0]=dnd_object_new(&heap,&type);assert(live[0]);
    live[1]=(DndObject*)dnd_managed_array_new(&heap,(int)(heap.capacity-heap.used-256),1);assert(live[1]);
    dnd_gc_collect(&heap,&liveRoots);
    live[2]=(DndObject*)dnd_managed_array_new(&heap,300000,1);assert(live[2]&&(uintptr_t)live[2]>(uintptr_t)region);
    live[3]=dnd_object_new(&heap,&type);assert(live[3]);((Node*)live[3])->value=91;
    live[2]=NULL;dnd_gc_collect(&heap,&liveRoots);
    live[4]=(DndObject*)dnd_managed_array_new(&heap,500000,1);assert(live[4]&&((Node*)live[3])->value==91);
    for(int i=0;i<8;i++)live[i]=NULL;
    dnd_gc_unregister_roots(&fragments);dnd_gc_collect(&heap,NULL);assert(!heap.used);
    // A growing save can reuse the previous buffer with live data on both
    // sides, rather than needing another megabyte-sized hole for a few bytes.
    assert(dnd_gc_register_roots(&fragments,&liveRoots));
    DndArray *old_save=dnd_managed_array_new(&heap,1600000,1);assert(old_save&&old_save->length==1600000);
    live[0]=dnd_object_new(&heap,&type);assert(live[0]);
    live[1]=(DndObject*)dnd_managed_array_new(&heap,(int)(heap.capacity-heap.used-256),1);assert(live[1]);
    dnd_gc_collect(&heap,&liveRoots);
    DndArray *grown=dnd_managed_array_new(&heap,1600300,1);assert(grown&&grown==old_save&&grown->length==1600300);
    for(int i=0;i<8;i++)live[i]=NULL;
    dnd_gc_unregister_roots(&fragments);dnd_gc_collect(&heap,NULL);assert(!heap.used);
    free(memory);
    // Recreate the post-travel failure: two model-load buffers consume part
    // of a former save hole, then a small retained world object strands it.
    // More than three MB becomes free, but first-fit/best-fit alone cannot
    // reconstruct the 1.67-MB record region. Keep the real mailbox/world data.
    memory=malloc(6*1024*1024);assert(memory);dnd_managed_heap_init(&heap,memory,6*1024*1024);
    DndObject *retained[680]={0};DndObject **retained_slots[680];for(int i=0;i<680;i++)retained_slots[i]=&retained[i];
    DndRootSet retained_roots;dnd_roots_init(&retained_roots,retained_slots,680);
    for(int i=0;i<680;i++)assert(dnd_root_add(&retained_roots,&retained[i]));
    DndGcRootRegistration retained_registration={0};assert(dnd_gc_register_roots(&retained_registration,&retained_roots));
    for(int i=0;i<576;i++){retained[i]=(DndObject*)dnd_managed_array_new(&heap,2632,1);assert(retained[i]);((DndArray*)retained[i])->data[0]=(unsigned char)(i%251);}
    assert(dnd_managed_array_new(&heap,1669744,1));
    for(int i=576;i<672;i++){retained[i]=(DndObject*)dnd_managed_array_new(&heap,16384,1);assert(retained[i]);((DndArray*)retained[i])->data[0]=(unsigned char)(i%251);}
    dnd_gc_collect(&heap,NULL);
    retained[672]=(DndObject*)dnd_managed_array_new(&heap,600000,1);assert(retained[672]);
    retained[673]=(DndObject*)dnd_managed_array_new(&heap,500000,1);assert(retained[673]);
    retained[674]=(DndObject*)dnd_managed_array_new(&heap,1400000,1);assert(retained[674]);
    retained[675]=(DndObject*)dnd_managed_array_new(&heap,100000,1);assert(retained[675]);
    retained[672]=retained[673]=retained[674]=NULL;dnd_gc_collect(&heap,NULL);
    for(int pass=0;pass<30;pass++){
        DndArray *checkpoint=dnd_managed_array_new(&heap,1669744+pass*8,1);assert(checkpoint&&checkpoint->length==1669744u+(unsigned)pass*8);
        checkpoint->data[0]=73;checkpoint->data[checkpoint->length-1]=91;
        for(int i=0;i<672;i++)assert(((DndArray*)retained[i])->data[0]==(unsigned char)(i%251));
        dnd_gc_collect(&heap,NULL);
    }
    for(int i=0;i<680;i++)retained[i]=NULL;
    dnd_gc_unregister_roots(&retained_registration);dnd_gc_collect(&heap,NULL);assert(heap.used==0&&!heap.blocks&&!heap.free_list&&!heap.allocation_tail);
    free(memory);
    puts("Managed allocator passed protected save ownership, retained world, legacy records, rooted reuse, fragmentation and forced GC.");
}
