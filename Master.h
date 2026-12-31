// Offline 48 kHz mono mastering. All analysis buffers scale in frames, not samples.
struct Biquad {
    double b0,b1,b2,a1,a2,z1=0,z2=0;
    double tick(double x){
        double y=b0*x+z1;
        z1=b1*x-a1*y+z2;
        z2=b2*x-a2*y;
        return y;
    }
};
struct Loudness {
    // BS.1770 K weighting at 48 kHz.
    Biquad shelf{1.53512485958697,-2.69169618940638,1.19839281085285,-1.69065929318241,.73248077421585};
    Biquad hp{1,-2,1,-1.99004745483398,.99007225036621};
    double ring[40]={},sum=0;
    int blocks=0,pos=0;
    double *energy;
    void add(const float *x,int n){
        double e=0;
        for(int i=0;i<n;i++){
            double y=hp.tick(shelf.tick(x[i]));
            e+=y*y;
        }
        sum+=e-ring[pos%40];ring[pos%40]=e;
        if(++pos>=40&&pos%10==0)energy[blocks++]=sum/(40*N);
    }
    double integrated(){
        if(!blocks)return -140;
        double threshold=pow(10.,(-70+.691)/10),mean=0;
        for(int pass=0;pass<2;pass++){
            int used=0;mean=0;
            for(int i=0;i<blocks;i++)if(energy[i]>=threshold){mean+=energy[i];used++;}
            if(!used)return -140;
            mean/=used;
            threshold=fmax(threshold,mean*.1);
        }
        return -.691+10*log10(mean);
    }
};
// 4x intersample estimate with three fractional phases of a windowed sinc.
// The adjacent-frame lookahead also covers the filter's eight-sample delay.
struct TruePeak {
    float taps[3][16]={},history[32]={};
    int pos=0;
    TruePeak(){
        const double pi=3.141592653589793;
        for(int phase=0;phase<3;phase++){
            double sum=0;
            for(int j=0;j<16;j++){
                double d=j-7-.25*(phase+1);
                double w=.42+.5*cos(pi*d/8)+.08*cos(pi*d/4);
                sum+=taps[phase][j]=w*sin(pi*d)/(pi*d);
            }
            for(float &v:taps[phase])v/=sum;
        }
    }
    double scan(const float *x,int n){
        double peak=0;
        for(int i=0;i<n;i++){
            history[pos]=history[pos+16]=x[i];pos=(pos+1)%16;
            peak=fmax(peak,fabs(x[i]));
            for(auto &phase:taps){
                float y=0;
                for(int j=0;j<16;j++)y+=phase[j]*history[pos+j];
                peak=fmax(peak,fabs(y));
            }
        }
        return peak;
    }
};
struct Master {
    // Inspect the provisional mix before applying the final gain. Only cap
    // isolated events separated from speech and lacking reliable periodicity.
    // The envelope includes lookahead and a gradual release across frames.
    void review(Frame *f,int count,const Timeline &timeline,double gainDb){
        double env=0;
        for(int i=0;i<count;i++){
            const Observation &a=timeline.obs[i];
            double risk=fmax(a.texture,fmax(a.impulse,1-SpeechContext::ramp(f[i].retained,.06,.44)));
            double away=1-SpeechContext::ramp(f[i].support,0,.45);
            double weight=risk*away*(1-a.pitchMatch)*(1-SpeechContext::ramp(f[i].period,.52,.80));
            double excess=bound(db(f[i].peak)+gainDb+65,0,16);
            double target=weight*excess;
            env=fmax(target,env*.89);
            f[i].cut=env;
        }
        env=0;
        for(int i=count-1;i>=0;i--){
            env=fmax(f[i].cut,env*.78);
            f[i].cut=env;
        }
    }
    double finalLU=-140,finalPeak=0;
    TruePeak detector;
    Loudness meter;
    double correction=0,measured=-140,highest=0;
    void measure(Frame &frame,const float *x,int n){
        meter.add(x,n);
        frame.peak=detector.scan(x,n);
    }
    bool finish(Frame* frames,int count,long long total,bool voice,double base,const Timeline &timeline,bool contextual,double goal=-16.){
        float x[N]={};
        frames[count-1].peak=fmax(frames[count-1].peak,detector.scan(x,16));
        measured=meter.integrated();
        if(voice&&measured>-70)correction=bound(goal-measured,-18,fmin(18,56-base));
        double gain=amp(correction),limit=amp(-1.35);
        if(contextual)review(frames,count,timeline,correction);
        // Re-render from the premaster, never from a previously limited result.
        for(int pass=0;pass<2;pass++){
            Loudness check;
            check.energy=meter.energy;
            TruePeak oversample;
            highest=finalPeak=0;
            // Backward attack then forward release. Hold below the local peak ceiling
            // on both ends of each interpolated gain ramp.
            double env=gain;
            for(int i=count-1;i>=0;i--){
                double pk=frames[i].peak;
                if(i+1<count)pk=fmax(pk,frames[i+1].peak);
                if(i+2<count)pk=fmax(pk,frames[i+2].peak);
                if(i>0)pk=fmax(pk,frames[i-1].peak);
                env=fmin(limit/(pk+1e-12),env+.45*(gain-env));
                frames[i].level=env;
            }
            FILE *src=fopen("mix.raw","rb"),*out=fopen("output.raw","wb");
            if(!src||!out)return false;
            double last=frames[0].level;
            for(int i=0;i<count;i++){
                report(87+pass*3+3*i/count);
                int n=i==count-1?int(total-(long long)i*N):N;
                if(fread(x,4,n,src)!=(size_t)n)return false;
                double g=fmin(frames[i].level,last+.075*(gain-last));
                double from=contextual?amp(-frames[i?i-1:0].cut):1;
                double to=contextual?amp(-frames[i].cut):1;
                for(int j=0;j<n;j++){
                    double t=double(j+1)/N;
                    x[j]*=(last+(g-last)*t)*(from+(to-from)*t);
                    highest=fmax(highest,fabs(x[j]));
                }
                check.add(x,n);
                finalPeak=fmax(finalPeak,oversample.scan(x,n));
                last=g;
                if(fwrite(x,4,n,out)!=(size_t)n)return false;
            }
            fclose(src);
            if(fclose(out))return false;
            memset(x,0,sizeof x);
            finalPeak=fmax(finalPeak,oversample.scan(x,16));
            finalLU=check.integrated();
            if(!isfinite(finalPeak)||!isfinite(finalLU))return false;
            if(pass==1)break;
            bool excess=finalPeak>amp(-1.1);
            double error=goal-finalLU;
            if(!excess&&(!voice||finalLU<=-70||fabs(error)<.35))break;
            if(excess)limit*=amp(-1.5)/finalPeak;
            else{
                double next=bound(correction+bound(error,-1.,1.),-18,fmin(18,56-base));
                if(fabs(next-correction)<.01)break;
                correction=next;gain=amp(correction);
            }
        }
        return finalPeak<=amp(-1.0);
    }
};
