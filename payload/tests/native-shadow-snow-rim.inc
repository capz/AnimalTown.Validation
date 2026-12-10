/* Independent angular oracle, including translated/scaled archive geometry. */
static float snow_rim_u(const float uv[3][4],float y,float z){
    return (uv[0][1]*y+uv[0][2]*z+uv[0][3])/(uv[2][1]*y+uv[2][2]*z+uv[2][3]);
}
static float snow_rim_sample(float u){
    float x=fmaxf(0,fminf(31,u*32-.5f));int a=(int)x,b=a<31?a+1:a;
    return animaltown_snow_rim_pixels[a/8*32+a%8]*(1-(x-a))+animaltown_snow_rim_pixels[b/8*32+b%8]*(x-a);
}
static void native_snow_rim_checks(void){
    const int radius_mm=53051;
    const float radius=radius_mm*.001f,snow=.2f;
    float world[16]={1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1};
    for(int eye=5400;eye<=7400;eye+=1000)for(int step=0;step<128;step++){
        int focus_mm=step*937+125;float focus=focus_mm*.001f;
        su_snow_rim_view(&test_snow_rim,focus_mm,eye,radius_mm,7200,200,2000,100);
        assert(test_snow_rim.active);
        float angle=-focus/radius,c=cosf(angle),s=sinf(angle),scale=(radius+snow)/radius;
        world[5]=world[10]=c*scale;world[6]=s*scale;world[9]=-s*scale;
        world[13]=radius*(c-1)+c*snow;world[14]=focus+radius*s+s*snow;
        float uv[3][4];su_snow_rim_matrix(&test_snow_rim,world,uv);
        float original[3][4],original_scale=(31.f/64)/SU_SNOW_RIM_MAX_TAN;
        for(int column=0;column<4;column++){
            float y=world[column*4+1],z=world[column*4+2];
            if(column==3){y+=test_snow_rim.radius;z-=test_snow_rim.focus;}
            original[0][column]=y*.5f+z*original_scale;original[1][column]=y*.5f;original[2][column]=y;
        }
        assert(!memcmp(uv,original,sizeof uv)); /* Default remains bit-identical. */
        for(int terrace=0;terrace<=2;terrace+=2){
            float previous=-1;
            for(int degrees=0;degrees<=45;degrees++){
                float pitch=degrees*3.14159265359f/180,light=0;
                for(int sign=-1;sign<=1;sign+=2){
                    float logical=focus/radius+sign*pitch;
                    float u=snow_rim_u(uv,(radius+terrace)*cosf(logical)-radius,(radius+terrace)*sinf(logical));
                    float expected=.5f+sign*tanf(pitch)*(31.f/64)/tanf(3.14159265359f/6);
                    assert(fabsf(u-expected)<.0001f);
                    float value=snow_rim_sample(u);
                    if(sign<0)light=value;else assert(fabsf(value-light)<.01f);
                }
                assert(light+.01f>=previous);previous=light;
                if(degrees==0)assert(light<.01f);
                if(degrees>=30)assert(light>254.9f);
            }
        }
        assert(su_snow_rim_page(&test_snow_rim,focus+8,0));
        assert(su_snow_rim_page(&test_snow_rim,focus-32,0));
        assert(su_snow_rim_page(&test_snow_rim,focus+8,1));
    }
    /* Verify tiled lookup continuity and a white endpoint with a darker body. */
    int previous=256;
    for(int x=0;x<32;x++){
        int value=animaltown_snow_rim_pixels[x/8*32+x%8];
        if(x<16){assert(value<=previous);previous=value;}
        assert(value==animaltown_snow_rim_pixels[(31-x)/8*32+(31-x)%8]);
        for(int y=1;y<4;y++)assert(animaltown_snow_rim_pixels[x/8*32+y*8+x%8]==value);
    }
    assert(animaltown_snow_rim_pixels[0]==255&&previous==0&&snow_rim_sample(.5f)==0);
    float identity[16]={1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1};
    float previous_reach=1000,previous_at_ten=-1;
    for(int spread=0;spread<=500;spread+=25){
        su_snow_rim_view(&test_snow_rim,64000,5400,radius_mm,7200,200,2000,spread);
        assert(test_snow_rim.active&&test_snow_rim.body==SU_SNOW_BODY&&test_snow_rim.gain==255-SU_SNOW_BODY);
        assert(su_snow_rim_page(&test_snow_rim,64,0)==(spread>0));
        float uv[3][4];su_snow_rim_matrix(&test_snow_rim,identity,uv);
        for(int height=0;height<=6;height+=2)for(int degrees=0;degrees<=75;degrees++){
            float angle=degrees*3.14159265359f/180;
            float y=(radius+height)*cosf(angle)-radius,z=(radius+height)*sinf(angle);
            float positive=snow_rim_u(uv,y,64+z),negative=snow_rim_u(uv,y,64-z);
            float expected=.5f+tanf(angle)*(31.f/64)/tanf(3.14159265359f/6)*(spread/100.f);
            assert(fabsf(positive-expected)<.0001f&&fabsf(negative-(1-expected))<.0001f);
            assert(fabsf(snow_rim_sample(positive)-snow_rim_sample(negative))<.01f);
            if(!spread)assert(snow_rim_sample(positive)==0);
            if(degrees==10&&height==0){
                float value=snow_rim_sample(positive);assert(value+.01f>=previous_at_ten);previous_at_ten=value;
            }
        }
        if(spread){
            float angle=atanf(tanf(3.14159265359f/6)/(spread/100.f));
            float reach=radius*angle;
            assert(reach<previous_reach);previous_reach=reach;
            float u=snow_rim_u(uv,radius*cosf(angle)-radius,64+radius*sinf(angle));
            assert(snow_rim_sample(u)>254.9f);
        }
    }
    su_snow_rim_view(&test_snow_rim,64000,5400,radius_mm,7200,200,2000,100);
    DndDrawMaterial material={0};
    const DndDrawVertex near[]={{0,32,254},{1,32,254},{0,33,254}};
    const DndDrawVertex far[]={{0,20,254},{1,20,254},{0,21,254}};
    for(int mode=4;mode<=7;mode++){
        if(mode==6)continue;
        shadow_test_mode=mode;
        for(int depth=0;depth<=1;depth++)for(int paths=0;paths<=1;paths++){
            snow_test_ready=depth;path_test_ready=paths;unsigned bindings=0;
            reset_shadow_recording();town_shadow_ground(near,NULL,3,NULL,&material,world,&bindings);
            int stages=alpha_command_count,loads=texture_loads;
            assert(texgens==8);stages--;loads--;
            bindings=0;reset_shadow_recording();town_shadow_ground(far,NULL,3,NULL,&material,world,&bindings);
            assert(alpha_command_count==stages+1&&texture_loads==loads+1&&texgens==8);
            assert(tev_orders[0].coord==GX_TEXCOORD7&&tev_orders[0].map==GX_TEXMAP5);
            assert(color_commands[0].input[1]==GX_CC_TEXC&&color_commands[0].input[3]==GX_CC_C1&&konst_colors[2].r==255);
            assert(tev_colors[GX_TEVREG1].r==SU_SNOW_BODY&&konst_colors[0].r==255-SU_SNOW_BODY);
            if(mode!=7){
                path_test_alpha=0;assert(footer_alpha_for_raster(0,0,0,254)==254);
                if(depth)assert(footer_alpha_for_raster(0,0,255,254)==0);
                if(paths){path_test_alpha=17;assert(footer_alpha_for_raster(0,0,0,254)==0);}
            }
        }
    }
    test_snow_rim.gain=0;shadow_test_mode=7;
    unsigned off_bindings=0;reset_shadow_recording();town_shadow_ground(far,NULL,3,NULL,&material,world,&off_bindings);
    assert(texgens<8&&konst_colors[2].r==SU_SNOW_BODY&&alpha_command_count==4);
    test_snow_rim.body=128;
    reset_shadow_recording();town_shadow_ground(far,NULL,3,NULL,&material,world,&off_bindings);assert(konst_colors[2].r==128);
    test_snow_rim.gain=127;test_snow_rim.spread=0;
    reset_shadow_recording();town_shadow_ground(far,NULL,3,NULL,&material,world,&off_bindings);
    assert(texgens<8&&konst_colors[2].r==128&&alpha_command_count==4);
    test_snow_rim.spread=1;
    test_snow_rim.body=SU_SNOW_BODY;test_snow_rim.gain=255-SU_SNOW_BODY;
    /* Other receiver scopes do not pay for snow even while the view is active. */
    for(int mode=0;mode<=3;mode++){
        shadow_test_mode=mode;unsigned bindings=0;reset_shadow_recording();
        town_shadow_ground(far,NULL,3,NULL,&material,world,&bindings);assert(texgens<8);
    }
    su_snow_rim_view(&test_snow_rim,0,0,0,0,0,0,100);assert(!test_snow_rim.active);
    snow_test_ready=path_test_ready=path_test_alpha=0;shadow_test_mode=3;
    puts("Snow angle GX: player-relative monotonic/symmetric lighting, height/camera independence, 128-byte lookup, strength bypass and unchanged cutouts passed");
}
