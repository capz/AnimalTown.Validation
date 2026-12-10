#define _POSIX_C_SOURCE 200809L
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <stdbool.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
#include <time.h>

typedef struct {int fd,access;} FileHandle;
static FileHandle owned_file={7,1};
static atomic_uint asset_io_busy;
static pthread_mutex_t gate=PTHREAD_MUTEX_INITIALIZER,io_lock=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t io_changed=PTHREAD_COND_INITIALIZER;
static _Thread_local int context=1,pending_error;
static _Thread_local bool holds_gate;
static int owner,critical_depth[2];
static bool running=true,begin_failure,file_open=true,mounted=true;
static int result_size=32,interrupts;
static atomic_int begins,ends,reads,fallbacks,barrier_waits,application_steps;
static atomic_bool blocked_read,read_entered,release_read,io_finished,cancelled,disposed,published,close_done,unmount_done,shutdown_waiting,shutdown_done;
static unsigned char *package;
static pthread_t loader;

static void enter(void){assert(!holds_gate);assert(!pthread_mutex_lock(&gate));holds_gate=true;owner=context;}
static void leave(void){assert(holds_gate);holds_gate=false;assert(!pthread_mutex_unlock(&gate));}
static uint64_t now_ms(void){struct timespec t;assert(!clock_gettime(CLOCK_MONOTONIC,&t));return (uint64_t)t.tv_sec*1000+(uint64_t)t.tv_nsec/1000000;}
static void until(atomic_bool *value){uint64_t end=now_ms()+5000;while(!atomic_load(value)){assert(now_ms()<end);struct timespec delay={0,1000000};nanosleep(&delay,NULL);}}
static void wait_external(void){
  assert(holds_gate);atomic_fetch_add(&barrier_waits,1);leave();
  struct timespec delay={0,1000000};nanosleep(&delay,NULL);enter();
}
static void (*dnd_async_wait_external)(void)=wait_external;
#include "native-model-io-barrier-fixture.inc"
#include "native-model-io-context-fixture.inc"
static int dnd_async_native_begin(void){
  assert(holds_gate&&context==1&&owner==1&&!critical_depth[1]&&atomic_load(&asset_io_busy));
  if(begin_failure){pending_error=EBUSY;return -1;}
  atomic_fetch_add(&begins,1);leave();return 1;
}
static void dnd_async_native_end(int saved){
  assert(saved==1&&!holds_gate);enter();atomic_fetch_add(&ends,1);
  errno=ERANGE; /* A reacquisition must not overwrite the saved I/O error. */
}
static FileHandle *handle(int token){assert(holds_gate);if(token==1&&file_open&&mounted)return &owned_file;pending_error=EBADF;return NULL;}
static void fail(int error,const char *message){assert(holds_gate&&!atomic_load(&asset_io_busy));assert(message);pending_error=error;}
static int dnd_fs_read_native(int token,void *data,int count){assert(holds_gate);(void)token;(void)data;(void)count;atomic_fetch_add(&fallbacks,1);return 123;}
static ssize_t aligned_read(int fd,void *data,size_t count){
  assert(!holds_gate&&atomic_load(&asset_io_busy)&&fd==7&&data);
  atomic_fetch_add(&reads,1);
  if(interrupts){interrupts--;errno=EINTR;return -1;}
  if(atomic_load(&blocked_read)){
    assert(data==package);atomic_store(&read_entered,true);
    assert(!pthread_mutex_lock(&io_lock));
    while(!atomic_load(&release_read)){
      struct timespec due;assert(!clock_gettime(CLOCK_REALTIME,&due));due.tv_sec+=5;
      assert(!pthread_cond_timedwait(&io_changed,&io_lock,&due));
    }
    assert(!pthread_mutex_unlock(&io_lock));assert(package&&!atomic_load(&disposed));
  }
  atomic_store(&io_finished,true);
  if(result_size<0){errno=EIO;return -1;}
  size_t got=(size_t)result_size<count?(size_t)result_size:count;
  memset(data,0x5a,got);return (ssize_t)got;
}
#include "native-model-io.inc"

