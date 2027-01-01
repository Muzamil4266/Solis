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
struct Frame{float level,peak,prob,period,retained,brightness,raw,crest,support,cut,speakerCut,recover,hit;bool anchor;};
#include "Timeline.h"
#include "SpeechContext.h"
#include "Master.h"
#include "Features.h"
int fail(const char* s){fprintf(stderr,"%s\n",s);return 1;}
void report(int pct){static int last=-1;if(last!=pct){printf("%d\n",pct);fflush(stdout);last=pct;}}
#include "VoicePolish.h"
#include "Speaker.h"
#include "Recovery.h"
int main(int argc,char**argv){
    if(argc==2&&!strcmp(argv[1],"--smooth"))return polish();
    if(argc==2&&!strcmp(argv[1],"--play"))return playFile(false);
    if(argc==2&&!strcmp(argv[1],"--check-wav"))return playFile(true);
    bool single=argc==2&&!strcmp(argv[1],"--single");
    if(!single&&(argc!=2||strcmp(argv[1],"--multiple")))return fail("Open Start Solis.bat instead.");
    int spatial=prepareAudio(single);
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
    Timeline timeline;
    if(!timeline.scan(in,count,int(total-(long long)(count-1)*N),level))
        return fail("Cannot analyze the recording.");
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
        report(30+int(3*(total-end)/total));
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
    Features features;
    double blend=0;
    for(int i=0;i<count+2;i++){
        report(33+(single?24:42)*i/(count+2));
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
        // Prevent a loud transient from leaking through the dry path when
        // the denoiser has already removed it. Release the mix quickly.
        double desired=.17*retained*retained*(1-.9*noise)*SpeechContext::ramp(prob,.08,.72);
        const Observation &a=timeline.obs[t];
        double risk=fmax(a.impulse,a.texture*(1-retained));
        double masked=1-Timeline::ramp(a.level-a.floorDb,3,15);
        desired*=1-.94*fmax(risk,masked*(1-a.pitchMatch));
        blend+=(desired-blend)*(desired<blend?.75:.12);
        double mix=fmin(blend,.18*retained);
        double e=0,p=0;
        for(int j=0;j<N;j++){
            double v=y[j]/32768.;
            v+=(dry[t%3][j]-v)*mix;
            if(!isfinite(v))return fail("Denoising failed.");
            y[j]=v;e+=v*v;p=fmax(p,fabs(v));
        }
        double rms=sqrt(e/N);
        frames[t].level=rms;frames[t].peak=p;frames[t].prob=prob;
        features.analyze(frames[t],dry[t%3],retained);
        if(prob>.55&&rms>1e-5)voice.add(rms);
        if(fwrite(y,4,N,stage)!=N)return fail("Temporary disk full.");
    }
    destroy(state);rewind(in);
    if(fflush(stage))return fail("Temporary disk full.");
    rewind(stage);
#ifdef SOLIS_DIAGNOSTICS
    FILE *log=fopen("frames.bin","wb");
    fwrite(frames,sizeof(Frame),count,log);fclose(log);
#endif
    Master master;
    master.meter.energy=(double*)calloc(count/10+1,sizeof(double));
    if(!master.meter.energy)return fail("Insufficient memory.");
    FILE *out=fopen("mix.raw","wb");
    if(!out)return fail("Cannot write output.");
    bool confident=voice.count>=10 && (count<1000 || voice.count>=count/200);
    // Without reliable speech, a strongly modulated source may be whispered
    // or otherwise missed. Preserve the high-passed dry recording in this case.
    // Do not normalize unknown material to the speech target.
    bool preserve=!confident && (level-input.percentile(.35)>=10 || count<40);
    double reference=voice.percentile(.65);
    double makeup=confident?bound(-19-reference,-25,38-db(pre)):fmin(0.,-db(pre));
    // Allow up to 3 dB for low-level material (mono-to-stereo conversion loss).
    if(preserve)makeup=-db(pre)+bound(-26-level,0,3.01);
    SpeechContext context;
    SpeakerFocus speaker;
    if(single){
        report(57);
        if(!speaker.analyze(in,frames,count,pre))return fail("Speaker analysis failed. Check speaker.onnx, sherpa-onnx-c-api.dll and onnxruntime.dll.");
        rewind(in);
    }
    report(76);
    if(confident)context.analyze(frames,count,timeline);
    if(context.usable)timeline.refine(frames,count);
    Recovery recovery;
    if(confident)recovery.plan(frames,count,!single,reference,noise,timeline);
    Adaptive adaptive;
    double gate=1,lev=0,prev=0;
    for(int i=0;i<count;i++){
        report(77+10*i/count);
        if(fread(x,4,N,stage)!=N)return fail("Temporary read failed.");
        n=i==count-1?int(total-(long long)i*N):N;
        if(preserve){
            memset(x,0,sizeof x);
            if(fread(x,4,n,in)!=(size_t)n)return fail("Cannot read protected audio.");
            for(int j=0;j<n;j++)x[j]*=pre;
        }
        double speech=0,local=0;
        // Look ahead for quiet onsets and hold open across syllables.
        for(int j=i-20;j<=i+10;j++)if(j>=0&&j<count){
            speech=fmax(speech,frames[j].prob);
            local=fmax(local,frames[j].level);

        }
        double action=confident?adaptive.analyze(frames,i,count,reference,speech):0;
        if(confident)adaptive.tone(x,frames[i],reference,speech);
        double floorDb=-9-23*noise;
        // Extend the hold for quiet periodic syllables with partial model support.
        double soft=Adaptive::ramp(frames[i].period,.68,.9)*
                    Adaptive::ramp(frames[i].retained,.24,.78)*
                    Adaptive::ramp(frames[i].prob,.06,.32);
        speech=fmax(speech,.55*soft);
        double target=confident?amp(floorDb*(1-bound((speech-.06)/.49,0,1))):1;
        gate+=(target-gate)*(target>gate?.50:.060);
        double correction=confident&&speech>.45?bound((reference+4-db(local))*.55,-9,10):0;
        lev+=(correction-lev)*(correction<lev?.24:.043);
        double protect=context.attenuation(frames,i,count,db(pre)+makeup+6.);
        double support=context.usable?frames[i].support:1.;
        double gain=gate*amp(makeup+lev*support+action+protect);
        float original[N];
        if(confident){
            if(fread(original,4,n,in)!=(size_t)n)return fail("Cannot read speech recovery data.");
            gain*=amp(-frames[i].speakerCut);
        }
        if(!i)prev=gain;
        for(int j=0;j<n;j++){
            double v=x[j]*(prev+(gain-prev)*(j+1)/N);
            x[j]=v;
        }
        if(confident)recovery.apply(x,original,n,frames[i],pre,amp(makeup+fmin(lev,3.)-frames[i].speakerCut));
        if(context.usable)timeline.repair(x,i,count);
        master.measure(frames[i],x,n);
        prev=gain;
        if(fwrite(x,4,n,out)!=(size_t)n)return fail("Output disk full.");
    }
    // Pick a 15 second comparison with high speech confidence.
    double sum=0,best=0;
    int start=0;
    for(int i=0;i<count;i++){
        sum+=frames[i].prob*(frames[i].speakerCut>0?0:1)*(context.usable?frames[i].support:1);
        if(i>=1500)sum-=frames[i-1500].prob*(frames[i-1500].speakerCut>0?0:1)*(context.usable?frames[i-1500].support:1);
        if(i>=1499&&sum>best){best=sum;start=i-1499;}
    }
    fclose(in);remove("input.raw");
    fclose(stage);remove("clean.raw");
    if(fclose(out))return fail("Output disk full.");
    if(!master.finish(frames,count,total,confident,db(pre)+makeup,timeline,context.usable))return fail("Cannot master WAV. Check temporary disk space.");
    free(master.meter.energy);free(frames);remove("mix.raw");
    printf("STATS %d %.1f %.1f %.1f %d %d %d %.3f %.2f %.2f %d %.2f %.2f %d %d %.3f %d\n",level,db(pre),makeup,db(master.highest),confident?voice.count:0,start,spatial,noise,master.measured,master.correction,int(preserve),master.finalLU,db(master.finalPeak),timeline.impulses,speaker.size,speaker.share,speaker.changed);
}
