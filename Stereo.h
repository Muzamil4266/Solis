// Optional center extraction. Pack mid and side into one complex FFT.
struct Bin {
    double r,i;
    Bin operator+(Bin z)const{return {r+z.r,i+z.i};}
    Bin operator-(Bin z)const{return {r-z.r,i-z.i};}
    Bin operator*(Bin z)const{return {r*z.r-i*z.i,r*z.i+i*z.r};}
    double power()const{return r*r+i*i;}
};
constexpr int W=2048,H=W/2;
void fft(Bin* a,bool inverse){
    for(int i=1,j=0;i<W;i++){
        int b=H;
        while(j&b){j^=b;b>>=1;}
        j^=b;
        if(i<j){Bin tmp=a[i];a[i]=a[j];a[j]=tmp;}
    }
    for(int len=2;len<=W;len*=2){
        double angle=(inverse?1:-1)*6.283185307179586/len;
        Bin step={cos(angle),sin(angle)};
        for(int i=0;i<W;i+=len){
            Bin w={1,0};
            for(int j=0;j<len/2;j++){
                Bin u=a[i+j],v=a[i+j+len/2]*w;
                a[i+j]=u+v;a[i+j+len/2]=u-v;w=w*step;
            }
        }
    }
}
bool center(long long samples){
    long long done=0;
    FILE *src=fopen("stereo.raw","rb"),*dst=fopen("input.raw","wb");
    if(!src||!dst)return false;
    float stereo[W*2]={},tail[H]={},out[H];
    double window[W],smooth[H+1]={},mask[H+1];
    Bin a[W];
    for(int j=0;j<W;j++)window[j]=sin(3.141592653589793*(j+.5)/W);
    int prev=0;
    for(;;){
        int n=(int)fread(stereo+W,8,H,src);
        if(ferror(src))return false;
        done+=n;report(14+int(10*done/samples));
        memset(stereo+W+2*n,0,(H-n)*8);
        for(int j=0;j<W;j++){
            double l=stereo[2*j],r=stereo[2*j+1];
            a[j]={(l+r)*.5*window[j],(l-r)*.5*window[j]};
        }
        fft(a,false);
        for(int j=0;j<=H;j++){
            Bin t=a[(W-j)%W];t.i=-t.i;
            double mid=(a[j]+t).power(),side=(a[j]-t).power();
            mask[j]=.08+.92*mid/(mid+5*side+1e-22);
        }
        for(int j=0;j<=H;j++){
            double g=(2*mask[j]+mask[j?j-1:0]+mask[j<H?j+1:H])*.25;
            smooth[j]+=(g-smooth[j])*(g>smooth[j]?.85:.55);
            Bin t=a[(W-j)%W];t.i=-t.i;
            Bin m=(a[j]+t)*Bin{.5*smooth[j],0};
            a[j]=m;a[(W-j)%W]={m.r,-m.i};
        }
        fft(a,true);
        for(int j=0;j<H;j++){
            out[j]=tail[j]+a[j].r*window[j]/W;
            tail[j]=a[j+H].r*window[j+H]/W;
        }
        if(fwrite(out,4,prev,dst)!=(size_t)prev)return false;
        if(!n)break;
        prev=n;
        memcpy(stereo,stereo+W,W*4);
    }
    fclose(src);
    return fclose(dst)==0;
}

// Estimate stereo width and common content before risking center extraction.
// Return 0 for a plain mix, 1 for center masking, 2 for opposite polarity.
int prepareAudio(bool single){
    FILE* src=fopen("stereo.raw","rb");
    if(!src)return -1;
    float x[8192],mono[4096];
    double l=0,r=0,c=0;int n;
    long long samples=0;
    while((n=fread(x,8,4096,src))){
        samples+=n;
        for(int j=0;j<n;j++){
            double a=x[2*j],b=x[2*j+1];
            l+=a*a;r+=b*b;c+=a*b;
        }
    }
    if(!samples||ferror(src)||!isfinite(l+r+c)){fclose(src);return -1;}
    double corr=c/sqrt(l*r+1e-40);
    bool balanced=fmin(l,r)>.65*fmax(l,r);
    if(single&&balanced&&corr>.48&&corr<.975){
        fclose(src);
        return center(samples)?1:-1;
    }
    rewind(src);
    FILE* dst=fopen("input.raw","wb");
    if(!dst){fclose(src);return -1;}
    bool flip=corr<-.7;
    long long done=0;
    while((n=fread(x,8,4096,src))){
        done+=n;report(14+int(10*done/samples));
        for(int j=0;j<n;j++)mono[j]=.5*(x[2*j]+(flip?-x[2*j+1]:x[2*j+1]));
        if(fwrite(mono,4,n,dst)!=(size_t)n)return -1;
    }
    bool ok=!ferror(src);
    fclose(src);
    if(fclose(dst)||!ok)return -1;
    return flip?2:0;
}
