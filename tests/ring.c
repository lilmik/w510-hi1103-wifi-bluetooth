#include <stdio.h>
#include <stdbool.h>
#include <errno.h>
#include <assert.h>
#include <string.h>
#include <stdlib.h>
static bool is_valid_ether_addr(const unsigned char *p)
{ return !(p[0] & 1) && memcmp(p,"\0\0\0\0\0\0",6); }
static int hex2bin(unsigned char *out,const char *in,int n)
{
    const char *hex = "0123456789abcdefABCDEF";
    for(int i=0;i<n;i++){
        char b[3]={in[2*i],in[2*i+1],0};
        if(strspn(b,hex)!=2)return -1;
        out[i]=strtol(b,NULL,16);
    }
    return 0;
}
#include "w510_ring.h"
static unsigned char raw[W510_RING],r[W510_SPACE];
int main(void)
{
    unsigned int pos,i;
    memset(raw,0xff,sizeof(raw));
    assert(fread(raw,1,1536,stdin)==1536);
    assert(fread(raw+W510_WLAN_OFF,1,12,stdin)==12);
    assert(fread(raw+W510_BT_OFF,1,12,stdin)==12);
    for(i=0;i<W510_RING;i++){
        memcpy(r,raw+i,W510_RING-i);
        memcpy(r+W510_RING-i,raw,i);
        memcpy(r+W510_RING,r,W510_CHUNK);
        assert(!w510_find_record(r,&pos));
        assert(pos==(W510_RING-i)%W510_RING);
        assert(!memcmp(r+pos,raw,1536));
        assert(!memcmp(r+pos+W510_WLAN_OFF,raw+W510_WLAN_OFF,12));
        assert(!memcmp(r+pos+W510_BT_OFF,raw+W510_BT_OFF,12));
    }
    memcpy(r,raw,W510_RING);
    memcpy(r+W510_RING,r,W510_CHUNK);
    r[W510_RING]^=1;
    assert(w510_find_record(r,&pos));
    memcpy(r+W510_RING,r,W510_CHUNK);
    memcpy(r+8192,r,W510_SPAN);
    assert(w510_find_record(r,&pos));
    memcpy(r,raw,W510_RING);
    memcpy(r+W510_BT_OFF,r+W510_WLAN_OFF,12);
    assert(w510_find_record(r,&pos));
    memcpy(r,raw,W510_RING);
    r[1024]='x';
    assert(w510_find_record(r,&pos));
    puts("PASS all 32768 ring positions and rejection cases");
}
