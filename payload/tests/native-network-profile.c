#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "dnd_network.h"
#include "dnd_timing.h"

static unsigned allocation_calls,free_calls,clock_calls,bridge_calls;
static int fail_allocation,reverse_clock;
static size_t calloc_count,calloc_bytes;
static void *test_malloc(size_t bytes){
    allocation_calls++;void *result=fail_allocation?NULL:malloc(bytes);errno=result?EDOM:ENOMEM;return result;
}
static void *test_calloc(size_t count,size_t bytes){
    allocation_calls++;calloc_count=count;calloc_bytes=bytes;
    void *result=fail_allocation?NULL:calloc(count,bytes);errno=result?EDOM:ENOMEM;return result;
}
static void test_free(void *pointer){free_calls++;free(pointer);errno=ERANGE;}
#define malloc test_malloc
#define calloc test_calloc
#define free test_free
#include <native-network-profile.c>
#undef malloc
#undef calloc
#undef free

_Static_assert(sizeof(network_profile)+sizeof(frozen_network)<128,"bounded native counters");
_Static_assert(sizeof(void*)!=4||sizeof(tls_allocations)==4096,"PPC ledger is exactly four KiB");
static unsigned expected_id;
static uintptr_t expected_arguments[6];
static int64_t tls_seconds=INT64_C(0x123456789ab);
static int entry(unsigned id,uintptr_t a,uintptr_t b,uintptr_t c,uintptr_t d,uintptr_t e,uintptr_t f){
    uintptr_t actual[]={a,b,c,d,e,f};
    assert(id==expected_id&&memcmp(actual,expected_arguments,sizeof actual)==0);
    assert(errno==EIO);bridge_calls++;errno=EPIPE;return -123;
}
int64_t dnd_timing_now(void){
    unsigned part=clock_calls++%2;errno=ENOSYS;
    return part?(reverse_clock?999:1023):1000;
}
#define I(v) ((uintptr_t)(intptr_t)(v))
int dnd_net_start(int a,int b,int c,int d){return entry(1,I(a),I(b),I(c),I(d),0,0);}
int dnd_net_status(void){return entry(2,0,0,0,0,0,0);}
int dnd_net_open(int a){return entry(3,I(a),0,0,0,0,0);}
int dnd_net_bind(int a,int b,int c){return entry(4,I(a),I(b),I(c),0,0,0);}
int dnd_net_listen(int a,int b){return entry(5,I(a),I(b),0,0,0,0);}
int dnd_net_accept(int a,DndArray *b){return entry(6,I(a),(uintptr_t)b,0,0,0,0);}
int dnd_net_connect(int a,int b,int c){return entry(7,I(a),I(b),I(c),0,0,0);}
int dnd_net_connected(int a){return entry(8,I(a),0,0,0,0,0);}
int dnd_net_read(int a,DndArray *b,int c,int d,DndArray *e){return entry(9,I(a),(uintptr_t)b,I(c),I(d),(uintptr_t)e,0);}
int dnd_net_write(int a,DndArray *b,int c,int d,int e,int f){return entry(10,I(a),(uintptr_t)b,I(c),I(d),I(e),I(f));}
int dnd_net_endpoint(int a,DndArray *b,int c){return entry(11,I(a),(uintptr_t)b,I(c),0,0,0);}
int dnd_net_option(int a,int b,int c){return entry(12,I(a),I(b),I(c),0,0,0);}
int dnd_net_close(int a){return entry(13,I(a),0,0,0,0,0);}
int dnd_net_stop(void){return entry(14,0,0,0,0,0,0);}
int dnd_net_tls_configure(DndArray *a,DndArray *b,int64_t c){assert(c==tls_seconds);return entry(15,(uintptr_t)a,(uintptr_t)b,(uintptr_t)c,0,0,0);}
int dnd_net_tls_configure_local_clock(DndArray *a,DndArray *b,int64_t c){assert(c==tls_seconds);return entry(16,(uintptr_t)a,(uintptr_t)b,(uintptr_t)c,0,0,0);}
int dnd_net_tls_reset(void){return entry(17,0,0,0,0,0,0);}
int dnd_net_tls_random(int a,DndArray *b,int c,int d){return entry(18,I(a),(uintptr_t)b,I(c),I(d),0,0);}
int dnd_net_tls_start(int a,DndString *b){return entry(19,I(a),(uintptr_t)b,0,0,0,0);}
int dnd_net_tls_handshake(int a){return entry(20,I(a),0,0,0,0,0);}

