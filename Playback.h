// The player reads only the 24-bit mono PCM file produced by Solis.
// Decode small chunks for Windows waveOut, without loading a long WAV into RAM.
#include <stdint.h>
#ifdef _WIN32
#include <mmsystem.h>
#endif
static uint32_t dataLength(FILE *f){
    char header[12];
    if(fread(header,1,12,f)!=12||memcmp(header,"RIFF",4)||memcmp(header+8,"WAVE",4)) return 0;
    bool format=false;
    char id[4];
    uint32_t len;
    while(fread(id,1,4,f)==4&&fread(&len,4,1,f)==1){
        if(!memcmp(id,"data",4))return format&&len%3==0?len:0;
        if(!memcmp(id,"fmt ",4)){
            uint16_t fmt[8];
            if(len<16||fread(fmt,2,8,f)!=8)return 0;
            format=(fmt[0]==1||fmt[0]==65534)&&fmt[1]==1&&fmt[2]==48000&&fmt[3]==0&&fmt[6]==3&&fmt[7]==24;
            len-=16;
        }
        if(seek64(f,(long long)len+(len&1),SEEK_CUR))return 0;
    }
    return 0;
}
constexpr int chunkSize=4800;
static int readChunk(FILE* f,uint32_t &remaining,int16_t *pcm){
    unsigned char bytes[chunkSize*3];
    int count=remaining>sizeof(bytes)?sizeof(bytes):remaining;
    if(fread(bytes,1,count,f)!=(size_t)count)return -1;
    remaining-=count;
    for(int j=0;j<count/3;j++)
        pcm[j]=(int16_t)(bytes[3*j+1]|(bytes[3*j+2]<<8));
    return count/3;
}
static int playFile(bool check){
    FILE *f=fopen("Solis.wav","rb");
    if(!f)return 1;
    uint32_t left=dataLength(f);
    if(!left)return 1;
    int16_t pcm[4][chunkSize];
    if(check){
        int total=0;
        while(left){
            int n=readChunk(f,left,pcm[0]);
            if(n<=0)return 1;
            total+=n;
        }
        printf("%d\n",total);
        fclose(f);
        return 0;
    }
#ifdef _WIN32
    WAVEFORMATEX fmt={WAVE_FORMAT_PCM,1,48000,96000,2,16,0};
    HWAVEOUT device;
    HANDLE event=CreateEventW(NULL,FALSE,FALSE,NULL);
    if(!event||waveOutOpen(&device,WAVE_MAPPER,&fmt,(DWORD_PTR)event,0,CALLBACK_EVENT))return 2;
    WAVEHDR headers[4]={};
    int slot=0;
    while(left){
        WAVEHDR &h=headers[slot];
        if(h.dwFlags&WHDR_PREPARED){
            while(!(h.dwFlags&WHDR_DONE))WaitForSingleObject(event,100);
            if(waveOutUnprepareHeader(device,&h,sizeof h))return 2;
        }
        int n=readChunk(f,left,pcm[slot]);
        if(n<=0)return 1;
        h={};h.lpData=(LPSTR)pcm[slot];h.dwBufferLength=n*2;
        if(waveOutPrepareHeader(device,&h,sizeof h)||waveOutWrite(device,&h,sizeof h))return 2;
        slot=(slot+1)%4;
    }
    for(auto &h:headers)if(h.dwFlags&WHDR_PREPARED){
        while(!(h.dwFlags&WHDR_DONE))WaitForSingleObject(event,100);
        waveOutUnprepareHeader(device,&h,sizeof h);
    }
    waveOutClose(device);
    CloseHandle(event);
    fclose(f);
    return 0;
#else
    return 2;
#endif
}
