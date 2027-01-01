// Offline speech context at 10 ms per frame. A short-lived neural detection
// alone should not give an isolated rub or impact full narration gain.
struct SpeechContext {
    double floorLevel=-100,voiceLevel=-40;
    int supported=0;
    bool usable=false;
    static double ramp(double x,double a,double b){
        double t=bound((x-a)/(b-a),0,1);
        return t*t*(3-2*t);
    }
    void analyze(Frame *f,int count,const Timeline &timeline){
        Meter background,foreground;
        for(int i=0;i<count;i++){
            const Frame &a=f[i];
            if(a.raw>-112&&a.retained<.24&&a.prob<.4)background.add(amp(a.raw));
            if(a.retained>.50&&a.prob>.72&&a.period>.58)foreground.add(a.level);
        }
        if(foreground.count<12)return;
        voiceLevel=foreground.percentile(.65);
        if(background.count>=15)
            floorLevel=fmin(voiceLevel-12.,background.percentile(.35));
        // Count corroborating frames in a short symmetric window. Either
        // periodic speech or sustained confident aperiodic speech can qualify.
        for(int i=0;i<count;i++){
            int voiced=0,sustained=0,soft=0;
            for(int j=i-7;j<=i+7;j++)if(j>=0&&j<count){
                const Frame &a=f[j];
                voiced+=a.period>.60&&a.retained>.38&&a.prob>.42;
                sustained+=a.retained>.48&&a.prob>.78;
                const Observation &o=timeline.obs[j];
                bool similar=o.pitchMatch>.60&&o.level>o.floorDb+4;
                soft+=a.period>.72&&a.retained>(similar?.18:.26)&&a.prob>(similar?.13:.20);
            }
            f[i].anchor=voiced>=4||sustained>=9||soft>=6;
            supported+=f[i].anchor;
        }
        usable=supported>=15;
        if(!usable)return;
        // Include onsets, protect word endings, and bridge short gaps. Compute
        // both distances in linear time without holding decoded audio in RAM.
        int last=-1000;
        for(int i=0;i<count;i++){
            if(f[i].anchor)last=i;
            f[i].support=1-ramp(i-last,15,38);
        }
        last=count+1000;
        for(int i=count-1;i>=0;i--){
            if(f[i].anchor)last=i;
            f[i].support=fmax(f[i].support,1-ramp(last-i,12,30));
        }
        for(int i=0;i<count;i++){
            const Frame &a=f[i];
            double neighborLevel=-140;
            for(int j=i-6;j<=i+6;j++)if(j>=0&&j<count&&abs(i-j)>=3)
                neighborLevel=fmax(neighborLevel,f[j].raw);
            double unvoiced=1-ramp(a.period,.44,.74);
            double rejected=1-ramp(a.retained,.09,.48);
            double isolated=ramp(a.raw-neighborLevel,5,17);
            double impact=isolated*unvoiced*rejected*ramp(a.crest,4,10);
            double rub=unvoiced*rejected*ramp(a.raw-voiceLevel,-9,5)
                         *ramp(a.brightness,-22,-10);
            // Inside words, limit attenuation and protect likely fricatives.
            double cut=fmax(impact*13,rub*10);
            f[i].cut=cut*(1-.70*a.support*a.prob);
        }
    }
    double attenuation(const Frame *f,int i,int count,double estimatedBoost)const{
        if(!usable)return 0;
        const Frame &a=f[i];
        double peak=0;
        for(int j=i-4;j<=i+2;j++)if(j>=0&&j<count)
            peak=fmax(peak,f[j].cut*(1-.18*abs(j-i)));
        // Never apply an aggressive expander to a quiet word just because
        // its level is low. Use the noise estimate only outside speech.
        double weak=1-ramp(a.raw-floorLevel,3,15);
        double rejection=1-ramp(a.retained,.10,.55);
        double margin=bound(estimatedBoost+9,20,40);
        double cut=(1-a.support)*(margin+4*weak+3*rejection);
        return -fmin(48.,cut+peak);
    }
};
