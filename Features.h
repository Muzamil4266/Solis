// 30 ms pitch confidence at 4 kHz. Test a range of lags so the decision
// depends on periodicity, not a fixed speaker pitch or spoken language.
struct Features {
    double history[120]={},prev=0;
    void analyze(Frame &f,const float *x,double retention){
        memmove(history,history+40,80*sizeof(double));
        double e=0,d=0,pk=0;
        for(int i=0;i<40;i++){
            double sum=0;
            for(int j=0;j<12;j++){
                double v=x[12*i+j];
                sum+=v;e+=v*v;d+=(v-prev)*(v-prev);prev=v;
                pk=fmax(pk,fabs(v));
            }
            history[80+i]=sum/12;
        }
        double best=0;
        for(int lag=10;lag<=55;lag++){
            double a=0,b=0,c=0;
            for(int k=55;k<120;k++){
                double u=history[k],v=history[k-lag];
                a+=u*u;b+=v*v;c+=u*v;
            }
            best=fmax(best,c/sqrt(a*b+1e-28));
        }
        f.period=best;f.retained=retention;
        f.brightness=db(sqrt(d/(e+1e-20)));
        f.raw=db(sqrt(e/N));f.crest=db(pk)-f.raw;
    }
};

struct Adaptive {
    double wind=0,breath=0,handling=0,clarity=0,ess=0;
    // Broad 2.5 kHz presence band and 6.8 kHz sibilance band.
    static Biquad band(double hz,double q){
        double w=6.283185307179586*hz/48000,alpha=sin(w)/(2*q),s=1/(1+alpha);
        return {alpha*s,0,-alpha*s,-2*cos(w)*s,(1-alpha)*s};
    }
    Biquad presence=band(2500,.76),sibilance=band(6800,1.25);
    static double ramp(double x,double lo,double hi){return bound((x-lo)/(hi-lo),0,1);}
    static double follow(double v,double target,double attack,double release){
        return v+(target-v)*(target>v?attack:release);
    }
    double analyze(Frame *f,int i,int count,double ref,double context){
        const Frame &a=f[i];
        double periodic=0,retained=0,bright=0,conf=0,nearby=0;
        int n=0;
        for(int k=i-2;k<=i+3;k++)if(k>=0&&k<count){
            periodic+=f[k].period;retained+=f[k].retained;
            bright+=f[k].brightness;conf+=f[k].prob;n++;
        }
        periodic/=n;retained/=n;bright/=n;conf/=n;
        for(int k=i-5;k<=i+5;k++)if(k>=0&&k<count&&abs(k-i)>=3)
            nearby=fmax(nearby,amp(f[k].raw));
        // Wind has a high low-band level, weak periodicity AND strong rejection
        // by the neural estimator. A low fundamental alone never triggers this.
        double gust=ramp(-bright,20,26)*ramp(a.raw-ref,-20,-7)
                   *ramp(.8-periodic,0,.23)*ramp(.76-retained,0,.39);
        wind=follow(wind,gust,.8,.30);
        double bump=ramp(a.raw-db(nearby),4,15)*ramp(.78-a.retained,0,.6)
                    *ramp(.82-a.period,0,.36)*ramp(a.crest,6,12);
        handling=follow(handling,bump,.9,.4);
        // Avoid muting sustained unvoiced consonants bordering voiced speech.
        double air=ramp(.28-conf,0,.23)*ramp(.62-periodic,0,.25)
                  *ramp(bright,-23,-13)*ramp(-bright,2,9)
                  *ramp(.8-context,0,.7)*ramp(a.raw-ref,-34,-18);
        breath=follow(breath,air,.14,.13);
        return -16*wind-8*handling-4*breath;
    }
    void tone(float *x,const Frame &a,double ref,double context){
        double present=ramp(context,.35,.9)*ramp(a.retained,.42,.9);
        double lift=present*ramp(-a.brightness,20,31)*ramp(db(a.level)-ref,-24,-8);
        double harsh=present*ramp(a.brightness,-6,1)*ramp(db(a.level)-ref,-18,-3);
        double next=follow(clarity,lift,.11,.13),de=follow(ess,harsh,.72,.16);
        for(int j=0;j<N;j++){
            double u=double(j+1)/N,v=x[j];
            x[j]=v+.115*(clarity+(next-clarity)*u)*presence.tick(v)
                  -.38*(ess+(de-ess)*u)*sibilance.tick(v);
        }
        clarity=next;ess=de;
    }
};