static void *read_model(void *unused){
  (void)unused;context=1;enter();
  assert(animaltown_model_read_native(1,package,32)==32);
  /* SDK Step updates position/validates/publishes only after the helper returns. */
  assert(holds_gate&&!atomic_load(&asset_io_busy)&&atomic_load(&io_finished));
  if(atomic_load(&cancelled)){free(package);package=NULL;atomic_store(&disposed,true);}
  else atomic_store(&published,true);
  leave();return NULL;
}
static void *close_file(void *unused){
  (void)unused;context=0;enter();storage_barrier();
  assert(atomic_load(&io_finished));file_open=false;atomic_store(&close_done,true);leave();return NULL;
}
static void *unmount_file(void *unused){
  (void)unused;context=0;enter();storage_barrier();
  assert(atomic_load(&io_finished));
  /* As in production, an open handle prevents unmount after the barrier. */
  assert(file_open);pending_error=EBUSY;atomic_store(&unmount_done,true);leave();return NULL;
}
static void *shutdown_model(void *unused){
  (void)unused;context=0;enter();atomic_store(&cancelled,true);leave();
  atomic_store(&shutdown_waiting,true);
  /* Runtime stop releases the gate before joining its service executor. */
  assert(!pthread_join(loader,NULL));enter();storage_barrier();
  assert(atomic_load(&disposed)&&atomic_load(&io_finished));file_open=false;
  atomic_store(&shutdown_done,true);leave();return NULL;
}
static void concurrency(int mode){
  package=malloc(32);assert(package);file_open=mounted=true;result_size=32;
  atomic_store(&blocked_read,true);atomic_store(&read_entered,false);atomic_store(&release_read,false);
  atomic_store(&io_finished,false);atomic_store(&cancelled,false);atomic_store(&disposed,false);atomic_store(&published,false);
  atomic_store(&close_done,false);atomic_store(&unmount_done,false);atomic_store(&shutdown_waiting,false);atomic_store(&shutdown_done,false);
  assert(!pthread_create(&loader,NULL,read_model,NULL));until(&read_entered);
  context=0;
  /* This succeeds while the service thread is still blocked inside native I/O. */
  assert(!pthread_mutex_trylock(&gate));holds_gate=true;owner=context;
  assert(atomic_load(&asset_io_busy)&&!atomic_load(&io_finished)&&package);
  atomic_fetch_add(&application_steps,1);if(mode==2)atomic_store(&cancelled,true);leave();
  pthread_t other;int before=atomic_load(&barrier_waits);
  if(mode==0||mode==1){
    assert(!pthread_create(&other,NULL,mode==0?close_file:unmount_file,NULL));
    uint64_t end=now_ms()+5000;while(atomic_load(&barrier_waits)==before){assert(now_ms()<end);struct timespec delay={0,1000000};nanosleep(&delay,NULL);}
    assert(!atomic_load(&close_done)&&!atomic_load(&unmount_done));
  }else if(mode==3){assert(!pthread_create(&other,NULL,shutdown_model,NULL));until(&shutdown_waiting);assert(!atomic_load(&shutdown_done));}
  assert(!atomic_load(&disposed));
  assert(!pthread_mutex_lock(&io_lock));atomic_store(&release_read,true);assert(!pthread_cond_broadcast(&io_changed));assert(!pthread_mutex_unlock(&io_lock));
  if(mode!=3)assert(!pthread_join(loader,NULL));
  if(mode==0||mode==1||mode==3)assert(!pthread_join(other,NULL));
  assert(!atomic_load(&asset_io_busy)&&atomic_load(&begins)==atomic_load(&ends));
  if(mode>=2)assert(atomic_load(&disposed)&&!package&&!atomic_load(&published));
  else{assert(atomic_load(&published)&&package);free(package);package=NULL;}
  if(mode==0||mode==3)assert(!file_open);else assert(file_open&&mounted);
  atomic_store(&blocked_read,false);
}
int main(void){
  unsigned char data[32];context=1;enter();
  int before=atomic_load(&begins);
  context=owner=0;assert(animaltown_model_read_native(1,data,32)==123);context=owner=1;
  running=false;assert(animaltown_model_read_native(1,data,32)==123);running=true;
  critical_depth[1]=1;assert(animaltown_model_read_native(1,data,32)==123);critical_depth[1]=0;
  assert(atomic_load(&fallbacks)==3&&atomic_load(&begins)==before);
  pending_error=0;assert(animaltown_model_read_native(999,data,32)==-1&&pending_error==EBADF);
  pending_error=0;assert(animaltown_model_read_native(1,NULL,32)==-1&&pending_error==EINVAL);
  pending_error=0;assert(animaltown_model_read_native(1,data,-1)==-1&&pending_error==EINVAL);
  owned_file.access=2;pending_error=0;assert(animaltown_model_read_native(1,data,32)==-1&&pending_error==EINVAL);owned_file.access=1;
  begin_failure=true;pending_error=0;before=atomic_load(&reads);assert(animaltown_model_read_native(1,data,32)==-1&&pending_error==EBUSY);
  assert(holds_gate&&!atomic_load(&asset_io_busy)&&atomic_load(&reads)==before);begin_failure=false;
  result_size=17;interrupts=1;before=atomic_load(&reads);assert(animaltown_model_read_native(1,data,32)==17&&atomic_load(&reads)==before+2);
  for(int i=0;i<17;i++)assert(data[i]==0x5a);
  result_size=0;assert(animaltown_model_read_native(1,data,32)==0&&holds_gate);
  result_size=-1;pending_error=0;assert(animaltown_model_read_native(1,data,32)==-1&&pending_error==EIO);
  assert(holds_gate&&!atomic_load(&asset_io_busy)&&atomic_load(&begins)==atomic_load(&ends));leave();
  for(int mode=0;mode<4;mode++)concurrency(mode);
  assert(atomic_load(&application_steps)==4);
  puts("DNMD native I/O: application progress during blocked read, exact bytes/short/EINTR/EOF/error, gate reacquisition, close/unmount barriers and cancellation/shutdown drainage passed");
  return 0;
}
