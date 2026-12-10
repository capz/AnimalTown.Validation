#include "model.c"
#include <assert.h>
#include <dirent.h>
#include <stdio.h>

static bool frame_active;
bool dnd_device_active(void){return frame_active;}
void dnd_fs_close(int token){(void)token;}
static unsigned char *read_file(const char *path,unsigned *length){
    FILE *f=fopen(path,"rb");assert(f&&!fseek(f,0,SEEK_END));long n=ftell(f);assert(n>=32&&n<=3*1024*1024&&!fseek(f,0,SEEK_SET));
    unsigned char *p=malloc((size_t)n);assert(p&&fread(p,1,(size_t)n,f)==(size_t)n&&!fclose(f));*length=(unsigned)n;return p;
}
static DndArray *array(unsigned bytes,unsigned element){DndArray *a=calloc(1,sizeof(*a)+bytes);assert(a);a->element_size=element;a->length=bytes/element;return a;}
static void drain(int token,int cancel){
    for(unsigned step=0;step<1000000;step++){
        int result=dnd_model_residency_step(token,8192,32,cancel);
        if(result==1||result==-3)return;
        assert(result==0||result==2);(void)dnd_aram_service_broker();
    }
    assert(!"model residency failed to terminate");
}
int main(int argc,char **argv){
    assert(argc==2&&dnd_aram_initialize(0));DIR *dir=opendir(argv[1]);assert(dir);
    DndArray *info=array(16,4);unsigned tested=0,pages=0;struct dirent *entry;
    while((entry=readdir(dir))){
        if(!strstr(entry->d_name,"-tex128.dndmodel"))continue;
        char path[1024],stem[512];snprintf(path,sizeof path,"%s/%s",argv[1],entry->d_name);
        unsigned length;unsigned char *package=read_file(path,&length);
        if(dnd_model_u32(package+112)!=0x41544d32u){free(package);continue;}
        assert(texture_cache_bytes==0);int token=dnd_model_begin_data(package,length,3*1024*1024);assert(token);
        DndModel *m=dnd_model_find(token,false);unsigned base_bytes=m->bytes,coarse_cache=texture_cache_bytes;
        assert(m->town_textures&&animaltown_model_texture_state(token,1e30f,info)==-1);
        snprintf(stem,sizeof stem,"%s",entry->d_name);*strrchr(stem,'.')=0;char *lod=strstr(stem,"-lod1-tex128");if(lod)memmove(lod,lod+5,strlen(lod+5)+1);
        for(unsigned i=0;i<m->textures;i++)if(m->town_textures->mask&(1u<<i)){
            DndTexture *base=&m->texture[i];assert(base->levels==1&&base->width<=64&&base->height<=64);
            assert(animaltown_model_texture(m,i)==base);
            assert(animaltown_model_texture_state(token,m->town_textures->detail[i].density*.5f,info)==-1&&texture_cache_bytes==coarse_cache);
            assert(animaltown_model_texture_state(token,1e30f,info)==(int)i);
            int admitted=((int*)info->data)[0],charge=((int*)info->data)[2];
            unsigned expected=(unsigned)((int*)info->data)[3];
            snprintf(path,sizeof path,"%s/%s-mip%u.bin",argv[1],stem,i);unsigned bytes;unsigned char *source=read_file(path,&bytes);
            assert(bytes==expected&&bytes<=65568&&(unsigned)admitted>=bytes*2);
            DndArray *page=array(bytes,1);memcpy(page->data,source,bytes);free(source);
            page->data[bytes-1]^=1;assert(animaltown_model_texture_apply(token,(int)i,page)==-1&&m->bytes==base_bytes);page->data[bytes-1]^=1;
            m->budget=m->bytes;assert(animaltown_model_texture_apply(token,(int)i,page)==-2&&m->bytes==base_bytes);m->budget=3*1024*1024;
            frame_active=true;assert(animaltown_model_texture_apply(token,(int)i,page)==-1);frame_active=false;
            assert(animaltown_model_texture_apply(token,(int)i,page)==1);
            DndTexture *fine=animaltown_model_texture(m,i);assert(fine!=base&&fine->width==base->width*2&&fine->height==base->height*2&&fine->levels==2);
            assert(base->levels==1&&m->bytes==base_bytes+(unsigned)charge&&!memcmp(package,m->package,length));
            assert(animaltown_model_texture_state(token,1e30f,info)==-1&&((int*)info->data)[1]==charge);
            int shared=dnd_model_begin_data(package,length,3*1024*1024);assert(shared);
            DndModel *other=dnd_model_find(shared,false);
            assert((other->skins||other->clips?animaltown_model_retain(shared):animaltown_building_retain(shared))==1);
            (void)animaltown_model_texture(other,i);unsigned sharing=texture_cache_bytes;
            assert(animaltown_model_texture_apply(shared,(int)i,page)==1&&texture_cache_bytes==sharing);
            assert(animaltown_model_texture(other,i)->data==fine->data);
            assert(animaltown_model_texture_state(token,0,info)==-1&&((int*)info->data)[1]==0&&m->bytes==base_bytes&&texture_cache_bytes==sharing);
            assert(!dnd_model_dispose(shared)&&texture_cache_bytes==coarse_cache);
            m->town_textures->drawn=1u<<i;assert(animaltown_model_texture_apply(token,(int)i,page)==1);free(page);pages++;
            /* The actual sliced ARAM path must discard detail and restore a
             * canonical coarse image, with no inherited draw/upgrade demand. */
            int instance=dnd_model_instance(token,512*1024);assert(instance);
            int aram=dnd_aram_allocate((int)length);assert(aram);
            assert(!dnd_model_residency_begin(token,aram,0));drain(token,0);assert(!m->ready&&texture_cache_bytes==0);
            assert(!dnd_model_residency_begin(token,aram,1));drain(token,1);assert(!m->ready&&texture_cache_bytes==0);
            assert(!dnd_model_residency_begin(token,aram,1));drain(token,0);assert(m->ready&&m->texture[i].levels==1&&texture_cache_bytes==coarse_cache);
            assert(animaltown_model_texture_state(token,1e30f,info)==-1&&m->town_textures->drawn==0);
            assert(!dnd_model_instance_dispose(instance)&&!dnd_aram_dispose(aram));
            base_bytes=m->bytes;
        }
        assert(!dnd_model_dispose(token)&&texture_cache_bytes==0&&dnd_model_live_handles()==0);free(package);tested++;
    }
    closedir(dir);free(info);assert(tested>=22&&pages>=22&&dnd_aram_stat(4)==0);
    printf("Model texture reloads: %u real packages, %u mip chains; first coarse draw, distant skips, exact upgrades, bounded failures and canceled ARAM restores passed\n",tested,pages);
    return 0;
}
