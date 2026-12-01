#include "dnd_managed.h"
#include "native-frame-counters.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
TownFrameCounters town_frame_counters;
typedef struct {DndObject base;DndObject *next;int value;} Node;
static const uint32_t refs[]={(uint32_t)offsetof(Node,next)};
static const DndType type={"Node",&DND_TYPE_OBJECT,sizeof(Node),0,NULL,1,refs,0,0,NULL,0,NULL};

/* Pinned SDK392 physical header; this fixture needs its address/size layout to
 * exercise bounded structural failures and allocator reserve-boundary states.
 * It never changes production allocation policy or uses a private libc heap. */
typedef struct QualificationBlock {
    uint32_t size;uint8_t marked,free;uint16_t reserved;
    struct QualificationBlock *next;
} QualificationBlock;
static size_t qa8(size_t bytes){return(bytes+7u)&~(size_t)7u;}
static size_t qheader(void){return qa8(sizeof(QualificationBlock));}
static QualificationBlock *qblock(DndObject *object){return(QualificationBlock*)((uint8_t*)object-qheader());}
static void qlink(QualificationBlock *block,QualificationBlock *next){memcpy((uint8_t*)block+qheader(),&next,sizeof(next));}
static void qread(DndManagedHeap *heap,uint32_t out[16]){
    DndManagedHeap before;TownFrameCounters counters;
    memcpy(&before,heap,sizeof(before));memcpy(&counters,&town_frame_counters,sizeof(counters));
    uint8_t *bytes=malloc(heap->capacity);assert(bytes);memcpy(bytes,heap->start,heap->capacity);
    memset(out,0xa5,16*sizeof(*out));(void)animaltown_managed_qualification(heap,out);
    assert(!memcmp(&before,heap,sizeof(before))&&!memcmp(&counters,&town_frame_counters,sizeof(counters)));
    assert(!memcmp(bytes,heap->start,heap->capacity));free(bytes);
    assert(out[0]==2&&!(out[1]&TOWN_QUAL_MEM1_LARGEST_VALID));
    /* The raw allocator query cannot manufacture wrapper-only physical/time
     * values, including an unsupported native-largest measurement. */
    for(int i=9;i<=13;i++)assert(out[i]==0);
}
static void qvalid(DndManagedHeap *heap,uint32_t out[16]){
    qread(heap,out);assert(out[1]&TOWN_QUAL_MANAGED_VALID);
    assert(!(out[1]&(TOWN_QUAL_HEAP_INVALID|TOWN_QUAL_COUNTER_MISMATCH|TOWN_QUAL_UNSAFE_CONTEXT)));
    assert(out[2]==heap->qualification_occupied&&out[3]==heap->used&&out[4]==heap->capacity);
    assert(out[14]==heap->qualification_epoch&&out[14]!=0&&out[15]==heap->qualification_peak&&out[15]>=out[2]);
}
static void qinvalid(DndManagedHeap *heap,uint32_t reason){
    uint32_t out[16];qread(heap,out);assert(!(out[1]&TOWN_QUAL_MANAGED_VALID)&&(out[1]&reason));
}
static DndObject *qfill(DndManagedHeap *heap){
    size_t remaining=heap->capacity-heap->used;assert(remaining>=qheader()+sizeof(DndArray));
    DndArray *array=dnd_managed_array_new(heap,(uint32_t)(remaining-qheader()-sizeof(DndArray)),1);
    assert(array&&heap->used==heap->capacity);return(DndObject*)array;
}
static void qualification_holes(void){
    const size_t capacity=65536,H=qheader(),object=qa8(sizeof(DndObject));
    uint8_t *memory=calloc(1,capacity);assert(memory);DndManagedHeap heap;uint32_t q[16];
    DndObject *kept[2]={NULL,NULL};DndObject **slots[]={&kept[0],&kept[1]};DndRootSet roots;
    dnd_roots_init(&roots,slots,2);assert(dnd_root_add(&roots,&kept[0])&&dnd_root_add(&roots,&kept[1]));
    town_frame_counters.enabled=0;dnd_managed_heap_init(&heap,memory,capacity);qvalid(&heap,q);
    assert(q[2]==0&&q[3]==0&&q[5]==capacity-H&&q[6]==capacity-H&&q[7]==0&&q[8]==0&&q[15]==0);
    DndObject *first=dnd_object_new(&heap,&DND_TYPE_OBJECT);assert(first);qvalid(&heap,q);
    assert(q[2]==H+object&&q[15]==H+object&&town_frame_counters.count[TOWN_ALLOCATIONS]==0);
    dnd_gc_collect(&heap,NULL);qvalid(&heap,q);assert(q[2]==0&&q[3]==0&&q[15]==H+object);

    /* The free hole is bounded by live objects and a completely occupied tail;
     * measured largest payload must therefore come from that real hole. */
    for(int unsplit=0;unsplit<2;unsplit++){
        dnd_managed_heap_init(&heap,memory,capacity);
        DndArray *hole=dnd_managed_array_new(&heap,unsplit?128:512,1);assert(hole);
        size_t original=qblock((DndObject*)hole)->size;
        kept[0]=dnd_object_new(&heap,&DND_TYPE_OBJECT);assert(kept[0]);kept[1]=qfill(&heap);
        dnd_gc_collect(&heap,&roots);qvalid(&heap,q);
        assert(q[5]==original&&q[6]==original&&q[2]==capacity-H-original&&q[15]==capacity);
        size_t before=q[2],minimum_tail=H+qa8(sizeof(DndObject)+8);
        size_t requested=unsplit?original-(minimum_tail-8):qa8(sizeof(DndArray)+64);
        DndArray *reused=dnd_managed_array_new(&heap,(uint32_t)(requested-sizeof(DndArray)),1);assert(reused==hole);
        qvalid(&heap,q);assert(q[15]==capacity);
        if(unsplit){assert(q[2]==before+H+original&&q[5]==0&&q[6]==0);assert(qblock((DndObject*)reused)->size==original);}
        else assert(q[2]==before+H+requested&&q[5]==original-requested-H&&q[6]==original-requested-H);
        kept[0]=kept[1]=NULL;
    }
    /* Adjacent dead blocks coalesce, while a trailing dead block is removed.
     * Current occupancy falls; the allocation lifetime peak does not. */
    dnd_managed_heap_init(&heap,memory,capacity);
    assert(dnd_object_new(&heap,&DND_TYPE_OBJECT)&&dnd_object_new(&heap,&DND_TYPE_OBJECT));
    kept[0]=dnd_object_new(&heap,&DND_TYPE_OBJECT);assert(kept[0]);assert(dnd_object_new(&heap,&DND_TYPE_OBJECT));
    dnd_gc_collect(&heap,&roots);qvalid(&heap,q);
    assert(q[2]==H+object&&q[3]==3*(H+object)&&q[15]==4*(H+object));
    QualificationBlock *merged=(QualificationBlock*)heap.blocks;
    assert(merged->free&&merged->size==H+2*object);
    DndArray *joined=dnd_managed_array_new(&heap,(uint32_t)(merged->size-sizeof(DndArray)),1);assert(joined);
    qvalid(&heap,q);assert(q[2]==3*(H+object)&&q[15]==4*(H+object));
    kept[0]=NULL;dnd_gc_collect(&heap,NULL);qvalid(&heap,q);assert(!q[2]&&!q[3]&&q[15]==4*(H+object));
    free(memory);
}
static void qualification_size_classes(void){
    const size_t capacity=1024u*1024u,H=qheader();uint8_t *memory=calloc(1,capacity);assert(memory);
    DndManagedHeap heap;uint32_t q[16];dnd_managed_heap_init(&heap,memory,capacity);qvalid(&heap,q);
    size_t largest=(capacity-H)&~(size_t)65535u;
    assert(q[6]==largest&&q[7]==0&&q[8]==0);
    DndArray *array=dnd_managed_array_new(&heap,(uint32_t)(largest-sizeof(DndArray)),1);assert(array);
    qvalid(&heap,q);assert(q[2]==H+largest&&q[6]==capacity-heap.used-H);
    free(memory);
}
static void qualification_reserve(void){
    const size_t capacity=6u*1024u*1024u,reserve=26u*65536u,H=qheader(),object=qa8(sizeof(DndObject));
    uint8_t *memory=calloc(1,capacity);assert(memory);DndManagedHeap heap;uint32_t q[16];
    DndObject *root=NULL;DndObject **slots[]={&root};DndRootSet roots;
    dnd_roots_init(&roots,slots,1);assert(dnd_root_add(&roots,&root));
    dnd_managed_heap_init(&heap,memory,capacity);root=dnd_object_new(&heap,&DND_TYPE_OBJECT);assert(root);
    DndArray *save=dnd_managed_array_new(&heap,1048576u-(uint32_t)sizeof(DndArray),1);assert(save);qvalid(&heap,q);
    size_t occupied=2*H+object+1048576u;
    assert(q[2]==occupied&&q[3]==capacity&&q[5]>2*1024*1024&&q[8]==reserve&&q[7]==reserve);
    assert(q[6]==capacity-H-reserve-(H+object)-H);
    dnd_gc_collect(&heap,&roots);qvalid(&heap,q);
    assert(q[2]==H+object&&q[3]==H+object&&q[15]==occupied&&q[7]==reserve);
    root=NULL;dnd_gc_collect(&heap,NULL);qvalid(&heap,q);assert(!q[2]&&!q[3]&&q[15]==occupied);

    /* A free physical block may cross the save boundary by a prefix too small
     * for the allocator's explicit boundary split. Small ordinary allocation
     * still ends exactly at the boundary; a save-sized allocation uses the
     * same whole-block candidate rule as allocate_from_free. */
    for(int short_prefix=0;short_prefix<2;short_prefix++){
        memset(memory,0,capacity);dnd_managed_heap_init(&heap,memory,capacity);
        size_t prefix=H+object+(short_prefix?0:8),boundary=capacity-H-reserve;
        QualificationBlock *live=(QualificationBlock*)memory,*hole=(QualificationBlock*)(memory+boundary-prefix);
        live->size=(uint32_t)(boundary-prefix-H);live->next=hole;
        ((DndObject*)(memory+H))->type=&DND_TYPE_OBJECT;
        hole->size=(uint32_t)(capacity-(boundary-prefix)-H);hole->free=1;qlink(hole,NULL);
        heap.blocks=live;heap.free_list=heap.allocation_tail=hole;heap.used=capacity;
        heap.qualification_occupied=heap.qualification_peak=boundary-prefix;
        qvalid(&heap,q);assert(q[5]==reserve+prefix&&q[6]==prefix-H&&q[7]==reserve&&q[8]==reserve);
        if(short_prefix){
            DndObject *ordinary=dnd_object_new(&heap,&DND_TYPE_OBJECT);assert(ordinary);qvalid(&heap,q);
            assert((uint8_t*)ordinary+object==memory+boundary&&q[6]==0&&q[7]==reserve);
        }
        save=dnd_managed_array_new(&heap,(uint32_t)(reserve-sizeof(DndArray)),1);assert(save);qvalid(&heap,q);
        assert(q[7]==0&&q[6]==(short_prefix?0:prefix-H));
    }
    /* The query cannot expose a virtual save tail below expose_unused_tail's
     * minimum, or combine a preceding free hole with that unexposed tail. */
    memset(memory,0,capacity);dnd_managed_heap_init(&heap,memory,capacity);
    size_t remaining=H+qa8(sizeof(DndObject)+8)-8;
    QualificationBlock *live=(QualificationBlock*)memory;live->size=(uint32_t)(capacity-remaining-H);
    ((DndObject*)(memory+H))->type=&DND_TYPE_OBJECT;
    heap.blocks=heap.allocation_tail=live;heap.used=capacity-remaining;
    heap.qualification_occupied=heap.qualification_peak=heap.used;
    qvalid(&heap,q);assert(q[7]==0&&q[6]==0&&q[5]==remaining-H);
    free(memory);
}
static void qualification_invalid_and_heaps(void){
    const size_t capacity=32768,H=qheader();uint8_t *one=calloc(1,capacity),*two=calloc(1,capacity);assert(one&&two);
    DndManagedHeap a,b;uint32_t q[16],other[16];dnd_managed_heap_init(&a,one,capacity);dnd_managed_heap_init(&b,two,capacity);
    uint32_t first_epoch=a.qualification_epoch,second_epoch=b.qualification_epoch;assert(first_epoch&&second_epoch&&first_epoch!=second_epoch);
    DndObject *kept[2]={NULL,NULL};DndObject **slots[]={&kept[0],&kept[1]};DndRootSet roots;
    dnd_roots_init(&roots,slots,2);assert(dnd_root_add(&roots,&kept[0])&&dnd_root_add(&roots,&kept[1]));
    assert(dnd_managed_array_new(&a,128,1));kept[0]=dnd_object_new(&a,&DND_TYPE_OBJECT);assert(kept[0]);
    assert(dnd_managed_array_new(&a,256,1));kept[1]=dnd_object_new(&a,&DND_TYPE_OBJECT);assert(kept[1]);
    dnd_gc_collect(&a,&roots);assert(dnd_object_new(&b,&DND_TYPE_OBJECT));qvalid(&a,q);qvalid(&b,other);
    assert(other[2]==H+qa8(sizeof(DndObject))&&other[15]==other[2]);
    QualificationBlock *head=(QualificationBlock*)a.blocks,*next=head->next;
    head->next=(QualificationBlock*)((uintptr_t)one+capacity);qinvalid(&a,TOWN_QUAL_HEAP_INVALID);head->next=next;
    head->size+=8;qinvalid(&a,TOWN_QUAL_HEAP_INVALID);head->size-=8;
    a.qualification_occupied+=8;qinvalid(&a,TOWN_QUAL_COUNTER_MISMATCH);a.qualification_occupied-=8;
    void *free_list=a.free_list;a.free_list=NULL;qinvalid(&a,TOWN_QUAL_HEAP_INVALID);a.free_list=free_list;
    QualificationBlock *free_next;memcpy(&free_next,(uint8_t*)head+H,sizeof(free_next));
    qlink(head,head);qinvalid(&a,TOWN_QUAL_HEAP_INVALID);qlink(head,free_next);
    a.free_list=qblock(kept[0]);qinvalid(&a,TOWN_QUAL_HEAP_INVALID);a.free_list=free_list;
    size_t used=a.used;a.used=capacity+8;qinvalid(&a,TOWN_QUAL_HEAP_INVALID);a.used=used;qvalid(&a,q);
    dnd_managed_heap_init(&a,one,capacity);qvalid(&a,q);
    assert(q[14]!=first_epoch&&!q[2]&&!q[15]);qvalid(&b,q);assert(!memcmp(q,other,sizeof(q)));
    free(one);free(two);
}
static void qualification_checks(void){
    memset(&town_frame_counters,0,sizeof(town_frame_counters));
    qualification_holes();qualification_size_classes();qualification_reserve();qualification_invalid_and_heaps();
}
static void continuous_all_heap_counter_checks(void){
    _Alignas(8) unsigned char first[512],second[512];DndManagedHeap a,b;
    uint64_t before=town_frame_counters.managed_allocations;
    unsigned enabled=town_frame_counters.enabled;town_frame_counters.enabled=0;
    dnd_managed_heap_init(&a,first,sizeof(first));assert(town_frame_counters.managed_allocations==before);
    assert(dnd_object_new(&a,&DND_TYPE_OBJECT));assert(town_frame_counters.managed_allocations==before+1);
    dnd_managed_heap_init(&b,second,sizeof(second));assert(town_frame_counters.managed_allocations==before+1);
    assert(dnd_object_new(&b,&DND_TYPE_OBJECT));assert(town_frame_counters.managed_allocations==before+2);
    dnd_gc_collect(&a,NULL);dnd_gc_collect(&b,NULL);assert(town_frame_counters.managed_allocations==before+2);
    dnd_managed_heap_init(&a,first,sizeof(first));assert(town_frame_counters.managed_allocations==before+2);
    town_frame_counters.enabled=enabled;
}
int main(void){
    continuous_all_heap_counter_checks();
    const int size=4*1024*1024;void *memory=malloc(size);DndManagedHeap heap;dnd_managed_heap_init(&heap,memory,size);
    DndObject *root=NULL;DndObject **slots[]={&root};DndRootSet roots;dnd_roots_init(&roots,slots,1);assert(dnd_root_add(&roots,&root));
    for(int i=0;i<16000;i++){Node *n=(Node*)dnd_object_new(&heap,&type);assert(n);n->value=i;n->next=root;root=(DndObject*)n;}
    town_frame_counters.enabled=1;
    for(int i=0;i<100;i++)assert(dnd_object_new(&heap,&DND_TYPE_OBJECT));
    assert(town_frame_counters.count[TOWN_ALLOCATIONS]==100&&town_frame_counters.count[TOWN_FREE_SEARCHES]==0);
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
    free(memory);qualification_checks();puts("Managed allocator: rooted reuse/save regressions and read-only qualification counters, split/slack, reserve boundaries, GC/tail, multiheap epochs and invalid-state refusal passed");
}
