/* Original per-texel raster, kept independent of the block classification and
 * border shortcut so every cutout/relief texel remains a byte-level contract. */
static void snow_block_reference(uint8_t *dest,const SuSnowField *field,const uint8_t *tiles,const uint8_t *levels,int bx,int bz){
    for(int side=0;side<2;side++){
        int cx=bx*2+side;
        SuSnowJoins joins=su_snow_joins(field,tiles,levels,cx,bz);
        for(int z=0;z<4;z++)for(int x=0;x<4;x++){
            uint8_t depth=su_snow_depth(field,cx*4+x,bz*4+z);
            uint8_t border=su_snow_border_depth(tiles,levels,cx,bz,x,z);
            if(depth<border)depth=border;
            int outer_x=x==0||x==3,outer_z=z==0||z==3;
            uint8_t horizontal=joins.horizontal[x>=2][outer_z],vertical=joins.vertical[z>=2][outer_x];
            if(depth<horizontal)depth=horizontal;
            if(depth<vertical)depth=vertical;
            uint8_t corner=joins.corners[z>=2][x>=2];
            if(outer_x&&outer_z&&depth<corner)depth=corner;
            dest[z*8+side*4+x]=depth;
        }
    }
}
static void snow_block_compare(const SuSnowField *field,const uint8_t *tiles,const uint8_t *levels,int bx,int bz){
    uint8_t expected[34],actual[34];memset(expected,0xa5,sizeof(expected));memset(actual,0xa5,sizeof(actual));
    snow_block_reference(expected+1,field,tiles,levels,bx,bz);
    su_snow_block(actual+1,field,tiles,levels,bx,bz);
    CHECK(!memcmp(expected,actual,sizeof(actual)));
    CHECK(actual[0]==0xa5&&actual[33]==0xa5);
    for(int i=1;i<=32;i++)CHECK((expected[i]>=191)==(actual[i]>=191));
}
static uint32_t snow_block_random(uint32_t *seed){*seed=*seed*1664525u+1013904223u;return *seed;}
static void snow_block_equivalence_checks(void){
    uint8_t *packed=calloc(SU_SNOW_PACKED,1),*tiles=calloc(SU_WORLD_WIDTH*SU_SNOW_HEIGHT,1);
    uint8_t *levels=malloc(SU_WORLD_WIDTH*SU_SNOW_HEIGHT),*visual=calloc(SU_SNOW_VISUAL_BYTES,1);
    CHECK(packed&&tiles&&levels&&visual);
    memset(levels,64,SU_WORLD_WIDTH*SU_SNOW_HEIGHT);
    SuSnowField field={packed,NULL,0};
    CHECK(!su_snow_block_has_wear(&field,20,40));
    /* Every local border-neighbor arrangement, including nonreceiver cells,
     * both terrace bits and the clear-patch sentinel. No stamp may be needed. */
    for(int pattern=0;pattern<4096;pattern++){
        for(int dz=0;dz<3;dz++)for(int dx=0;dx<4;dx++){
            int at=(39+dz)*SU_WORLD_WIDTH+39+dx;
            levels[at]=(pattern&(1<<(dz*4+dx)))?255:(uint8_t)(64+(pattern&1));
        }
        snow_block_compare(&field,tiles,levels,20,40);
    }
    memset(levels,64,SU_WORLD_WIDTH*SU_SNOW_HEIGHT);
    /* Each of the twelve supported cells independently carries every stored
     * stage: none may be omitted by the block's empty-neighborhood shortcut. */
    for(int dz=-1;dz<=1;dz++)for(int dx=-1;dx<=2;dx++)for(int wear=1;wear<=15;wear++){
        int cell=(40+dz)*SU_WORLD_WIDTH+40+dx,shift=(cell%2)*4;
        packed[cell/2]=(uint8_t)(wear<<shift);
        CHECK(su_snow_block_has_wear(&field,20,40));
        snow_block_compare(&field,tiles,levels,20,40);packed[cell/2]=0;
    }
    /* Preview focus and fractional recovery can differ from canonical wear in
     * either direction; classify the exact effective field, not packed bytes. */
    field.visual=visual;field.origin=20*SU_WORLD_WIDTH+20;
    for(int wear=1;wear<=240;wear++){
        visual[20*SU_SNOW_VISUAL_SIDE+20]=(uint8_t)wear;
        CHECK(su_snow_block_has_wear(&field,20,40));
        snow_block_compare(&field,tiles,levels,20,40);
    }
    memset(visual,0,SU_SNOW_VISUAL_BYTES);packed[40*SU_SNOW_BLOCKS+20]=0xff;
    CHECK(!su_snow_block_has_wear(&field,20,40));snow_block_compare(&field,tiles,levels,20,40);
    packed[40*SU_SNOW_BLOCKS+20]=0;
    /* Random neighborhoods cover cutouts, joins, solid/uncovered tiles and
     * visual-window edges. Integer values include every recovery fraction. */
    uint32_t seed=0x5a07bc19u;
    for(int trial=0;trial<1024;trial++){
        for(int dz=-1;dz<=1;dz++)for(int dx=-1;dx<=2;dx++){
            int x=40+dx,z=40+dz,cell=z*SU_WORLD_WIDTH+x,shift=(cell%2)*4;
            int value=(int)snow_block_random(&seed);
            packed[cell/2]=(uint8_t)((packed[cell/2]&~(15<<shift))|(((unsigned)value>>8&15)<<shift));
            tiles[cell]=(uint8_t)((unsigned)value%5==0);
            levels[cell]=(uint8_t[]){64,65,255,0,2}[((unsigned)value>>12)%5];
            visual[(z-20)*SU_SNOW_VISUAL_SIDE+x-20]=(uint8_t)(snow_block_random(&seed)%241);
        }
        field.visual=trial&1?visual:NULL;
        field.origin=(trial&2?20:41)*SU_WORLD_WIDTH+(trial&4?20:41);
        snow_block_compare(&field,tiles,levels,20,40);
    }
    field.visual=NULL;memset(packed,0,SU_SNOW_PACKED);memset(tiles,0,SU_WORLD_WIDTH*SU_SNOW_HEIGHT);
    memset(levels,64,SU_WORLD_WIDTH*SU_SNOW_HEIGHT);
    /* Northern/southern town bounds and the southern padded strip row retain
     * their original clipping and exact 255/127 filtering values. */
    for(int bz=0;bz<=SU_SNOW_HEIGHT;bz++)for(int bx=0;bx<SU_SNOW_BLOCKS;bx++)
        snow_block_compare(&field,tiles,levels,bx,bz);
    free(packed);free(tiles);free(levels);free(visual);
    puts("Snow blocks: exact empty/border shortcut, all stamp stages, visual recovery, joins, cutouts and stream bounds passed");
}
