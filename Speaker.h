// Session-local CAM++ descriptors. No files of voice features or identity labels.
#include "sherpa-c-api.h"
struct SpeakerFocus {
    static constexpr int D=192;
    struct Part {int a,b,weight,begin,end;float v[D];};
    Part *p=nullptr;
    float *audio=nullptr;
    int size=0,changed=0,total=0;
    double share=0;
    ~SpeakerFocus(){free(p);free(audio);}
    static double dot(const float*a,const float*b){
        double r=0;for(int k=0;k<D;k++)r+=a[k]*b[k];return r;
    }
    static bool unit(float*v){
        double norm=sqrt(dot(v,v));
        if(!isfinite(norm)||norm<1e-8)return false;
        for(int k=0;k<D;k++)v[k]/=norm;
        return true;
    }
    static bool active(const Frame &a){
        return a.level>1e-5&&a.prob>.48&&a.retained>.16;
    }
    void segment(Frame*f,int n){
        for(int i=0;i<n;){
            if(!active(f[i])){i++;continue;}
            int a=i,b=i+1;
            while(i<n&&i-b<28){
                if(active(f[i])){b=i+1;total++;}
                i++;
            }
            int pieces=(b-a+269)/270;
            for(int j=0;j<pieces;j++){
                int l=a+(b-a)*j/pieces,r=a+(b-a)*(j+1)/pieces,w=0;
                for(int k=l;k<r;k++)w+=active(f[k]);
                if(w<55||r-l<74)continue;
                Part &u=p[size++];u.a=l;u.b=r;u.weight=w;u.begin=a;u.end=b;
            }
        }
    }
    bool analyze(FILE*in,Frame*f,int n,double pre){
        p=(Part*)calloc(n/70+2,sizeof(Part));
        audio=(float*)malloc(270*N*sizeof(float));
        if(!p||!audio)return false;
        segment(f,n);
        if(!size)return true;
#ifdef _WIN32
        wchar_t path[32768];
        DWORD len=GetModuleFileNameW(nullptr,path,32768);
        if(!len||len>32730)return false;
        wcscpy(wcsrchr(path,L'\\')+1,L"sherpa-onnx-c-api.dll");
        auto lib=LoadLibraryExW(path,nullptr,LOAD_WITH_ALTERED_SEARCH_PATH);
        #define FIND_FN(x) GetProcAddress(lib,x)
#else
        auto lib=dlopen("libsherpa-onnx-c-api.so",RTLD_NOW);
        #define FIND_FN(x) dlsym(lib,x)
#endif
        if(!lib)return false;
#define API(fn) auto fn=reinterpret_cast<decltype(&::fn)>(FIND_FN(#fn));if(!fn)return false
        API(SherpaOnnxCreateSpeakerEmbeddingExtractor);
        API(SherpaOnnxDestroySpeakerEmbeddingExtractor);
        API(SherpaOnnxSpeakerEmbeddingExtractorDim);
        API(SherpaOnnxSpeakerEmbeddingExtractorCreateStream);
        API(SherpaOnnxOnlineStreamAcceptWaveform);
        API(SherpaOnnxOnlineStreamInputFinished);
        API(SherpaOnnxSpeakerEmbeddingExtractorIsReady);
        API(SherpaOnnxSpeakerEmbeddingExtractorComputeEmbedding);
        API(SherpaOnnxSpeakerEmbeddingExtractorDestroyEmbedding);
        API(SherpaOnnxDestroyOnlineStream);
#undef API
#undef FIND_FN
        SherpaOnnxSpeakerEmbeddingExtractorConfig cfg{};
        cfg.model="speaker.onnx";cfg.provider="cpu";cfg.num_threads=1;
        auto net=SherpaOnnxCreateSpeakerEmbeddingExtractor(&cfg);
        if(!net)return false;
        bool ok=SherpaOnnxSpeakerEmbeddingExtractorDim(net)==D;
        auto extract=[&](Part &u)->bool{
            int len=(u.b-u.a)*N;
            if(seek64(in,1LL*u.a*N*4,SEEK_SET)){return false;}
            size_t got=fread(audio,4,len,in);
            if(ferror(in)||got+N<=(size_t)len){return false;}
            for(size_t j=0;j<got;j++)audio[j]*=pre;
            auto s=SherpaOnnxSpeakerEmbeddingExtractorCreateStream(net);
            if(!s){return false;}
            SherpaOnnxOnlineStreamAcceptWaveform(s,48000,audio,(int)got);
            SherpaOnnxOnlineStreamInputFinished(s);
            auto v=SherpaOnnxSpeakerEmbeddingExtractorIsReady(net,s)?
                SherpaOnnxSpeakerEmbeddingExtractorComputeEmbedding(net,s):nullptr;
            if(v){
                memcpy(u.v,v,sizeof u.v);
                ok=unit(u.v);
                SherpaOnnxSpeakerEmbeddingExtractorDestroyEmbedding(v);
            }else ok=false;
            SherpaOnnxDestroyOnlineStream(s);
            return ok;
        };
        for(int i=0;i<size&&ok;i++){
            report(57+18*i/size);
            ok=extract(p[i]);
        }
        if(ok)decide(f,n,extract);
        SherpaOnnxDestroySpeakerEmbeddingExtractor(net);
        if(!ok)return false;

        return true;
    }
    template<class Extract> void decide(Frame*f,int n,Extract &extract){
        // Bounded candidate count. Every comparison is weighted by voiced time.
        int seed=0,best=0,tries=size<48?size:48;
        for(int j=0;j<tries;j++){
            int a=(2*j+1)*size/(2*tries),votes=0;
            for(int k=0;k<size;k++)if(dot(p[k].v,p[a].v)>.42)votes+=p[k].weight;
            if(votes>best){best=votes;seed=a;}
        }
        float mean[D]={};
        for(int i=0;i<size;i++)if(dot(p[i].v,p[seed].v)>.42)
            for(int j=0;j<D;j++)mean[j]+=p[i].weight*p[i].v[j];
        if(!unit(mean))return;
        double cohesion=0;
        int votes=0,regions[6]={},matches=0;
        for(int i=0;i<size;i++){
            Part &u=p[i];double score=dot(mean,u.v);
#ifdef SOLIS_DIAGNOSTICS
            fprintf(stderr,"%.2f-%.2f %.3f %.3f\n",u.a*.01,u.b*.01,score,dot(u.v,p[seed].v));
#endif
            if(score>.48){
                votes+=u.weight;matches++;cohesion+=score*u.weight;
                regions[(u.a+u.b)*3/n]=1;
            }
        }
        share=double(votes)/total;
        int spread=0;for(int v:regions)spread+=v;
        if(share<.70||votes<650||matches<3||spread<3)return;
        double threshold=bound(cohesion/votes-.44,.22,.41);
        // Only isolated, consistently different turns. Mixed or uncertain
        // segments never trigger a cut within continuous narration.
        for(int i=0;i<size;){
            int a=p[i].begin,b=p[i].end,j=i;
            bool other=b-a<=650;
            while(j<size&&p[j].begin==a){
                if(dot(p[j].v,mean)>threshold||dot(p[j].v,p[seed].v)>threshold||
                   dot(p[j].v,p[i].v)<.40)other=false;
                j++;
            }
            if(other&&p[i].a==a&&p[j-1].b==b){
                // A turn can contain the narrator at one end even if another
                // voice dominates its average. Check overlapping subwindows.
                for(int l=a;b-a>90;l+=50){
                    Part probe{};probe.a=(l+90>=b?b-90:l);probe.b=probe.a+90;
                    if(!extract(probe)){other=false;break;}
                    double leadScore=dot(probe.v,mean),same=dot(probe.v,p[i].v);
#ifdef SOLIS_DIAGNOSTICS
                    fprintf(stderr,"probe %d %.3f %.3f\n",probe.a,leadScore,same);
#endif
                    if(leadScore>.50||same<.55){other=false;break;}
                    if(probe.b==b)break;
                }
                if(!other){i=j;continue;}
                changed++;
                for(int k=a-12;k<b+12;k++)if(k>=0&&k<n)
                    f[k].speakerCut=22*SpeechContext::ramp(fmin(k-a,b-1-k),-12,-2);
            }
            i=j;
        }
    }
};
