// Optional, offline speech polishing of the cached clean master. No pitch
// shifting, phase replacement or sample-rate change. 48 kHz mono only.
struct VoiceProfile {
    enum {B=9};
    int edge[B+1]={0,4,7,16,30,54,94,197,384,H+1};
    Meter level,band[B],shape[B];
    double body=0,bass=0,presence=0,edgeCut=0,median=0;
    double ref[B]={},high[B]={};
    int used=0;
    double energy(Bin *bins,double *powers){
        double total=0;
        for(int i=0;i<B;i++){
            double e=0;
            for(int j=edge[i];j<edge[i+1];j++)e+=bins[j].power();
            powers[i]=sqrt(e)/H;
            total+=e;
        }
        return sqrt(total)/H;
    }
    void add(double rms,const double *values){
        if(rms<.0063)return;
        level.add(rms);used++;
        for(int i=0;i<B;i++){
            band[i].add(values[i]);
            shape[i].add(values[i]/rms);
        }
    }
    void finish(){
        median=level.percentile(.5);
        for(int i=0;i<B;i++){
            ref[i]=shape[i].percentile(.50);
            high[i]=band[i].percentile(.80);
        }
        // Lower mids and bass are considered independently. Avoid piling
        // warmth onto an already dark voice or amplifying a missing band.
        body=bound((-3-ref[2])*.39,0,2.3)*SpeechContext::ramp(ref[2],-32,-16);
        bass=-bound((ref[1]+7)*.34,0,1.7);
        presence=bound((-20-ref[5])*.10,0,1.25)*SpeechContext::ramp(ref[5],-43,-29);
        edgeCut=bound((ref[6]+25)*.13,0,2.2);
    }
};

struct DynamicEQ {
    double smoother[VoiceProfile::B]={},res[H+1]={};
    double power[H+2]={},persistent[9]={};
    // Overlapping soft transitions keep the gain curve continuous.
    void apply(Bin *a,const VoiceProfile &v,double rms,const double *energy){
        const double lvl=db(rms);
        double active=SpeechContext::ramp(lvl,fmax(-53.,v.median-37),fmax(-37.,v.median-18));
        double gain[VoiceProfile::B]={};
        gain[1]=v.bass;gain[2]=v.body;gain[5]=v.presence;
        // When the upper low-mids crowd the voice, give the lower
        // harmonics a little space without boosting the fundamental.
        gain[3]=-1.45*SpeechContext::ramp(v.ref[3],-13,-5);
        gain[4]=-.7*SpeechContext::ramp(v.ref[4],-23,-11);
        gain[6]=-v.edgeCut;
        for(int i=1;i<=7;i++){
            double b=db(energy[i]);
            double excess=fmax(0,b-v.high[i]);
            // Above the usual upper speech level, compress only that band.
            double ratio=i<4?.22:(i<6?.28:.35);
            double relative=b-lvl;
            double harsh=0;
            if(i==6)harsh=2.2*SpeechContext::ramp(relative,-18,-4);
            if(i==7)harsh=2.6*SpeechContext::ramp(relative,-17,-2);
            double target=bound(gain[i]-fmin(excess*ratio,1.9)-harsh,
                                i==7?-4.6:(i==6?-3.8:-2.3),2.4);
            // Ease off brief consonants and voices with little high-band energy.
            if(i>=6 && target<0){
                double evidence=SpeechContext::ramp(relative,v.ref[i]+1,v.ref[i]+10);
                persistent[i]+=(evidence-persistent[i])*.18;
                double brightness=SpeechContext::ramp(v.ref[i],-36,-17);
                target*=.25+.35*brightness+.40*persistent[i];
            }
            double speed=target<smoother[i]?(i>=6?.72:.42):.17;
            smoother[i]+=speed*(target-smoother[i]);
        }
        // Compare energy on narrow peaks with the broader spectral envelope.
        // A short memory favors repeating resonances over isolated consonants.
        power[0]=0;
        for(int j=0;j<=H;j++)power[j+1]=power[j]+a[j].power();
        int band=0;
        for(int j=0;j<=H;j++){
            while(band+1<VoiceProfile::B&&j>=v.edge[band+1])band++;
            int lo=v.edge[band],hi=v.edge[band+1];
            double t=(j-lo+.5)/(hi-lo);
            int other=t<.5?band-1:band+1;
            double g=smoother[band];
            if(other>=0&&other<VoiceProfile::B)
                g+=(smoother[other]-g)*SpeechContext::ramp(fabs(t-.5),.12,.88);
            if(j>=15&&j<=202){
                int radius=5+j/13, narrow=1+j/85;
                double center=(power[j+narrow+1]-power[j-narrow])/(2*narrow+1);
                double broad=(power[j+radius+1]-power[j-radius])/(2*radius+1);
                double contrast=10*log10((center+1e-18)/(broad+1e-18));
                double target=SpeechContext::ramp(contrast,3,6.5)*
                              SpeechContext::ramp(db(sqrt(center)/H),-56,-35);
                res[j]+=(target-res[j])*(target>res[j]?.43:.21);
                g-=res[j]*(j<48?1.45:1.65);
            }
            double scale=amp(active*bound(g,j>=197?-4.8:-3.95,2.4));
            a[j].r*=scale;a[j].i*=scale;
            if(j>0&&j<H)a[W-j]={a[j].r,-a[j].i};
        }
    }
};

