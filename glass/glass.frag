#version 330 core
out vec4 color;
uniform vec2 size, cursor;
uniform float scale, night, strength;
uniform vec4 panel, first, second, theme, gear;
uniform vec4 hover;

// Each fold has a narrow lit lip and a broad shadow beneath it.
vec3 fold(vec3 under, float d, vec3 lip, vec3 body, float width, float blur) {
    float x=max(d,0.)/width;
    vec3 silk=mix(lip,body,1.-exp(-x*3.));
    silk+=.11*exp(-abs(d)*150.);
    return mix(under,silk,smoothstep(-blur,blur,d));
}
vec3 paper(vec2 point,float blur){
    vec2 p=(point-size*.5)/min(size.y,size.x*1.1);
    float x=p.x, y=p.y;
    float u=y+.49*x+.11*sin(4.*x+.8);
    vec3 c=mix(vec3(.32,.23,.91),vec3(1.,.57,.79),smoothstep(-.7,.45,x-y*.5));
    c+=vec3(.21,.24,.14)*exp(-6.*length(p-vec2(.23,-.24)));
    c=fold(c,u+.32-.32*x*x,vec3(1.,.88,.84),vec3(.94,.28,.66),.48,blur+.006);
    c=fold(c,u+.21+.21*x,vec3(1.,.63,.93),vec3(.42,.12,.87),.38,blur+.001);
    float arc=y+.62*x-.13*sin(4.5*x-1.);
    c=fold(c,arc+.04,vec3(.63,.91,1.),vec3(.06,.21,.9),.43,blur+.002);
    c=fold(c,arc-.065-.08*cos(6.*x),vec3(.31,.72,1.),vec3(.10,.09,.65),.37,blur+.001);
    float wave=y-.19+.23*sin(3.4*x+.4)+.18*x;
    c=fold(c,wave,vec3(.48,1.,1.),vec3(.03,.44,1.),.47,blur+.003);
    c=fold(c,wave-.15+.11*cos(x*5.),vec3(.21,.81,1.),vec3(.16,.12,.82),.45,blur+.001);
    c=fold(c,y-.5+.38*x+.15*sin(4.*x),vec3(.94,.69,1.),vec3(.41,.19,.91),.37,blur+.002);
    return c*mix(vec3(1.),vec3(.42,.46,.66),night);
}
float dist(vec2 p,vec4 box,float r){
    vec2 q=abs(p-box.xy)-box.zw+r;
    return length(max(q,0.))+min(max(q.x,q.y),0.)-r;
}
float highlight(vec2 source,vec2 p,vec2 center,vec2 n,float bevel,float rim){
    vec2 light=source-center+vec2(-110.,-180.);
    float shine=abs(dot(light,n))/max(length(light),.001);
    return .09*exp(-length(source-p)/110.)
         + bevel*(.23*shine+.42*pow(shine,6.))+.55*rim*shine;
}
vec3 lens(vec3 bg,vec2 p,vec4 b,float r,float focus,float kind){
    float d=dist(p,b,r);
    float drop=kind==0.?22.:5.;
    bg*=1.-.24*exp(-max(0.,dist(p-vec2(0.,drop),b,r))/(drop*1.4));
    if(d>1.)return bg;
    vec2 q=p-b.xy;
    vec2 n=normalize(q-clamp(q,r-b.zw,b.zw-r)+q*.0001+vec2(.00001));
    float bevel=exp(min(0.,d)/(kind==0.?10.:5.));
    vec2 v=p-n*bevel*strength*(kind==0.?43.:19.);
    vec3 glass=paper(v,.001+.066*(1.-bevel));
    if(kind==0.){
        float tint=.53+night*.06-.29*bevel;
        glass=mix(glass,vec3(.045,.035,.23),tint);
        glass+=vec3(.047,.054,.084)*(1.-night*.68)*(1.-q.y/b.w*.35);
    }else{
        glass=mix(glass,bg,.69-.48*bevel);
        glass+=.045+focus*.07;
        if(kind==1.)glass=mix(glass,vec3(.98,.99,1.),.89+focus*.08);
    }
    float rim=exp(-abs(d+1.)*1.5);
    // Keep the initial lighting and halve only the cursor-driven change.
    glass+=.21*rim-.09*bevel;
    glass+=mix(highlight(vec2(100.),p,b.xy,n,bevel,rim),
               highlight(cursor,p,b.xy,n,bevel,rim),.5);
    glass-=.13*exp(-abs(d+3.)*1.1);
    return mix(bg,glass,1.-smoothstep(-.65,.65,d));
}
void main(){
    vec2 p=vec2(gl_FragCoord.x,size.y*scale-gl_FragCoord.y)/scale;
    vec3 c=paper(p,.0006);
    c=lens(c,p,panel,45.,0.,0.);
    c=lens(c,p,first,first.w,hover.x,1.);
    c=lens(c,p,second,second.w,hover.y,2.);
    c=lens(c,p,theme,theme.w,hover.z,2.);
    c=lens(c,p,gear,gear.w,hover.w,2.);
    color=vec4(c,1.);
}
