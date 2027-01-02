/* Extended from the pinned DolphinDotNet GPL-2.0-only block fixture. */
#include <assert.h>
#include <limits.h>
#include <stdbool.h>
#include <stdint.h>
#include <errno.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
static int no_memory,fail_create,allocations;
static void *memalign(size_t alignment,size_t bytes){
  if(no_memory)return NULL;
  void *p=aligned_alloc(alignment,bytes);assert(p);allocations++;return p;
}
static void release_page(void *p){if(p)allocations--;free(p);}
#define free release_page
typedef uint32_t u32;
typedef struct{int len,filenum;}card_file;
typedef struct{int comment_addr,banner_fmt,icon_fmt,icon_speed;u32 icon_addr;}card_stat;
#define CARD_ERROR_NOFILE -4
#define CARD_ERROR_IOERROR -5
#define CARD_BANNER_RGB 2
#define CARD_ICON_RGB 2
static void *workareas[2]={(void*)1,(void*)1};
static unsigned char disk[1026*8192];static int size,reads,writes,opened,closed,metadata;
static void identity(int slot){assert(slot==0||slot==1);}
static int card_errno(int rc){return rc<0?-EIO:0;}
static int CARD_GetSectorSize(int slot,u32 *n){(void)slot;*n=8192;return 0;}
static int CARD_Open(int slot,const char *name,card_file *f){assert(slot==0&&!strcmp(name,"AnimalTown"));if(!size)return CARD_ERROR_NOFILE;f->len=size;f->filenum=0;opened++;return 0;}
static int CARD_Create(int slot,const char *name,int bytes,card_file *f){(void)slot;(void)name;assert(!size&&bytes<=(int)sizeof disk);if(fail_create)return -EIO;size=bytes;memset(disk,0xff,size);f->len=size;f->filenum=0;opened++;return 0;}
static int CARD_Close(card_file *f){(void)f;closed++;return 0;}
static int CARD_Read(card_file *f,void *data,int bytes,int offset){assert(bytes==8192&&offset%8192==0&&offset+bytes<=size&&((uintptr_t)data&31)==0);memcpy(data,disk+offset,bytes);f->len=bytes;reads++;return 0;}
static int CARD_Write(card_file *f,const void *data,int bytes,int offset){assert(bytes==8192&&offset%8192==0&&offset+bytes<=size&&((uintptr_t)data&31)==0);memcpy(disk+offset,data,bytes);f->len=bytes;writes++;return 0;}
static int CARD_GetStatus(int slot,int index,card_stat *s){(void)slot;(void)index;memset(s,0xff,sizeof *s);return 0;}
static int CARD_SetStatus(int slot,int index,card_stat *s){(void)slot;(void)index;assert(s->comment_addr==32&&s->banner_fmt==2&&s->icon_fmt==2&&s->icon_addr==96);metadata++;return 0;}
#include "dnd_card_blocks.inc"
#include "../tools/native-card-read.c.inc"
#define DND_GAMECUBE_STORAGE
#define PATH_CAP 32
typedef char DndString;
typedef struct {int element_size,length,elements_are_references;unsigned char data[8192];} DndArray;
static void storage_barrier(void){}
static bool card_arguments(int device,DndString *name,char *out){
  if(device!=4||strcmp(name,"AnimalTown"))return false;
  strcpy(out,name);return true;
}
static bool save_header(int device,const char *name,uint32_t *length,uint32_t *offset){
  assert(device==4&&!strcmp(name,"AnimalTown"));
  *length=1669744;*offset=96;return true;
}
#include "dnd_card_blocks_bridge.inc"
int main(void){
  unsigned char header[16384]={0},block[8192]={0};
  assert(dnd_gc_card_blocks_io(4,"AnimalTown",0,0,0,NULL,0)==0);
  no_memory=1;
  assert(dnd_gc_card_blocks_io(4,"AnimalTown",3,16,123,header,sizeof header)==-ENOMEM);
  assert(!size&&!writes&&!opened&&!closed&&!allocations);
  no_memory=0;fail_create=1;
  assert(dnd_gc_card_blocks_io(4,"AnimalTown",3,16,123,header,sizeof header)==-EIO);
  assert(!size&&!writes&&!opened&&!closed&&!allocations);
  fail_create=0;
  assert(!dnd_gc_card_blocks_io(4,"AnimalTown",3,16,123,header,sizeof header));
  no_memory=1;
  assert(dnd_gc_card_blocks_io(4,"AnimalTown",2,0,123,block,sizeof block)==-ENOMEM);
  assert(opened==closed&&!allocations);
  no_memory=0;
  assert(metadata==1&&size==18*8192&&writes==18);
  assert(dnd_gc_card_blocks_io(4,"AnimalTown",0,0,0,NULL,0)==16);
  assert(dnd_gc_card_blocks_io(4,"AnimalTown",4,0,0,NULL,0)==123);
  memset(block,37,sizeof block);assert(!dnd_gc_card_blocks_io(4,"AnimalTown",2,15,123,block,sizeof block));
  memset(block,0,sizeof block);assert(!dnd_gc_card_blocks_io(4,"AnimalTown",1,15,123,block,sizeof block));assert(block[8191]==37);
  int before=writes;
  assert(dnd_gc_card_blocks_io(4,"AnimalTown",2,15,124,block,sizeof block)==-EINVAL);
  assert(dnd_gc_card_blocks_io(4,"AnimalTown",2,16,123,block,sizeof block)==-EINVAL);
  assert(dnd_gc_card_blocks_io(4,"AnimalTown",2,-1,123,block,sizeof block)==-EINVAL);
  assert(dnd_gc_card_blocks_io(4,"AnimalTown",2,1,123,block,1)==-EINVAL);
  assert(dnd_gc_card_blocks_io(4,"AnimalTown",3,16,123,header,sizeof header)==-EEXIST);
  assert(before==writes&&opened==closed);
  disk[16]^=1;assert(dnd_gc_card_blocks_io(4,"AnimalTown",2,0,123,block,sizeof block)==-EIO);assert(before==writes);
  size=0;writes=0;metadata=0;
  assert(dnd_gc_card_blocks_io(4,"AnimalTown",3,2049,7,header,sizeof header)==-EINVAL);
  assert(!dnd_gc_card_blocks_io(4,"AnimalTown",3,1024,456,header,sizeof header));
  assert(size==1026*8192&&metadata==1);
  assert(dnd_gc_card_blocks_io(4,"AnimalTown",0,0,0,NULL,0)==1024);
  memset(block,79,sizeof block);assert(!dnd_gc_card_blocks_io(4,"AnimalTown",2,1023,456,block,sizeof block));
  memset(block,0,sizeof block);assert(!dnd_gc_card_blocks_io(4,"AnimalTown",1,1023,456,block,sizeof block));assert(block[8191]==79);
  assert(dnd_gc_card_blocks_io(4,"AnimalTown",1,1024,456,block,sizeof block)==-EINVAL);
  DndArray page={1,8192,0,{0}};
  for(int i=0;i<1669744;i++)disk[96+i]=(unsigned char)(i*11+(i>>10));
  int end=1669744/8192*8192;
  assert(dnd_card_blocks_io(4,"AnimalTown",5,0,1669744,&page)==8192);
  assert(!memcmp(page.data,disk+96,8192));
  assert(dnd_card_blocks_io(4,"AnimalTown",5,end,1669744,&page)==1669744-end);
  assert(!memcmp(page.data,disk+96+end,1669744-end));
  assert(dnd_card_blocks_io(4,"AnimalTown",5,-1,1669744,&page)==-EINVAL);
  assert(dnd_card_blocks_io(4,"AnimalTown",5,0,1669743,&page)==-EINVAL);
  no_memory=1;
  assert(dnd_card_blocks_io(4,"AnimalTown",5,0,1669744,&page)==-ENOMEM);
  assert(!allocations&&opened==closed);
  puts("Card block adapter: aligned bounded I/O, physical file length, one artwork item, identity guard and refusal to replace existing files passed.");return 0;
}
