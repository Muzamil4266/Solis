// Solis native processor. Run in a private job directory with stereo float32 LE at 48 kHz.
#include <stdio.h>
#include <stdlib.h>
#include <math.h>
#include <string.h>
#ifdef _WIN32
#include <windows.h>
#define seek64 _fseeki64
#else
#include <dlfcn.h>
#define seek64 fseeko
#endif
void report(int);
#include "Playback.h"
#include "Stereo.h"
constexpr int N=480;
double db(double x){return 20*log10(fmax(1e-7,x));}
double amp(double x){return pow(10.,x/20);}
double bound(double x,double a,double b){return fmin(b,fmax(a,x));}
struct Meter{
    int bins[141]={},count=0;
    void add(double v){bins[int(bound(140+db(v)+.5,0,140))]++; count++;}
    int percentile(double q){
        int n=0;
        for(int i=0;i<=140;i++)if((n+=bins[i])>q*count)return i-140;
        return -140;
    }
};
struct Frame{float level,peak,prob;};
int fail(const char* s){fprintf(stderr,"%s\n",s);return 1;}
void report(int pct){static int last=-1;if(last!=pct){printf("%d\n",pct);fflush(stdout);last=pct;}}
int main(int argc,char**argv){
    if(argc==2&&!strcmp(argv[1],"--play"))return playFile(false);
    if(argc==2&&!strcmp(argv[1],"--check-wav"))return playFile(true);
    if(argc!=2||strcmp(argv[1],"--auto"))return fail("Open Start Solis.bat instead.");
    int spatial=prepareAudio();
    if(spatial<0)return fail("Cannot analyze recording. Check disk space.");
    report(25);
#ifdef _WIN32
    wchar_t path[32768];
    DWORD size=GetModuleFileNameW(nullptr,path,32768);
    if(!size||size>32750)return fail("Cannot locate Solis.");
    wcscpy(wcsrchr(path,L'\\')+1,L"rnnoise.dll");
    auto lib=LoadLibraryW(path);
    #define symbol(x) GetProcAddress(lib,x)
#else
    auto lib=dlopen("librnnoise.so",RTLD_NOW);
    #define symbol(x) dlsym(lib,x)
#endif
    if(!lib)return fail("Cannot load RNNoise. Check the DLL and Microsoft Visual C++ x64 runtime.");
    auto create=(void*(*)(void*))symbol("rnnoise_create");
    auto process=(float(*)(void*,float*,const float*))symbol("rnnoise_process_frame");
    auto destroy=(void(*)(void*))symbol("rnnoise_destroy");
    auto frameSize=(int(*)())symbol("rnnoise_get_frame_size");
    if(!create||!process||!destroy||!frameSize||frameSize()!=N)return fail("Incompatible RNNoise.");
    FILE *in=fopen("input.raw","r+b"),*stage=fopen("clean.raw","w+b");
    if(!in||!stage)return fail("Cannot access temporary files.");
    float x[N],y[N],dry[3][N]={};
    Meter input,voice;
    long long total=0;
    int count=0,n;
    double peak=0;
    while((n=fread(x,4,N,in))){
        double e=0;
        for(int j=0;j<n;j++){
            if(!isfinite(x[j]))return fail("Invalid audio samples.");
            peak=fmax(peak,fabs(x[j]));e+=x[j]*x[j];
        }
        input.add(sqrt(e/n));count++;total+=n;
        if(count>2700000)return fail("Please split recordings longer than 7.5 hours.");
    }
    if(!count||ferror(in))return fail("Empty or unreadable audio.");
    rewind(in);
    int level=input.percentile(.95);
    double pre=amp(bound(fmin(-20-level,-2-db(peak)),-40,40));
    Frame *frames=(Frame*)calloc(count,sizeof(Frame));
    auto state=create(nullptr);
    if(!frames||!state)return fail("Insufficient memory.");
    // Reverse high-pass reduces rumble and offsets phase lead in the neural frontend.
    // Use large blocks to keep disk seeking inexpensive on long recordings.
    constexpr int block=48000;
    float *buf=(float*)malloc(block*4);
    if(!buf)return fail("Insufficient memory.");
    // A small gap between quiet and loud frames suggests persistent noise.
    // Refine this estimate using neural attenuation in each frame below.
    double noise=bound((32-(level-input.percentile(.15)))/24.,0,1);
    double low=0,alpha=1-exp(-6.283185307*(35+noise*20)/48000);
    for(long long end=total;end>0;){
        report(26+int(4*(total-end)/total));
        int len=end>block?block:(int)end;
        end-=len;
        if(seek64(in,end*4,SEEK_SET)||fread(buf,4,len,in)!=(size_t)len)return fail("Read error.");
        for(int j=len-1;j>=0;--j){
            low+=alpha*(buf[j]-low);
            buf[j]-=low;
        }
        if(seek64(in,end*4,SEEK_SET)||fwrite(buf,4,len,in)!=(size_t)len)return fail("Scratch write failed.");
    }
    free(buf);
    if(fflush(in))return fail("Scratch flush failed.");
    rewind(in);
    double blend=.04;
    for(int i=0;i<count+2;i++){
        report(30+50*i/(count+2));
        memset(x,0,sizeof x);
        if(i<count && fread(x,4,N,in)!=(size_t)(i==count-1?total-(long long)i*N:N))return fail("Read error.");
        for(int j=0;j<N;j++){
            double v=x[j]*pre;
            dry[i%3][j]=v;x[j]=v*32768;
        }
        double prob=process(state,y,x);
        if(i<2)continue; // bundled model has two frames of latency
        int t=i-2;
        double wet=0,raw=0;
        for(int j=0;j<N;j++){
            double v=y[j]/32768.;
            wet+=v*v; raw+=dry[t%3][j]*dry[t%3][j];
        }
        double retained=bound(sqrt(wet/(raw+1e-16)),0,1);
        double desired=.006+.17*retained*retained*(1-.9*noise);
        blend+=(desired-blend)*.12;
        double e=0,p=0;
        for(int j=0;j<N;j++){
            double v=y[j]/32768.;
            v+=(dry[t%3][j]-v)*blend;
            if(!isfinite(v))return fail("Denoising failed.");
            y[j]=v;e+=v*v;p=fmax(p,fabs(v));
        }
        double rms=sqrt(e/N);
        frames[t]={(float)rms,(float)p,(float)prob};
        if(prob>.55&&rms>1e-5)voice.add(rms);
        if(fwrite(y,4,N,stage)!=N)return fail("Temporary disk full.");
    }
    destroy(state);fclose(in);
    if(fflush(stage))return fail("Temporary disk full.");
    rewind(stage);
    FILE *out=fopen("output.raw","wb");
    if(!out)return fail("Cannot write output.");
    bool confident=voice.count>=10;
    double reference=voice.percentile(.65);
    double makeup=confident?bound(-19-reference,-25,38-db(pre)):fmin(0.,-db(pre));
    double gate=1,lev=0,lim=1,prev=0,maxOut=0;
    for(int i=0;i<count;i++){
        report(80+14*i/count);
        if(fread(x,4,N,stage)!=N)return fail("Temporary read failed.");
        double speech=0,local=0,future=0;
        // Look ahead for quiet onsets and hold open across syllables.
        for(int j=i-20;j<=i+10;j++)if(j>=0&&j<count){
            speech=fmax(speech,frames[j].prob);
            local=fmax(local,frames[j].level);
            if(j>=i&&j<=i+2)future=fmax(future,frames[j].peak);
        }
        double floorDb=-8-24*noise;
        double target=confident?amp(floorDb*(1-bound((speech-.06)/.49,0,1))):1;
        gate+=(target-gate)*(target>gate?.55:.075);
        double correction=confident&&speech>.45?bound((reference+4-db(local))*.48,-9,7):0;
        lev+=(correction-lev)*(correction<lev?.2:.03);
        double gain=gate*amp(makeup+lev);
        double cap=fmin(1.,.88/(future*gain+1e-10));
        lim=fmin(cap,lim+.04*(cap-lim));
        gain*=lim;
        if(!i)prev=gain;
        n=i==count-1?int(total-(long long)i*N):N;
        for(int j=0;j<n;j++){
            double v=x[j]*(prev+(gain-prev)*(j+1)/N);
            x[j]=bound(v,-.89,.89);maxOut=fmax(maxOut,fabs(x[j]));
        }
        prev=gain;
        if(fwrite(x,4,n,out)!=(size_t)n)return fail("Output disk full.");
    }
    // Pick a 15 second comparison with high speech confidence.
    double sum=0,best=0;
    int start=0;
    for(int i=0;i<count;i++){
        sum+=frames[i].prob;
        if(i>=1500)sum-=frames[i-1500].prob;
        if(i>=1499&&sum>best){best=sum;start=i-1499;}
    }
    free(frames);fclose(stage);
    if(fclose(out))return fail("Output disk full.");
    printf("STATS %d %.1f %.1f %.1f %d %d %d %.3f\n",level,db(pre),makeup,db(maxOut),voice.count,start,spatial,noise);
}
