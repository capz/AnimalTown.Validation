#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>

/* Fault selected allocation sizes through the real resource allocator. */
static size_t denied_resource_size;
static int resource_allocations,denied_resource_allocations;
static int chunk_fail_after=-1,chunk_allocations;
static void *resource_malloc(size_t bytes){
    resource_allocations++;
    if(bytes==denied_resource_size){denied_resource_allocations++;return NULL;}
    if(bytes==256u*1024u+31u&&chunk_fail_after>=0&&chunk_allocations++==chunk_fail_after)return NULL;
    return malloc(bytes);
}
#define malloc resource_malloc
#include "draw_resources.c"
#undef malloc
/* Inspect the actual owners and published meshes in this fixture only. */
static int terrain_buffers(void){
    int bytes=0;
    for(int at=0;at<ta_capacity;){
        Resource *entry=find(ta_cache_token(at),BUFFER);assert(entry&&entry->bytes>0);
        bytes+=entry->bytes;at+=entry->bytes;
    }
    for(int i=0;i<ta_meta_count;i++){Resource *meta=find(ta_meta[i],BUFFER);assert(meta);bytes+=meta->bytes;}
    return bytes;
}
static int occupied_cache(void){
    int used=0;for(int i=0;i<ta_capacity/TA_BLOCK;i++)if(ta_used[i])used+=TA_BLOCK;
    return used;
}
static int largest_cache_extent(void){
    int largest=0,run=0;
    for(int i=0;i<ta_capacity/TA_BLOCK;i++){
        if(!ta_cache_offset(i*TA_BLOCK)||ta_used[i])run=0;
        if(!ta_used[i])run+=TA_BLOCK;
        if(run>largest)largest=run;
    }
    return largest;
}
static int region_count(void){
    int count=0;for(int i=0;i<TR_REGIONS;i++)if(tr_regions[i].meta)count++;
    return count;
}
static int region_storage(void){
    int used=0;for(int i=0;i<TR_POOLS;i++)used+=tr_pool_used[i]*TR_UNIT;
    return used;
}
static int region_reservation(void){
    int reserved=0;for(int i=0;i<TR_POOLS;i++)if(tr_pools[i])reserved+=TR_POOL_BYTES;
    return reserved;
}
static int section_triangles(int section){
    int first=animaltown_terrain_info(section,0),count=animaltown_terrain_info(section,1),triangles=0;
    assert(first>=0&&count>=0);
    for(int i=0;i<count;i++){
        TaPart *part=ta_part(first+i);assert(part);
        triangles+=(part->indices?part->indices:part->vertices)/3;
    }
    return triangles;
}
static bool active;
static int flushes;
int dnd_raw_depth(void){return 0;}
bool dnd_device_active(void){return active;}
void dnd_draw_backend_wait(void){}
void dnd_draw_backend_flush(void *p,int bytes,int operation){(void)p;(void)bytes;(void)operation;flushes++;}
static DndArray *array(int n,int size){DndArray *a=calloc(1,sizeof(*a)+(size_t)n*size);assert(a);a->length=n;a->element_size=size;return a;}
static int finish_bind(int view,int entry){
    int result=0;for(int i=0;i<10000&&result==0;i++)result=animaltown_terrain_bind_step(view,entry);
    return result;
}
static void finish_cancel(void){int result=0;for(int i=0;i<10000&&result==0;i++)result=animaltown_terrain_cancel_bind();assert(result==1);}
static void metadata_fragmentation_checks(void){
    denied_resource_size=256u*sizeof(TaPart)+31u;
    assert(!dnd_buffer_create(256*(int)sizeof(TaPart),32));
    assert(animaltown_terrain_reset(1600)==1);
    DndArray *v=array(3,36);int mesh=dnd_mesh_create_range(v,3,NULL,0,2,0);assert(mesh>0);
    for(int i=0;i<1600;i++){
        assert(animaltown_terrain_append(i,0,mesh,3)>0);
        assert(animaltown_terrain_complete(i)==1);
    }
    assert(ta_parts==1600&&ta_meta_count==(1600+TA_META_PARTS-1)/TA_META_PARTS);
    for(int i=0;i<1600;i++)assert(ta_part(i)->offset==i*128&&ta_part(i)->vertices==3);
    assert(dnd_draw_release(mesh)==0&&animaltown_terrain_reset(0)==1&&dnd_draw_live()==0);
    free(v);denied_resource_size=0;denied_resource_allocations=0;
    puts("Terrain metadata: 1600 parts survive rejected 9 KiB allocations with bounded small pages and exact reset cleanup");
}
static void shared_bake_checks(void){
    assert(dnd_draw_live()==0);
    denied_resource_size=TA_STAGE+31u;
    assert(!dnd_buffer_create(TA_STAGE,32)&&denied_resource_allocations==1);
    int allocations=resource_allocations;
    assert(animaltown_terrain_reset(2)==1&&resource_allocations==allocations+1);
    int cache=ta_cache;
    assert(ta_stage==cache&&find(cache,BUFFER)->holds==1&&dnd_draw_live()==1&&terrain_buffers()==TA_CACHE);
    assert(animaltown_terrain_reset(0)==1&&!find(cache,BUFFER)&&!ta_stage&&!ta_cache&&dnd_draw_live()==0&&dnd_aram_stat(4)==0);
    assert(animaltown_terrain_reset(2)==1&&ta_stage==ta_cache&&find(ta_cache,BUFFER)->holds==1);

    /* Two padded 32-KiB indexed parts exactly fill the input region. Distinct
     * vertices expose an overlapping in-place merge or a wrong DMA offset. */
    enum {VERTICES=900,INDICES=174};
    DndArray *v=array(VERTICES,36),*ix=array(INDICES,2);
    float *input=(float*)v->data;uint16_t *ids=(uint16_t*)ix->data;
    for(int i=0;i<VERTICES;i++){input[i*9]=(float)i;input[i*9+7]=i*.25f;input[i*9+8]=i*.5f;((uint32_t*)v->data)[i*9+6]=i%2?0xffffff00:0xffffffff;}
    for(int i=0;i<INDICES;i++)ids[i]=(uint16_t)(i*5);
    int source=dnd_mesh_create_range(v,VERTICES,ix,INDICES,2,0);assert(source);
    int vertex_bytes=VERTICES*(int)sizeof(DndDrawVertex),payload=vertex_bytes+INDICES*2;
    assert(((payload+31)&~31)==TA_STAGE/2);
    unsigned char *expected=calloc(1,TA_STAGE);assert(expected);
    Resource *mesh=find(source,MESH);memcpy(expected,mesh->data,(size_t)payload);
    assert(animaltown_terrain_append(0,3,source,0)==1);
    DndDrawVertex *points=(DndDrawVertex*)mesh->data;
    for(int i=0;i<VERTICES;i++){points[i].x+=1024;points[i].u=-points[i].u-1;}
    memcpy(expected+TA_STAGE/2,mesh->data,(size_t)payload);
    assert(animaltown_terrain_append(0,3,source,0)==2&&ta_tail==TA_STAGE);
    Resource *workspace=find(ta_cache,BUFFER);memset(workspace->data,0xa5,TA_CACHE);
    int live=dnd_draw_live(),bytes=dnd_draw_total_bytes();allocations=resource_allocations;
    assert(animaltown_terrain_complete(0)==1&&ta_stage==ta_cache&&workspace->holds==1);
    assert(dnd_draw_live()==live&&dnd_draw_total_bytes()==bytes&&resource_allocations==allocations);
    assert(!memcmp(workspace->data,expected,TA_STAGE)); /* Input survives output and descriptor writes. */
    assert(!memcmp(workspace->data+2*TA_STAGE,ta_part(0),sizeof(TaPart)));
    assert(!memcmp(workspace->data+TA_STAGE,expected,(size_t)vertex_bytes));
    assert(!memcmp(workspace->data+TA_STAGE+vertex_bytes,expected+TA_STAGE/2,(size_t)vertex_bytes));
    for(int i=TA_STAGE+ta_size(ta_part(0));i<2*TA_STAGE;i++)assert(workspace->data[i]==0xa5);
    for(int i=2*TA_STAGE+TA_PAGE_PARTS*(int)sizeof(TaPart);i<TA_CACHE;i++)assert(workspace->data[i]==0xa5);
    int view=animaltown_terrain_view();assert(view&&animaltown_terrain_bind(view,0)==-1);
    int plain=dnd_mesh_create_range(v,3,NULL,0,2,0);assert(plain);
    assert(animaltown_terrain_append(1,104,plain,3)==2);
    live=dnd_draw_live();bytes=dnd_draw_total_bytes();allocations=resource_allocations;
    assert(animaltown_terrain_complete(1)==1&&!ta_stage&&workspace->holds==0);
    assert(dnd_draw_live()==live&&dnd_draw_total_bytes()==bytes&&resource_allocations==allocations);
    assert(animaltown_terrain_info(0,1)==1&&animaltown_terrain_info(1,1)==1);
    assert(animaltown_terrain_bind(view,0)==1);mesh=find(view,MESH);
    assert(mesh->vertices==2*VERTICES&&mesh->indices==2*INDICES);
    assert(!memcmp(mesh->data,expected,(size_t)vertex_bytes)&&!memcmp(mesh->data+vertex_bytes,expected+TA_STAGE/2,(size_t)vertex_bytes));
    uint16_t *merged=(uint16_t*)(mesh->data+2*vertex_bytes);
    for(int i=0;i<INDICES;i++)assert(merged[i]==ids[i]&&merged[INDICES+i]==ids[i]+VERTICES);
    assert(animaltown_terrain_bind(view,1)==1&&!memcmp(find(view,MESH)->data,find(plain,MESH)->data,3*sizeof(DndDrawVertex)));
    assert(dnd_draw_release(view)==0&&dnd_draw_release(source)==0&&dnd_draw_release(plain)==0&&animaltown_terrain_reset(0)==1);
    assert(!ta_stage&&!ta_cache&&dnd_draw_live()==0&&dnd_aram_stat(4)==0&&denied_resource_allocations==1);
    denied_resource_size=0;free(expected);free(v);free(ix);
    puts("Shared terrain bake: one cache allocation, exact 64-KiB coalescer input, disjoint scratch, byte-exact DMA output and lease cleanup passed");
}
static void residency_checks(DndArray *vertices,DndArray *indices){
    assert(dnd_draw_live()==0&&animaltown_terrain_reset(1)==1);
    int source=dnd_mesh_create_range(vertices,12,indices,12,2,0);assert(source);
    unsigned char expected[456];memcpy(expected,find(source,MESH)->data,sizeof(expected));
    assert(animaltown_terrain_append(0,3,source,0)==1);
    assert(animaltown_terrain_append(0,104,source,0)==2);
    assert(animaltown_terrain_complete(0)==1&&dnd_draw_release(source)==0);
    int view=animaltown_terrain_view();assert(view&&animaltown_terrain_bind(view,0)==1);
    assert(occupied_cache()>0&&largest_cache_extent()<TA_CACHE);
    int aram=dnd_aram_stat(1),payload=ta_tail,resident=dnd_draw_total_bytes();
    int metadata=terrain_buffers()-TA_CACHE;
    assert(animaltown_terrain_suspend()==-1); /* A live mesh alias prevents release. */
    assert(dnd_draw_total_bytes()==resident&&dnd_aram_stat(1)==aram);
    active=true;assert(animaltown_terrain_suspend()==-1&&animaltown_terrain_resume()==-1);active=false;
    assert(animaltown_terrain_unbind(view)==1&&animaltown_terrain_suspend()==1);
    assert(animaltown_terrain_cache_capacity_bytes()==0&&terrain_buffers()==metadata);
    assert(dnd_draw_total_bytes()==resident-TA_CACHE&&dnd_aram_stat(1)==aram&&ta_tail==payload);
    assert(animaltown_terrain_suspend()==1); /* Idempotent suspension. */
    int filler=dnd_buffer_create(BUDGET-total_bytes-TA_CACHE/2,32);assert(filler);
    int full=dnd_draw_total_bytes();assert(animaltown_terrain_resume()==-2);
    assert(dnd_draw_total_bytes()==full&&animaltown_terrain_cache_capacity_bytes()==0&&dnd_aram_stat(1)==aram);
    assert(dnd_draw_release(filler)==0&&animaltown_terrain_resume()==1&&animaltown_terrain_resume()==1);
    assert(dnd_draw_total_bytes()==resident&&animaltown_terrain_cache_capacity_bytes()==TA_CACHE);
    assert(animaltown_terrain_bind_step(view,0)==0&&(ta_pending_view!=0)==1);
    assert(!find(view,MESH)->data&&animaltown_terrain_reset(0)==-1);
    assert(finish_bind(view,0)==1&&!memcmp(find(view,MESH)->data,expected,sizeof(expected)));
    unsigned char *previous=find(view,MESH)->data;int live=occupied_cache();
    assert(animaltown_terrain_bind_step(view,1)==0);
    assert(find(view,MESH)->data==previous);
    finish_cancel();
    assert(find(view,MESH)->data==previous&&occupied_cache()==live&&ta_part(1)->cache==-1&&!ta_request);
#ifdef DND_ARAM_TEST
    assert(animaltown_terrain_bind_step(view,1)==0);
    dnd_aram_test_fail_next();assert(finish_bind(view,1)==-3);
    assert(find(view,MESH)->data==previous&&occupied_cache()==live&&ta_part(1)->cache==-1&&!ta_request);
#endif
    assert(animaltown_terrain_unbind(view)==1&&animaltown_terrain_suspend()==1&&animaltown_terrain_resume()==1);
    int cold=dnd_aram_allocate(65536),buffer=dnd_buffer_create(65536,32);assert(cold&&buffer);
    int background=dnd_aram_request_native(cold,0,buffer,0,65536,1,2);assert(background>0);
    assert(dnd_aram_request_poll(background)==0);
    assert(animaltown_terrain_bind_step(view,0)==0&&finish_bind(view,0)==1);
    assert(!memcmp(find(view,MESH)->data,expected,sizeof(expected)));
    int result=0;for(int i=0;i<10000&&result==0;i++)result=dnd_aram_request_poll(background);assert(result==1);
    assert(dnd_draw_release(buffer)==0&&dnd_aram_dispose(cold)==0);
    for(int i=0;i<100;i++){
        assert(animaltown_terrain_unbind(view)==1&&animaltown_terrain_suspend()==1&&animaltown_terrain_resume()==1);
        assert(finish_bind(view,0)==1&&!memcmp(find(view,MESH)->data,expected,sizeof(expected)));
        assert(dnd_draw_total_bytes()==resident&&dnd_aram_stat(1)==aram);
    }
    assert(animaltown_terrain_unbind(view)==1&&animaltown_terrain_suspend()==1&&animaltown_terrain_resume()==1);
    assert(animaltown_terrain_bind_step(view,0)==0);
    int retired_cache=ta_cache;
    assert(dnd_draw_release(retired_cache)==0); /* Held until the owned DMA drains. */
    assert(finish_bind(view,0)==-3&&!find(retired_cache,BUFFER));
    assert(!find(view,MESH)->data&&occupied_cache()==0&&ta_part(0)->cache==-1&&!ta_request);
    /* External cache retirement is outside the private owner's normal API.
     * Repair that owner's bookkeeping only for this defensive lifetime probe. */
    ta_cache=ta_capacity=0;
    assert(animaltown_terrain_resume()==1&&finish_bind(view,0)==1);
    assert(!memcmp(find(view,MESH)->data,expected,sizeof(expected)));
    assert(animaltown_terrain_unbind(view)==1&&animaltown_terrain_suspend()==1&&animaltown_terrain_resume()==1);
    assert(animaltown_terrain_bind_step(view,0)==0);
    assert(dnd_draw_release(view)==0); /* Ticket hold prevents stale-handle reuse. */
    finish_cancel();assert(!find(view,MESH));
    assert(animaltown_terrain_suspend()==1&&animaltown_terrain_reset(0)==1&&dnd_draw_live()==0&&dnd_aram_stat(4)==0);
    puts("Terrain residency: exact 512 KiB release, retained ARAM, alias/GPU guards, budget rollback, owned DMA contention, cancellation and repeated resume passed");
}
static void fragmented_archive_checks(void){
    const int spaniel_bytes=244544,hamster_bytes=323200;
    int old_archive=dnd_aram_allocate(TA_BYTES),spaniel=dnd_aram_allocate(spaniel_bytes);
    assert(old_archive&&spaniel&&dnd_aram_dispose(old_archive)==0);
    int hamster=dnd_aram_allocate(hamster_bytes);
    assert(hamster&&dnd_aram_stat(2)>=TA_BYTES&&dnd_aram_stat(3)<TA_BYTES);
    assert(animaltown_terrain_reset(9)==1&&ta_store_count*TA_ARAM_BLOCK==TA_BYTES);

    /* Seven 32-KiB parts and a short part put the final mesh across a
     * backing block boundary. The blocks need not be adjacent in ARAM. */
    enum {VERTICES=900,INDICES=174};
    DndArray *v=array(VERTICES,36),*ix=array(INDICES,2);
    for(int i=0;i<VERTICES;i++)((float*)v->data)[i*9]=(float)i;
    for(int i=0;i<INDICES;i++)((uint16_t*)ix->data)[i]=(uint16_t)(i*5);
    int big=dnd_mesh_create_range(v,VERTICES,ix,INDICES,2,0);
    int short_mesh=dnd_mesh_create_range(v,3,NULL,0,2,0);
    assert(big&&short_mesh);
    for(int i=0;i<9;i++){
        assert(animaltown_terrain_append(i,3,i==7?short_mesh:big,0)==i+1);
        assert(animaltown_terrain_complete(i)==1);
    }
    assert(ta_part(8)->offset==TA_ARAM_BLOCK-TA_STAGE/2+128);
    assert(ta_tail==TA_ARAM_BLOCK+128&&ta_store_count*TA_ARAM_BLOCK==2*TA_ARAM_BLOCK);
    assert(dnd_aram_stat(1)==2*TA_ARAM_BLOCK+spaniel_bytes+hamster_bytes&&dnd_aram_stat(4)==4);
    int view=animaltown_terrain_view();
    Resource *expected=find(big,MESH);
    const size_t payload=VERTICES*sizeof(DndDrawVertex)+INDICES*sizeof(uint16_t);
    assert(view&&animaltown_terrain_bind(view,8)==1&&!memcmp(find(view,MESH)->data,expected->data,payload));
    assert(animaltown_terrain_bind(view,7)==1);
    const unsigned char *previous=find(view,MESH)->data;
    assert(animaltown_terrain_bind_step(view,8)==0);
    for(int i=0;i<1000&&ta_pending_bytes==0;i++)assert(animaltown_terrain_bind_step(view,8)==0);
    assert(ta_pending_bytes==TA_STAGE/2-128&&find(view,MESH)->data==previous);
    finish_cancel();
    assert(ta_part(8)->cache==-1&&find(view,MESH)->data==previous&&(ta_pending_view!=0)==0);
    assert(finish_bind(view,8)==1&&!memcmp(find(view,MESH)->data,expected->data,payload));
    assert(dnd_draw_release(view)==0&&dnd_draw_release(big)==0&&dnd_draw_release(short_mesh)==0);
    assert(animaltown_terrain_reset(0)==1&&ta_store_count*TA_ARAM_BLOCK==0&&dnd_draw_live()==0);
    assert(dnd_aram_dispose(spaniel)==0&&dnd_aram_dispose(hamster)==0&&dnd_aram_stat(1)==0);
    free(v);free(ix);
    puts("Terrain ARAM: fragmented bake, unused-block reclaim, split DMA and cancellation passed");
}
static void fragmented_cache_checks(void){
    assert(dnd_draw_live()==0);
    denied_resource_size=TA_CACHE+31u;
    /* Every partial fallback must roll back both cache and archive owners. */
    for(int i=0;i<2;i++){
        chunk_fail_after=i;chunk_allocations=0;
        assert(animaltown_terrain_reset(20)==-2);
        assert(!ta_cache&&!ta_stage&&!terrain_buffers()&&dnd_draw_live()==0&&dnd_aram_stat(1)==0);
        for(int j=0;j<3;j++)assert(!ta_cache_extra[j]);
    }
    chunk_fail_after=-1;
    assert(animaltown_terrain_reset(20)==1&&ta_cache_span==TA_CACHE_CHUNK);
    assert(terrain_buffers()==TA_CACHE&&ta_stage==ta_cache&&dnd_draw_live()==2);
    int chunks[4];for(int i=0;i<2;i++)chunks[i]=ta_cache_token(i*TA_CACHE_CHUNK);
    /* Warm rebuilds retain both allocations, including the scratch lease. */
    assert(animaltown_terrain_reset(20)==1);
    for(int i=0;i<2;i++)assert(chunks[i]==ta_cache_token(i*TA_CACHE_CHUNK));
    enum {VERTICES=1818}; /* 65,448 bytes: four rounded meshes per chunk. */
    DndArray *v=array(VERTICES,36);int mesh=dnd_mesh_create_range(v,VERTICES,NULL,0,2,0);assert(mesh);
    int payload=VERTICES*36;
    for(int i=0;i<20;i++){
        memset(find(mesh,MESH)->data,i+1,(size_t)payload);
        assert(animaltown_terrain_append(i,0,mesh,0)==i+1);
        assert(animaltown_terrain_complete(i)==1);
    }
    assert(dnd_draw_release(mesh)==0&&!ta_stage&&largest_cache_extent()==TA_CACHE_CHUNK);
    active=true;assert(animaltown_terrain_grow()==-1);active=false;
    int views[17];for(int i=0;i<17;i++)views[i]=animaltown_terrain_view();
    for(int i=0;i<16;i++){
        if(i==8||i==12){
            int before=total_bytes;
            assert(animaltown_terrain_bind_step(views[i],i)==-2&&!ta_pending_view);
            chunk_fail_after=chunk_allocations=0;
            assert(animaltown_terrain_grow()==-2&&total_bytes==before&&ta_capacity==i*TA_STAGE);
            chunk_fail_after=-1;
            assert(animaltown_terrain_grow()==1&&total_bytes==before+TA_CACHE_CHUNK);
            chunks[i/4]=ta_cache_token(i*TA_STAGE);
            assert(animaltown_terrain_cache_capacity_bytes()==(i+4)*TA_STAGE&&largest_cache_extent()==TA_CACHE_CHUNK);
        }
        assert((i<8?animaltown_terrain_bind(views[i],i):finish_bind(views[i],i))==1);
        Resource *view=find(views[i],MESH);assert(view->terrain_parent==chunks[i/4]);
        for(int j=0;j<payload;j++)assert(view->data[j]==i+1);
    }
    assert(occupied_cache()==TA_CACHE_LIMIT&&animaltown_terrain_grow()==-2&&largest_cache_extent()==0);
    assert(animaltown_terrain_bind(views[16],16)==-2&&ta_part(16)->cache==-1);
    /* A view on the final chunk alone still prevents cache disposal. */
    for(int i=0;i<15;i++)assert(animaltown_terrain_unbind(views[i])==1);
    assert(animaltown_terrain_suspend()==-1);
    int resident=total_bytes,aram=dnd_aram_stat(1);
    assert(animaltown_terrain_unbind(views[15])==1&&animaltown_terrain_suspend()==1);
    assert(total_bytes==resident-TA_CACHE_LIMIT&&dnd_aram_stat(1)==aram);
    for(int i=0;i<4;i++)assert(!find(chunks[i],BUFFER));
    /* The uninitialized resume path also rolls back a partially built cache. */
    for(int i=0;i<2;i++){
        chunk_fail_after=i;chunk_allocations=0;
        assert(animaltown_terrain_resume()==-2&&!ta_cache&&total_bytes==resident-TA_CACHE_LIMIT);
    }
    chunk_fail_after=-1;
    assert(animaltown_terrain_resume()==1&&ta_cache_span==TA_CACHE_CHUNK&&total_bytes==resident-TA_CACHE);
    assert(animaltown_terrain_grow()==1);
    for(int i=0;i<12;i++)assert(finish_bind(views[i],i)==1);
    assert(animaltown_terrain_grow()==1&&total_bytes==resident);
    assert(animaltown_terrain_bind_step(views[12],12)==0);
    assert(animaltown_terrain_grow()==-1); /* Pending transfer owns its destination. */
    for(int i=0;i<1000&&ta_pending_bytes==0;i++)assert(animaltown_terrain_bind_step(views[12],12)==0);
    assert(ta_pending_bytes>0); /* Split ARAM transfer into the final MEM1 chunk. */
    finish_cancel();assert(ta_part(12)->cache==-1&&!find(views[12],MESH)->data);
    assert(finish_bind(views[12],12)==1);
    for(int j=0;j<payload;j++)assert(find(views[12],MESH)->data[j]==13);
    assert(animaltown_terrain_bind(views[0],12)==1); /* Reparent across cache chunks. */
    assert(find(views[0],MESH)->terrain_parent==find(views[12],MESH)->terrain_parent);
    assert(ta_part(0)->cache==-1&&ta_part(12)->users==2);
    active=true;assert(animaltown_terrain_suspend()==-1);active=false;
    for(int i=0;i<17;i++)assert(dnd_draw_release(views[i])==0);
    assert(animaltown_terrain_suspend()==1&&animaltown_terrain_reset(0)==1);
    assert(dnd_draw_live()==0&&total_bytes==0&&dnd_aram_stat(1)==0);
    free(v);denied_resource_size=0;denied_resource_allocations=0;
    puts("Fragmented terrain cache: full 1 MiB capacity, four owners, exact sync/async DMA, cancellation, warm reset and partial cold/resume rollback passed");
}
static int finish_region(int section){
    int rc=0;for(int i=0;i<10000&&(rc==0||rc==2);i++)rc=animaltown_terrain_complete(section);return rc;
}
static void regional_checks(void){
    assert(animaltown_terrain_regions(1000)==1);
    assert(dnd_aram_stat(4)==0&&region_storage()==0&&animaltown_terrain_region_workspace_bytes()==0); /* No full-town reservation. */
    DndArray *v=array(12,36),*ix=array(12,2);float *p=(float*)v->data;uint16_t *ids=(uint16_t*)ix->data;
    for(int i=0;i<12;i++){p[i*9]=i;p[i*9+7]=i*.5f;((uint32_t*)v->data)[i*9+6]=i%2?0xffffff00:0xffffffff;ids[i]=(uint16_t)i;}
    int source=dnd_mesh_create_range(v,12,ix,12,2,0);assert(source);
    unsigned char expected[456];memcpy(expected,find(source,MESH)->data,sizeof(expected));
    assert(animaltown_terrain_begin_region(700)==1);
    assert(animaltown_terrain_region_workspace_bytes()==2*TR_STAGE+2*TR_PARTS*(int)sizeof(TaPart));
    int owners=dnd_draw_live(),allocations=resource_allocations;
    assert(animaltown_terrain_append_region(700,0,v,12,ix,12,2)==1);
    assert(animaltown_terrain_append_region(700,0,v,12,ix,12,2)==1);
    assert(dnd_draw_live()==owners&&resource_allocations==allocations); /* No native scratch mesh. */
    assert(tr_map[700]<0&&tr_map[0]<0);
    assert(finish_region(700)==1&&animaltown_terrain_info(700,1)==1&&section_triangles(700)==8);
    int first=animaltown_terrain_info(700,0),view=animaltown_terrain_view();assert(view);
    assert(finish_bind(view,first)==1&&animaltown_terrain_drop_region(700)==0);
    Resource *mesh=find(view,MESH);assert(mesh->vertices==24&&mesh->indices==24);
    assert(!memcmp(mesh->data,expected,12*sizeof(DndDrawVertex)));
    assert(!memcmp(mesh->data+12*sizeof(DndDrawVertex),expected,12*sizeof(DndDrawVertex)));
    uint16_t *merged=(uint16_t*)(mesh->data+24*sizeof(DndDrawVertex));
    for(int i=0;i<12;i++)assert(merged[i]==ids[i]&&merged[12+i]==ids[i]+12);
    /* A new region can publish while the old region remains a live GX alias. */
    assert(animaltown_terrain_begin_region(4)==1&&animaltown_terrain_append_region(4,104,v,12,NULL,0,2)==1);
    assert(finish_region(4)==1&&tr_map[4]>=0&&mesh->terrain_parent);
    assert(region_reservation()==TR_POOL_BYTES&&dnd_aram_stat(4)==1); /* Multiple regions share one lazy owner. */
    assert(animaltown_terrain_unbind(view)==1&&animaltown_terrain_drop_region(700)==1);
    assert(tr_map[700]<0&&tr_map[4]>=0);
    /* A rejected metadata allocation returns its range while preserving other
     * regions sharing that pool; cancellation must not free it twice. */
    assert(animaltown_terrain_begin_region(8)==1&&animaltown_terrain_append_region(8,104,v,12,NULL,0,2)==1);
    denied_resource_size=((sizeof(TaPart)+31u)&~(size_t)31u)+31u;
    assert(finish_region(8)==-2&&region_reservation()==TR_POOL_BYTES&&animaltown_terrain_cancel_region()==1);
    denied_resource_size=0;denied_resource_allocations=0;
    assert(animaltown_terrain_begin_region(9)==1&&animaltown_terrain_append_region(9,104,v,12,NULL,0,2)==1);
    while(!tr_request){int rc=animaltown_terrain_complete(9);assert(rc==0||rc==2);}
    assert(animaltown_terrain_reset(0)==-1); /* Never drop an in-flight write's owners. */
    int canceled=0;while(!canceled)canceled=animaltown_terrain_cancel_region();
    assert(tr_map[9]<0&&tr_map[4]>=0);
    assert(animaltown_terrain_suspend()==1&&tr_input==0&&tr_output==0&&tr_descriptors==0&&animaltown_terrain_region_workspace_bytes()==0);
    assert(animaltown_terrain_resume()==1&&finish_bind(view,animaltown_terrain_info(4,0))==1);
    assert(!memcmp(find(view,MESH)->data,expected,12*sizeof(DndDrawVertex))); /* Nonzero pool offset. */
    assert(animaltown_terrain_unbind(view)==1&&animaltown_terrain_drop_region(4)==1);
    /* Long visits/revisits reuse region slots and return every native/ARAM byte. */
    for(int cycle=0;cycle<1000;cycle++){
        int section=cycle%1000;assert(animaltown_terrain_begin_region(section)==1);
        assert(animaltown_terrain_append_region(section,0,v,12,ix,12,2)==1&&finish_region(section)==1);
        assert(region_storage()<TR_LIMIT&&region_count()==1&&animaltown_terrain_drop_region(section)==1);
    }
    DndArray *large=array(3000,36);float *lv=(float*)large->data;
    for(int i=0;i<3000;i++){lv[i*9]=(float)i;((uint32_t*)large->data)[i*9+6]=0xffffffff;}
    int capacity_hit=0;
    for(int i=0;i<64;i++){
        assert(animaltown_terrain_begin_region(i)==1&&animaltown_terrain_append_region(i,0,large,3000,NULL,0,2)==1);
        int rc=finish_region(i);if(rc==-4){capacity_hit=1;while(!animaltown_terrain_cancel_region()){}break;}assert(rc==1);
        assert(region_reservation()<=TR_LIMIT&&dnd_aram_stat(4)<=TR_POOLS);
    }
    assert(capacity_hit&&region_storage()<=TR_LIMIT&&region_count()<64);free(large);
    for(int i=0;i<64;i++)assert(animaltown_terrain_drop_region(i)==1);
    assert(region_reservation()==0&&dnd_aram_stat(4)==0);
    for(int i=0;i<TR_REGIONS;i++)assert(animaltown_terrain_begin_region(i)==1&&finish_region(i)==1);
    assert(animaltown_terrain_begin_region(999)==-4&&region_count()==TR_REGIONS); /* Empty pages are bounded too. */
    for(int i=0;i<TR_REGIONS;i++)assert(animaltown_terrain_drop_region(i)==1);
    assert(dnd_draw_release(view)==0&&dnd_draw_release(source)==0&&animaltown_terrain_reset(0)==1);
    assert(dnd_draw_live()==0&&dnd_aram_stat(4)==0&&total_bytes==0);free(v);free(ix);
    puts("Regional archive: sparse/out-of-order preparation, no scratch meshes, exact coalesced attributes/indices, live-view-safe publication/eviction, async cancellation, suspension and 1000 bounded revisits passed");
}
int main(void){
    assert(dnd_aram_initialize(2*1024*1024));
    metadata_fragmentation_checks();
    regional_checks();
    shared_bake_checks();
    fragmented_archive_checks();
    fragmented_cache_checks();
    DndArray *v=array(12,36),*ix=array(12,2);float *p=(float*)v->data;uint16_t *ids=(uint16_t*)ix->data;
    for(int i=0;i<12;i++){p[i*9]=i;p[i*9+7]=4+i*.5f;((uint32_t*)v->data)[i*9+6]=i%2?0xffffff00:0xffffffff;ids[i]=(uint16_t)(i%6);}
    int indexed=dnd_mesh_create_range(v,12,ix,12,2,0),plain=dnd_mesh_create_range(v,12,NULL,0,2,0);
    assert(indexed>0&&plain>0&&animaltown_terrain_reset(2)==1);
    assert(terrain_buffers()==TA_CACHE&&ta_stage==ta_cache); /* Bake borrows the idle cache. */
    Resource *source=find(indexed,MESH);unsigned char expected[456];memcpy(expected,source->data,sizeof(expected));
    assert(animaltown_terrain_append(-1,0,indexed,0)==-1);
    assert(animaltown_terrain_append(1,0,indexed,0)==-1);
    assert(animaltown_terrain_append(0,3,indexed,0)==1);
    assert(animaltown_terrain_append(0,55,plain,6)==2);
    assert(animaltown_terrain_complete(0)==1&&animaltown_terrain_info(0,0)==-1);
    assert(animaltown_terrain_append(1,104,plain,6)==3);
    assert(animaltown_terrain_append(1,110,plain,6)==-1);
    assert(animaltown_terrain_append(1,107,plain,6)==4);
    assert(animaltown_terrain_complete(1)==1);
    assert(animaltown_terrain_info(0,0)==0&&animaltown_terrain_info(0,1)==2&&section_triangles(0)==6);
    assert(animaltown_terrain_info(1,0)==2&&animaltown_terrain_info(1,1)==2&&animaltown_terrain_kind(1)==55&&animaltown_terrain_kind(3)==107);
    assert(animaltown_terrain_append(1,3,indexed,0)==-1);
    assert(dnd_draw_release(indexed)==0&&dnd_draw_release(plain)==0);
    int view=animaltown_terrain_view();assert(view>0&&dnd_draw_bytes(view)==1);
    assert(animaltown_terrain_bind(view,0)==1);Resource *r=find(view,MESH);assert(r&&r->vertices==12&&r->indices==12&&!memcmp(r->data,expected,sizeof(expected)));
    assert(animaltown_terrain_reset(0)==-1);
    int flushed=flushes;
    for(int i=0;i<10000;i++){
        assert(animaltown_terrain_bind(view,i%4)==1);assert(animaltown_mesh_recycle(view,v,6,ix,6)==-1);
        assert(r->vertices==(i%4?6:12));assert(r->indices==(i%4?0:12));
    }
    assert(flushes==flushed&&find(view,MESH)==r);
    active=true;assert(animaltown_terrain_bind(view,0)==-1&&animaltown_terrain_unbind(view)==-1&&animaltown_terrain_reset(0)==-1&&!animaltown_terrain_view());active=false;
    assert(animaltown_terrain_bind(view,9999)==-1);
    assert(animaltown_terrain_unbind(view)==1&&r->data==NULL&&!r->terrain_parent);
    assert(animaltown_terrain_reset(0)==1&&dnd_draw_live()==1&&dnd_draw_bytes(view)==1&&dnd_aram_stat(4)==0);
    assert(animaltown_terrain_bind(view,0)==-1&&dnd_draw_release(view)==0&&dnd_draw_live()==0);
    assert(animaltown_terrain_reset(1)==1);plain=dnd_mesh_create_range(v,12,NULL,0,2,0);
    assert(animaltown_terrain_append(0,0,plain,6)==1&&animaltown_terrain_complete(0)==1);
    view=animaltown_terrain_view();assert(animaltown_terrain_bind(view,0)==1);r=find(view,MESH);int page=r->terrain_parent;
    assert(dnd_draw_release(page)==0&&r->data!=NULL); // Parent remains pinned through pending disposal.
    assert(dnd_draw_release(view)==0);assert(!find(page,BUFFER));
    // Simulate external buffer retirement only for this lifetime probe.
    ta_cache=ta_capacity=0;assert(animaltown_terrain_reset(0)==1);assert(dnd_draw_release(plain)==0&&dnd_draw_live()==0);
    // Adjacent halves: exact indexed attributes, triangle order and rebasing.
    assert(animaltown_terrain_reset(1)==1);indexed=dnd_mesh_create_range(v,12,ix,12,2,0);plain=dnd_mesh_create_range(v,12,NULL,0,2,0);
    assert(animaltown_terrain_append(0,3,indexed,0)==1);
    assert(animaltown_terrain_append(0,104,plain,6)==2);
    assert(animaltown_terrain_append(0,3,indexed,0)==3);
    assert(animaltown_terrain_append(0,107,plain,6)==4);
    int cold_resources=dnd_draw_live();
    assert(animaltown_terrain_complete(0)==1&&animaltown_terrain_info(0,1)==3&&section_triangles(0)==12);
    assert(dnd_draw_live()==cold_resources&&!ta_stage&&find(ta_cache,BUFFER)->holds==0); /* Seal retires only the shared lease. */
    assert(animaltown_terrain_kind(0)==3&&animaltown_terrain_kind(1)==104&&animaltown_terrain_kind(2)==107);
    view=animaltown_terrain_view();assert(animaltown_terrain_bind(view,0)==1);r=find(view,MESH);
    assert(r->vertices==24&&r->indices==24&&!r->uniform_color);
    assert(!memcmp(r->data,expected,432)&&!memcmp(r->data+432,expected,432));
    uint16_t *merged_ids=(uint16_t*)(r->data+864);
    for(int i=0;i<12;i++){assert(merged_ids[i]==ids[i]);assert(merged_ids[i+12]==ids[i]+12);}
    assert(dnd_draw_release(view)==0&&dnd_draw_release(indexed)==0&&dnd_draw_release(plain)==0&&animaltown_terrain_reset(0)==1);
    // Different uniform tints must keep separate indexed GX material classes.
    assert(animaltown_terrain_reset(1)==1);plain=dnd_mesh_create_range(v,12,NULL,0,2,0);
    Resource *colored=find(plain,MESH);for(int i=0;i<12;i++)((DndDrawVertex*)colored->data)[i].color=0xff123456;
    assert(animaltown_terrain_append(0,3,plain,6)==1);
    for(int i=0;i<12;i++)((DndDrawVertex*)colored->data)[i].color=0xff654321;
    assert(animaltown_terrain_append(0,3,plain,6)==2);
    assert(animaltown_terrain_complete(0)==1&&animaltown_terrain_info(0,1)==2);
    assert(dnd_draw_release(plain)==0&&animaltown_terrain_reset(0)==1);
    assert(animaltown_terrain_reset(1)==1);
    DndArray *big=array(1818,36);plain=dnd_mesh_create_range(big,1818,NULL,0,2,0);assert(plain>0);
    for(int i=0;i<17;i++)assert(animaltown_terrain_append(0,104,plain,1818)==i+1);
    assert(animaltown_terrain_complete(0)==1&&dnd_draw_release(plain)==0);
    int pool[17];for(int i=0;i<17;i++){pool[i]=animaltown_terrain_view();assert(pool[i]);}
    assert(TA_CACHE==512*1024&&TA_CACHE_LIMIT==1024*1024&&TA_CACHE_CHUNK==256*1024);
    for(int i=0;i<16;i++){
        if(i==8||i==12){
            assert(animaltown_terrain_bind(pool[i],i)==-2);
            int before=total_bytes;
            int filler=dnd_buffer_create(BUDGET-before-TA_CACHE_CHUNK+32,32);assert(filler);
            assert(animaltown_terrain_grow()==-2&&animaltown_terrain_cache_capacity_bytes()==i*TA_STAGE);
            assert(dnd_draw_release(filler)==0&&total_bytes==before);
            assert(animaltown_terrain_grow()==1);
        }
        assert(animaltown_terrain_bind(pool[i],i)==1);
    }
    unsigned char saved[36];memcpy(saved,find(pool[0],MESH)->data,sizeof(saved));int resident=terrain_buffers();
    assert(animaltown_terrain_bind(pool[16],16)==-2&&!memcmp(saved,find(pool[0],MESH)->data,sizeof(saved)));
    assert(terrain_buffers()==resident&&animaltown_terrain_cache_capacity_bytes()==TA_CACHE_LIMIT);
    assert(animaltown_terrain_unbind(pool[0])==1&&animaltown_terrain_bind(pool[16],16)==1);
    assert(animaltown_terrain_cache(0)==-1); /* Never drop live GX aliases. */
    for(int i=0;i<17;i++)assert(dnd_draw_release(pool[i])==0);
    resident=terrain_buffers();int aram=dnd_aram_stat(4);
    assert(animaltown_terrain_cache(0)==1&&terrain_buffers()==resident-TA_CACHE_LIMIT&&dnd_aram_stat(4)==aram);
    resident-=TA_CACHE_LIMIT-TA_CACHE;
    assert(animaltown_terrain_cache(0)==1&&animaltown_terrain_cache(1)==1&&terrain_buffers()==resident);
    int restored=animaltown_terrain_view();assert(restored&&animaltown_terrain_bind(restored,0)==1);
    assert(!memcmp(saved,find(restored,MESH)->data,sizeof(saved)));
    active=true;assert(animaltown_terrain_cache(0)==-1);active=false;
    assert(animaltown_terrain_cache(0)==-1&&animaltown_terrain_unbind(restored)==1);
    assert(dnd_draw_release(restored)==0);
    for(int cycle=0;cycle<32;cycle++)assert(animaltown_terrain_cache(0)==1&&animaltown_terrain_cache(1)==1);
    assert(terrain_buffers()==resident&&dnd_aram_stat(4)==aram);

    int original=ta_cache;
    assert(animaltown_terrain_grow()==1&&animaltown_terrain_grow()==1);
    assert(animaltown_terrain_reset(1)==1&&ta_cache==original&&ta_capacity==TA_CACHE);
    assert(terrain_buffers()==TA_CACHE&&total_bytes==TA_CACHE&&dnd_draw_live()==1);
    assert(animaltown_terrain_reset(0)==1&&dnd_draw_live()==0&&dnd_aram_stat(4)==0);free(big);
    assert(animaltown_terrain_reset(1)==1);
    plain=dnd_mesh_create_range(v,12,NULL,0,2,0);assert(plain>0);
    assert(animaltown_terrain_append(0,104,plain,6)==1);
    assert(animaltown_terrain_append(0,107,plain,6)==2);
    assert(animaltown_terrain_append(0,107,plain,6)==3);
    assert(animaltown_terrain_append(0,108,plain,6)==4); /* Opaque riverbed. */
    assert(animaltown_terrain_append(0,109,plain,6)==5); /* Faceted rocks. */
    assert(animaltown_terrain_append(0,110,plain,6)==-1);
    assert(animaltown_terrain_complete(0)==1);
    assert(animaltown_terrain_info(0,1)==4&&animaltown_terrain_kind(0)==104&&animaltown_terrain_kind(1)==107);
    assert(animaltown_terrain_kind(2)==108&&animaltown_terrain_kind(3)==109);
    assert(animaltown_terrain_info(0,3)==-1&&section_triangles(0)==10);
    view=animaltown_terrain_view();assert(view>0);
    for(int part=2;part<4;part++){
        assert(animaltown_terrain_bind(view,part)==1);
        r=find(view,MESH);assert(r&&r->vertices==6&&!r->indices);
        assert(!memcmp(r->data,find(plain,MESH)->data,6*sizeof(DndDrawVertex)));
    }
    assert(dnd_draw_release(view)==0);
    assert(dnd_draw_release(plain)==0&&animaltown_terrain_reset(0)==1);
    residency_checks(v,ix);free(v);free(ix);puts("Terrain archive: exact indexed/trimmed payloads retain UV/alpha; 10000 byte-exact ARAM view binds; no uploads/allocations; atomic cache exhaustion, save-cache suspension/resume, reuse, guards and pinned parent lifetime passed");

}
