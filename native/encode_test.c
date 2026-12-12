/* Exercise the real RP1 encoder without opening any devices. */
#include <stdint.h>
#include <stdio.h>
extern int fur_encode(uint16_t *,unsigned,int);

int main(void) {
    uint16_t out[21];
    if (fur_encode(NULL,10,0)!=-1 || fur_encode(out,4,0)!=-1 ||
        fur_encode(out,33,1)!=-1 || fur_encode(out,10,2)!=-1) return 1;
    for (int mode=-1;mode<=1;mode++) {
        if (fur_encode(out,10,mode)!=21) return 1;
        for(int i=0;i<21;i++) printf("%04x%c",out[i],i==20?'\n':' ');
    }
    return 0;
}