static int polish(){
    FILE *src=fopen("voice.raw","rb");
    if(!src)return fail("No cached audio.");
    float x[N];
    long long total=0;int n=0;
    while((n=(int)fread(x,4,N,src)))total+=n;
    if(ferror(src)||!total||total>1296000000LL)return fail("Invalid cached length.");
    int count=int((total+N-1)/N);
    Master master;
    Frame *frames=(Frame*)calloc(count,sizeof(Frame));
    master.meter.energy=(double*)calloc(count/10+1,sizeof(double));
    if(!frames||!master.meter.energy)return fail("Not enough memory to smooth audio.");
    Loudness clean;clean.energy=master.meter.energy;
    rewind(src);
    while((n=(int)fread(x,4,N,src)))clean.add(x,n);
    if(ferror(src))return fail("Cannot measure cached voice.");
    double targetLU=clean.integrated();
    VoiceProfile profile;
    DynamicEQ eq;
    double window[W];
    for(int i=0;i<W;i++)window[i]=sin(3.141592653589793*(i+.5)/W);
    FILE *mix=fopen("mix.raw","w+b");
    if(!mix)return fail("Cannot write smoothing data.");
    for(int pass=0;pass<2;pass++){
        rewind(src);
        float buf[W]={},tail[H]={},out[H];
        int prev=0;long long done=0;
        for(;;){
            int len=(int)fread(buf+H,4,H,src);
            if(ferror(src))return fail("Cannot read cleaned recording.");
            memset(buf+H+len,0,(H-len)*4);
            done+=len;
            report(pass?37+int(40*done/total):5+int(31*done/total));
            Bin a[W];
            for(int j=0;j<W;j++)a[j]={buf[j]*window[j],0};
            fft(a,false);
            double values[VoiceProfile::B];
            double rms=profile.energy(a,values);
            if(!pass)profile.add(rms,values);
            else{
                eq.apply(a,profile,rms,values);
                fft(a,true);
                for(int j=0;j<H;j++){
                    out[j]=tail[j]+a[j].r*window[j]/W;
                    tail[j]=a[j+H].r*window[j+H]/W;
                }
                if(fwrite(out,4,prev,mix)!=(size_t)prev)return fail("Smoothing disk full.");
            }
            if(!len)break;
            prev=len;memcpy(buf,buf+H,H*4);
        }
        if(done!=total)return fail("Unexpected cached length.");
        if(!pass){
            profile.finish();
            if(profile.used<12||targetLU<=-70){
                puts("STATS 0");return 0;
            }
        }
    }
    fclose(src);
    if(fflush(mix))return fail("Cannot flush processed audio.");
    rewind(mix);
    for(int i=0;i<count;i++){
        report(78+8*i/count);
        int len=i==count-1?int(total-(long long)i*N):N;
        if(fread(x,4,len,mix)!=(size_t)len)return fail("Short smoothing read.");
        master.measure(frames[i],x,len);
    }
    fclose(mix);
    Timeline unused;
    if(!master.finish(frames,count,total,true,0,unused,false,targetLU))
        return fail("Smoothing output failed peak or disk checks.");
    free(frames);free(master.meter.energy);
    if(fabs(master.finalLU-targetLU)>1.0)return fail("Level mismatch. Clean audio retained.");
    printf("STATS %d %.2f %.2f %.2f %.2f %.2f %.2f %.2f\n",profile.used,targetLU,
        master.finalLU,db(master.finalPeak),profile.bass,profile.body,profile.presence,profile.edgeCut);
    return 0;
}
