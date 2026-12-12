/* Linker substitutes a device double for our open/close/ioctl calls. The
 * production adapter and official config/encoder functions run unchanged.
 */
#include <assert.h>
#include <errno.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <rp1_pio_if.h>

extern int fur_open(int,int);
extern int fur_begin(int,int);
extern int fur_pump(const uint32_t *,uint32_t,uint32_t *);
extern int fur_stop(void);
extern int fur_close(void);

static int fail_at, calls, opened, enabled, loaded, token, first, is_full;
static unsigned words_written;

int __wrap_open(const char *path,int flags,...) {
    assert(flags && !opened && strcmp(path,"/dev/pio0")==0);
    opened=1;
    return 72;
}
int __wrap_close(int fd) {
    assert(opened && fd==72);
    opened=enabled=loaded=token=0;
    return 0;
}
int __wrap_ioctl(int fd,unsigned long cmd,...) {
    assert(fd==72 && opened);
    if (++calls==fail_at) {errno=EIO; return -1;}
    va_list args;
    va_start(args,cmd);
    void *p=va_arg(args,void *);
    va_end(args);
    switch(cmd) {
    case PIO_IOC_SM_CLAIM:
        assert(!((struct rp1_pio_sm_claim_args *)p)->mask);
        return 2;
    case PIO_IOC_SM_UNCLAIM:
        assert(((struct rp1_pio_sm_claim_args *)p)->mask==4);
        break;
    case PIO_IOC_SM_SET_ENABLED: {
        struct rp1_pio_sm_set_enabled_args *a=p;
        assert(a->mask==4);
        enabled=a->enable;
        break;
    }
    case PIO_IOC_SM_SET_PINS: {
        struct rp1_pio_sm_set_pins_args *a=p;
        assert(a->sm==2 && a->mask==(1u<<18) && !a->values);
        break;
    }
    case PIO_IOC_SM_SET_PINDIRS: {
        struct rp1_pio_sm_set_pindirs_args *a=p;
        assert(a->sm==2 && a->mask==(1u<<18) && a->mask==a->dirs);
        break;
    }
    case PIO_IOC_GPIO_SET_FUNCTION: {
        struct rp1_gpio_set_function_args *a=p;
        assert(a->gpio==18 && a->fn==RP1_GPIO_FUNC_PIO);
        break;
    }
    case PIO_IOC_ADD_PROGRAM: {
        struct rp1_pio_add_program_args *a=p;
        assert(!loaded && !enabled && a->origin==0 && a->num_instrs==21);
        assert(a->instrs[7]==0xe901 && a->instrs[5]==0x00d1);
        loaded=1;
        break;
    }
    case PIO_IOC_REMOVE_PROGRAM:
        loaded=0;
        break;
    case PIO_IOC_SM_INIT: {
        struct rp1_pio_sm_init_args *a=p;
        assert(loaded && !enabled && a->sm==2 && a->initial_pc==0);
        assert(a->config.clkdiv==(200u<<16));
        assert(((a->config.execctrl>>24)&31u)==17);
        assert(((a->config.pinctrl>>5)&31u)==18);
        break;
    }
    case PIO_IOC_SM_CLEAR_FIFOS:
        token=0;words_written=0;
        break;
    case PIO_IOC_SM_FIFO_STATE: {
        struct rp1_pio_sm_fifo_state_args *a=p;
        assert(enabled && loaded && a->sm==2);
        if (a->tx) a->full=is_full;
        else a->empty=!token;
        break;
    }
    case PIO_IOC_SM_GET: {
        struct rp1_pio_sm_get_args *a=p;
        assert(token && a->sm==2 && !a->blocking);
        a->data=token;
        token=0;
        break;
    }
    case PIO_IOC_SM_PUT: {
        struct rp1_pio_sm_put_args *a=p;
        assert(a->sm==2 && !a->blocking);
        words_written++;
        if (first) token=first;
        else if (!a->data) token=1;
        break;
    }
    default: assert(0);
    }
    return 0;
}

static int transaction(int fault) {
    uint32_t words[]={0x101f,0x1100,0};
    uint32_t pos=0;
    fail_at=fault;
    calls=0;
    int result=fur_open(18,10);
    if (!result) result=fur_begin(17,1);
    if (!result) {
        for (int i=0;i<4 && !result;i++)
            result=fur_pump(words,3,&pos);
        if (result==1) assert(pos==3 && words_written==3);
        if (result==2) assert(pos==1);
    }
    if (fur_close()<0) result=-42;
    assert(!opened && !enabled && !loaded);
    return result;
}

int main(void) {
    assert(fur_open(2,10)<0 && fur_open(18,33)<0);
    assert(transaction(0)==1);
    int total=calls;
    for (int fault=1; fault<=total; fault++) assert(transaction(fault)<0);
    first=2;
    assert(transaction(0)==2);
    first=1;
    assert(transaction(0)<0); /* unsolicited completion */
    first=0;
    is_full=1;
    assert(transaction(0)==0); /* backpressure returns to host */
    is_full=0;
    assert(transaction(0)==1);
    printf("RP1 simulated transport OK (%d one-shot driver faults)\n",total);
}
