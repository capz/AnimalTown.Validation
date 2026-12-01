#define _POSIX_C_SOURCE 200809L
#include "native-network-profile.h"
#include "dnd_network.h"
#include "dnd_timing.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

/* Host lifecycle proof for the production SDK and actual pinned mbedTLS.
 * This does not substitute for GameCube allocation sizes or transport timing. */
void dnd_exception_throw(DndExceptionKind kind,const char *message){
    (void)kind;fprintf(stderr,"Unexpected native exception: %s\n",message);abort();
}
static DndArray *array(unsigned count,unsigned size){
    DndArray *result=calloc(1,sizeof(*result)+(size_t)count*size);assert(result);
    result->length=count;result->element_size=size;return result;
}
static void wait_once(int64_t deadline){
    assert(dnd_timing_now()<deadline);struct timespec pause={0,1000000};nanosleep(&pause,NULL);
}
int main(int argc,char **argv){
    assert(argc==3);FILE *file=fopen(argv[1],"rb");assert(file);
    assert(fseek(file,0,SEEK_END)==0);long length=ftell(file);assert(length>0&&length<262144);rewind(file);
    DndArray *roots=array((unsigned)length,1);assert(fread(roots->data,1,(size_t)length,file)==(size_t)length);fclose(file);
    DndArray *seed=array(64,1);file=fopen("/dev/urandom","rb");assert(file&&fread(seed->data,1,64,file)==64);fclose(file);
    DndArray *stats=array(16,4);uint32_t *words=(uint32_t*)stats->data;
    animaltown_network_profile_window(1);
    assert(animaltown_profile_net_tls_configure(roots,seed,(int64_t)time(NULL))==0);
    assert(animaltown_network_profile_snapshot(stats)&&words[3]>0&&(words[1]&7)==7&&words[2]==3);
    uint32_t configured=words[3];
    assert(animaltown_profile_net_start(0,0,0,0)==0);
    int token=animaltown_profile_net_open(1);assert(token>0);
    int r=animaltown_profile_net_connect(token,0x7f000001,atoi(argv[2]));assert(r==0||r==DND_NET_WAIT);
    int64_t deadline=dnd_timing_now()+10000000;
    while((r=animaltown_profile_net_connected(token))==DND_NET_WAIT)wait_once(deadline);
    assert(r==0);
    const char name[]="localhost";DndString *hostname=calloc(1,sizeof(*hostname)+9*sizeof(uint16_t));assert(hostname);hostname->length=9;
    for(unsigned i=0;i<9;i++)hostname->chars[i]=(uint16_t)name[i];
    assert(animaltown_profile_net_tls_start(token,hostname)==0);
    while((r=animaltown_profile_net_tls_handshake(token))==DND_NET_WAIT)wait_once(deadline);
    if(r)fprintf(stderr,"TLS handshake failed: %d / %d\n",r,dnd_net_tls_error());
    assert(r==0);
    assert(animaltown_network_profile_snapshot(stats));
    assert(words[3]>configured&&words[4]>=words[3]&&words[5]>=words[4]&&words[6]>0&&words[9]==0&&words[10]==0&&words[11]==0);
    DndArray *data=array(8,1);memcpy(data->data,"ping",4);int sent=0;
    while(sent<4){r=animaltown_profile_net_write(token,data,sent,4-sent,0,0);if(r==DND_NET_WAIT)wait_once(deadline);else{assert(r>0);sent+=r;}}
    int received=0;while(received<4){r=animaltown_profile_net_read(token,data,received,4-received,NULL);if(r==DND_NET_WAIT)wait_once(deadline);else{assert(r>0);received+=r;}}
    assert(memcmp(data->data,"pong",4)==0);
    animaltown_network_profile_window(0);assert(animaltown_network_profile_snapshot(stats));
    uint32_t frozen[16];memcpy(frozen,words,sizeof frozen);assert((words[1]&71)==71);
    uint32_t longest=animaltown_network_profile_longest(),calls=animaltown_network_profile_calls();
    assert(longest>0&&calls>6&&animaltown_network_profile_timing_valid());
    assert(animaltown_profile_net_close(token)==0&&animaltown_profile_net_tls_reset()==0);
    assert(animaltown_network_profile_snapshot(stats)&&memcmp(words,frozen,sizeof frozen)==0);
    assert(animaltown_network_profile_longest()==longest&&animaltown_network_profile_calls()==calls);
    animaltown_network_profile_window(1);assert(animaltown_network_profile_snapshot(stats));
    assert(words[3]==0&&words[6]==0&&words[4]==0&&words[5]>0&&words[9]==0&&words[10]==0&&words[11]==0&&(words[1]&7)==7);
    assert(animaltown_profile_net_stop()==0);
    printf("Host TLS configure/handshake/close/reset requested-byte accounting passed; peak=%u bytes; native timing is host-only\n",frozen[4]);
    free(data);free(hostname);free(stats);free(seed);free(roots);return 0;
}
