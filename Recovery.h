// Choose recovery envelopes from the full analysis, before rendering.
// A band-limited safety path prevents a hard mute when RNNoise rejects
// the end of a phrase. Avoid opening it for isolated impacts.
struct Recovery {
    double prior=0,lastHit=0,low=0;
    Biquad mid=Adaptive::band(1450,.52),edge=Adaptive::band(3700,.9);
    static double ramp(double x,double a,double b){return SpeechContext::ramp(x,a,b);}
    void plan(Frame*f,int n,bool all,double ref,double noise,const Timeline &timeline){
        int last=-500;
        for(int i=0;i<n;i++){
            Frame &a=f[i];
            if(a.prob>.66&&a.retained>.36)last=i;
            double tail=1-ramp(i-last,10,33);
            double rejected=1-ramp(a.retained,.02,.30);
            double vocal=ramp(a.brightness,-24,-14)*ramp(a.raw-ref,-28,-13);
            double safe=(1-ramp(a.crest,10,16))*(1-ramp(a.raw-ref,1,10));
            double bed=ramp(timeline.obs[i].floorDb-timeline.globalFloor,-9,0);
            double texture=timeline.obs[i].texture;
            double restraint=(1-.94*texture)*(1-ramp(a.raw-ref,-8,0)*(1-bed));
            // A wide dynamic range suggests isolated handling sounds rather
            // than a steady masker. Limit unvoiced fill in that case.
            double trust=fmax(ramp(noise,.41,.74),ramp(a.prob,.06,.5));
            a.recover=.19*tail*rejected*vocal*safe*restraint*trust;
            a.hit=ramp(a.crest,10,16)*ramp(a.brightness,-15,-6)*(1-ramp(a.retained,.28,.72));
            if(!all||a.retained>.55)continue;
            // Independent of the dominant pitch. Seek sustained harmonic
            // structure and changing levels, including off-mic voices.
            int voiced=0;double lo=0,hi=-140;
            for(int k=i-18;k<=i+18;k++)if(k>=0&&k<n){
                const Frame&v=f[k];
                voiced+=v.period>.67&&v.brightness>-27&&v.raw>ref-38&&v.crest<14;
                lo=fmin(lo,v.raw);hi=fmax(hi,v.raw);
            }
            double weak=ramp(voiced,5,13)*ramp(hi-lo,5,14)*ramp(a.brightness,-29,-19);
            a.recover=fmax(a.recover,.79*weak*safe*rejected*ramp(a.raw-ref,-43,-29));
        }
        // Protect onsets and taper frame-to-frame changes.
        double future=0;
        // Hold corroborated quiet speech through short unvoiced gaps.
        if(all){
            double hold=0;
            for(int i=0;i<n;i++){
                hold=fmax(f[i].recover,hold*.91);
                if(f[i].retained>.18||f[i].crest>13||f[i].brightness<-29||f[i].raw>ref-7)hold=0;
                f[i].recover=fmax(f[i].recover,hold);
            }
        }
        for(int i=n-1;i>=0;i--){
            future=fmax(f[i].recover,future*.82);
            f[i].recover=future*(1-f[i].hit);
        }
    }
    void apply(float*x,const float*raw,int len,const Frame&a,double pre,double normal){
        double next=prior+(a.recover-prior)*(a.recover>prior?.50:.24);
        double hit=fmax(double(a.hit),lastHit*.48);
        for(int j=0;j<len;j++){
            double t=(j+1.)/len,v=raw[j]*pre;
            double rescue=.74*mid.tick(v)+.26*edge.tick(v);
            low+=.145*(x[j]-low);
            double blend=prior+t*(next-prior);
            x[j]-=.86*(x[j]-low)*(lastHit+t*(hit-lastHit));
            x[j]+=blend*rescue*normal;
        }
        prior=next;lastHit=hit;
    }
};