static struct {DndArray array;uint32_t words[16];} snapshot;
static uint32_t *read_snapshot(void){
    snapshot.array.element_size=4;snapshot.array.length=16;
    assert(animaltown_network_profile_snapshot(&snapshot.array)==1);return snapshot.words;
}
#define EXPECT(id,a,b,c,d,e,f,call) do { \
    expected_id=id;uintptr_t arguments[]={a,b,c,d,e,f};memcpy(expected_arguments,arguments,sizeof arguments); \
    errno=EIO;assert((call)==-123&&errno==EPIPE); \
}while(0)
static void wrapper_checks(void){
    DndArray *a=(DndArray*)(uintptr_t)0x1234,*b=(DndArray*)(uintptr_t)0x5678;
    DndString *s=(DndString*)(uintptr_t)0x9abc;
    /* No capture means no timer calls and no changes to original arguments. */
    EXPECT(1,I(-7),2,3,4,0,0,animaltown_profile_net_start(-7,2,3,4));
    assert(clock_calls==0&&animaltown_network_profile_calls()==0);
    animaltown_network_profile_window(1);
    EXPECT(1,I(-7),2,3,4,0,0,animaltown_profile_net_start(-7,2,3,4));
    EXPECT(2,0,0,0,0,0,0,animaltown_profile_net_status());
    EXPECT(3,8,0,0,0,0,0,animaltown_profile_net_open(8));
    EXPECT(4,8,I(-9),10,0,0,0,animaltown_profile_net_bind(8,-9,10));
    EXPECT(5,8,11,0,0,0,0,animaltown_profile_net_listen(8,11));
    EXPECT(6,8,(uintptr_t)a,0,0,0,0,animaltown_profile_net_accept(8,a));
    EXPECT(7,8,I(-9),12,0,0,0,animaltown_profile_net_connect(8,-9,12));
    EXPECT(8,8,0,0,0,0,0,animaltown_profile_net_connected(8));
    EXPECT(9,8,(uintptr_t)a,13,14,(uintptr_t)b,0,animaltown_profile_net_read(8,a,13,14,b));
    EXPECT(10,8,(uintptr_t)a,13,14,I(-9),15,animaltown_profile_net_write(8,a,13,14,-9,15));
    EXPECT(11,8,(uintptr_t)a,1,0,0,0,animaltown_profile_net_endpoint(8,a,1));
    EXPECT(12,8,16,17,0,0,0,animaltown_profile_net_option(8,16,17));
    EXPECT(13,8,0,0,0,0,0,animaltown_profile_net_close(8));
    EXPECT(14,0,0,0,0,0,0,animaltown_profile_net_stop());
    EXPECT(15,(uintptr_t)a,(uintptr_t)b,(uintptr_t)tls_seconds,0,0,0,animaltown_profile_net_tls_configure(a,b,tls_seconds));
    EXPECT(16,(uintptr_t)a,(uintptr_t)b,(uintptr_t)tls_seconds,0,0,0,animaltown_profile_net_tls_configure_local_clock(a,b,tls_seconds));
    EXPECT(17,0,0,0,0,0,0,animaltown_profile_net_tls_reset());
    EXPECT(18,8,(uintptr_t)a,18,19,0,0,animaltown_profile_net_tls_random(8,a,18,19));
    EXPECT(19,8,(uintptr_t)s,0,0,0,0,animaltown_profile_net_tls_start(8,s));
    EXPECT(20,8,0,0,0,0,0,animaltown_profile_net_tls_handshake(8));
    assert(clock_calls==40&&bridge_calls==21&&animaltown_network_profile_calls()==20);
    assert(animaltown_network_profile_longest()==23&&animaltown_network_profile_timing_valid());
    animaltown_network_profile_window(0);
    EXPECT(2,0,0,0,0,0,0,animaltown_profile_net_status());
    assert(clock_calls==40&&animaltown_network_profile_calls()==20);
    network_profile.status|=COUNTER_INVALID; /* A later lifetime failure cannot rewrite a frozen window. */
    assert(animaltown_network_profile_timing_valid());
}
static void normal_checks(void){
    uint32_t *out=read_snapshot();assert(out[0]==1&&out[1]==7&&out[2]==3&&out[12]==512);
    assert(out[13]==sizeof(tls_allocations)+sizeof(network_profile)+sizeof(frozen_network)&&out[14]==0&&out[15]==0);
    assert(!animaltown_network_profile_snapshot(NULL));snapshot.array.length=15;assert(!animaltown_network_profile_snapshot(&snapshot.array));
    /* Allocation before capture still belongs to the TLS lifetime and live set. */
    void *first=animaltown_tls_profile_malloc(100);assert(first&&errno==EDOM);
    animaltown_network_profile_window(1);out=read_snapshot();assert(out[3]==100&&out[4]==100&&out[5]==100);
    unsigned char *second=animaltown_tls_profile_calloc(5,40);assert(second&&errno==EDOM&&calloc_count==5&&calloc_bytes==40);
    for(unsigned i=0;i<200;i++)assert(second[i]==0);
    out=read_snapshot();assert(out[3]==300&&out[4]==300&&out[5]==300&&out[6]==2&&out[7]==2&&out[8]==2);
    animaltown_tls_profile_free(first);assert(errno==ERANGE);
    fail_allocation=1;assert(!animaltown_tls_profile_malloc(7)&&errno==ENOMEM);fail_allocation=0;
    void *zero=animaltown_tls_profile_calloc(0,20);assert(calloc_count==0&&calloc_bytes==20);
    if(zero)animaltown_tls_profile_free(zero);
    out=read_snapshot();assert(out[3]==200&&out[4]==300&&out[9]==1);
    animaltown_network_profile_window(0);uint32_t frozen[16];memcpy(frozen,read_snapshot(),sizeof frozen);
    assert((frozen[1]&64)!=0&&frozen[3]==200&&frozen[4]==300);
    animaltown_tls_profile_free(second);assert(memcmp(read_snapshot(),frozen,sizeof frozen)==0);
    animaltown_network_profile_window(1);out=read_snapshot();assert(out[3]==0&&out[4]==0&&out[5]==300&&out[6]==0&&out[7]==0&&out[8]>=2);
    animaltown_tls_profile_free(NULL);assert(errno==ERANGE&&allocation_calls==4&&free_calls==3u+(zero!=NULL));
}
static void overflow_checks(void){
    void *pointers[513];for(unsigned i=0;i<513;i++){pointers[i]=animaltown_tls_profile_malloc(1);assert(pointers[i]);}
    uint32_t *out=read_snapshot();assert(out[6]==512&&out[3]==512&&out[10]==1&&(out[1]&6)==0);
    for(unsigned i=0;i<513;i++)animaltown_tls_profile_free(pointers[i]);
    out=read_snapshot();assert(out[6]==0&&out[3]==0&&out[11]==1&&(out[1]&6)==0);
    animaltown_network_profile_window(1);assert((read_snapshot()[1]&6)==0);
}
static void clock_checks(void){
    animaltown_network_profile_window(1);reverse_clock=1;
    EXPECT(2,0,0,0,0,0,0,animaltown_profile_net_status());
    assert(!animaltown_network_profile_timing_valid()&&animaltown_network_profile_longest()==0);
    reverse_clock=0;animaltown_network_profile_window(1);
    assert(!animaltown_network_profile_timing_valid());
    network_profile.calls=UINT32_MAX;
    EXPECT(2,0,0,0,0,0,0,animaltown_profile_net_status());
    assert(animaltown_network_profile_calls()==UINT32_MAX&&!animaltown_network_profile_timing_valid());
}
int main(int argc,char **argv){
    assert(argc==2);
    if(!strcmp(argv[1],"normal"))normal_checks();
    else if(!strcmp(argv[1],"wrappers"))wrapper_checks();
    else if(!strcmp(argv[1],"overflow"))overflow_checks();
    else if(!strcmp(argv[1],"unknown-free")){
        void *pointer=malloc(12);assert(pointer);animaltown_tls_profile_free(pointer);
        uint32_t *out=read_snapshot();assert(out[11]==1&&(out[1]&6)==0&&errno==ERANGE);
    }else if(!strcmp(argv[1],"clock"))clock_checks();
    else if(!strcmp(argv[1],"calloc-overflow")){
        volatile size_t count=SIZE_MAX;void *pointer=animaltown_tls_profile_calloc(count,2);
        assert(!pointer&&errno==ENOMEM&&calloc_count==count&&calloc_bytes==2&&read_snapshot()[9]==1);
    }else assert(!"unknown scenario");
    printf("Network resource checks passed: %s\n",argv[1]);return 0;
}
