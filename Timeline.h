// Raw 10 ms timeline. Pass one does not modify the input. The surrounding
// four seconds and a file-wide profile are available even at the first sample.
struct Observation {
    float level,high,period,floorDb,texture,impulse,pitchMatch;
    int lag,peakAt;
};
struct Timeline {
    Observation *obs=nullptr;
    int modeLag=0,impulses=0;
    double globalFloor=-100;
    double history[120]={},prev=0;
    static double ramp(double x,double a,double b){
        double t=bound((x-a)/(b-a),0,1);return t*t*(3-2*t);
    }
    void observe(Observation &a,float *x,int n){
        double e=0,d=0,peak=0;
        memmove(history,history+40,80*sizeof(double));
        for(int j=0;j<40;j++){
            double sum=0;
            for(int k=12*j;k<12*j+12&&k<n;k++){
                double u=x[k];
                if(fabs(u)>peak){peak=fabs(u);a.peakAt=k;}
                sum+=u;e+=u*u;d+=(u-prev)*(u-prev);prev=u;
            }
            history[80+j]=sum/12;
        }
        a.level=db(sqrt(e/n));a.high=db(sqrt(d/n));a.impulse=db(peak)-a.level;
        double best=0;
        for(int lag=10;lag<=55;lag++){
            double u=0,v=0,c=0;
            for(int j=55;j<120;j++){
                double l=history[j],r=history[j-lag];
                u+=l*l;v+=r*r;c+=l*r;
            }
            double score=c/sqrt(u*v+1e-28);
            if(score>best){a.lag=lag;best=score;}
        }
        a.period=best;
    }
    bool scan(FILE *in,int count,int tail,double level){
        obs=(Observation*)calloc(count,sizeof(Observation));
        if(!obs)return false;
        int votes[56]={},num=0;
        Meter quiet,treble;
        float x[N];
        for(int i=0;i<count;i++){
            report(26+4*i/count);
            int n=i==count-1?tail:N;
            if(fread(x,4,n,in)!=(size_t)n)return false;
            Observation &a=obs[i];observe(a,x,n);
            if(a.period>.78&&a.level>level-28&&a.high<a.level-12){
                votes[a.lag]++;num++;
            }else if(a.period<.62&&a.level>-105){
                quiet.add(amp(a.level));treble.add(amp(a.high));
            }
        }
        int best=0;
        for(int lag=11;lag<55;lag++){
            int w=votes[lag-1]+votes[lag]+votes[lag+1];
            if(w>best){best=w;modeLag=lag;}
        }
        // Pitch is positive evidence only. Do not reject other voices by pitch.
        if(num<30||best<num*.16)modeLag=0;
        globalFloor=quiet.count>=15?fmin(level-10,quiet.percentile(.22)):level-40;
        double hf=treble.count>=15?treble.percentile(.25):level-52;
        // Recompute local percentiles every 250 ms and interpolate their influence.
        double floorDb=globalFloor,highFloor=hf;
        for(int i=0;i<count;i+=25){
            Meter lo,hi;
            for(int j=i-200;j<=i+200;j++)if(j>=0&&j<count){
                const Observation &a=obs[j];
                if(a.level>-105&&a.period<.62){lo.add(amp(a.level));hi.add(amp(a.high));}
            }
            double l=lo.count>=20?bound(lo.percentile(.20),globalFloor-10,globalFloor+10):globalFloor;
            double h=hi.count>=20?bound(hi.percentile(.20),hf-10,hf+10):hf;
            for(int j=i;j<i+25&&j<count;j++){
                Observation &a=obs[j];
                floorDb+=.08*(l-floorDb); highFloor+=.08*(h-highFloor);
                a.floorDb=floorDb;
                a.pitchMatch=modeLag&&abs(a.lag-modeLag)<=modeLag*.22?ramp(a.period,.70,.92):0;
                a.texture=ramp(a.high-highFloor,9,24)*ramp(a.high-a.level,-21,-10)*(1-ramp(a.period,.38,.70));
            }
        }
        for(int i=0;i<count;i++){
            Observation &a=obs[i];
            double neighbors=-140;
            for(int j=i-3;j<=i+3;j++)if(j>=0&&j<count&&j!=i)
                neighbors=fmax(neighbors,obs[j].high);
            a.impulse=ramp(a.impulse,10,16)*ramp(a.high-neighbors,3,14)*
                      ramp(a.level-a.floorDb,8,18)*(1-ramp(a.period,.4,.76));
        }
        rewind(in);
        return true;
    }
    void refine(Frame *f,int count){
        for(int i=0;i<count;i++){
            Observation &a=obs[i];
            double rejected=1-ramp(f[i].retained,.06,.48);
            a.impulse*=rejected;
            if(a.impulse>.4)impulses++;
            // Protect consonants adjoining periodic sounds. Demand persistent
            // broadband energy for rubs instead of reacting to a single hiss.
            double rub=0;
            for(int j=i-5;j<=i+5;j++)if(j>=0&&j<count)
                rub+=obs[j].texture*(1-ramp(f[j].retained,.08,.43));
            double weight=ramp(rub,2,6)*rejected*a.texture;
            f[i].cut=fmax(f[i].cut,weight*(13-9*f[i].prob));
        }
    }
    void repair(float *x,int i,int count){
        // A short raised-cosine-like dip at a corroborated impact, also across
        // frame boundaries. Never mute a complete frame to fix a single click.
        for(int t=i-1;t<=i+1;t++)if(t>=0&&t<count&&obs[t].impulse>.02){
            int at=(t-i)*N+obs[t].peakAt;
            double depth=1-amp(-14*obs[t].impulse);
            for(int j=0;j<N;j++)x[j]*=1-depth*(1-ramp(abs(j-at),30,210));
        }
    }
    ~Timeline(){free(obs);}
};
