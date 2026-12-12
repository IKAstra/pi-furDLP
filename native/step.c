/* Pi 5 RP1. Only STEP is muxed to PIO. All other lines belong to libgpiod.
 * Calls are serialized by the print process. No blocking FIFO RPCs.
 */
#include <stdint.h>
#include <stdbool.h>
#include <time.h>
#include <string.h>
#include <fcntl.h>
#include <unistd.h>
#include <piolib.h>
#include <rp1_pio_if.h>


/* Use the pinned RP1 backend only for its pure instruction/config builders.
 * Some high-level calls exit on I/O error or ignore failed ioctls. Use the
 * matching upstream driver ABI here so errors can unwind via the controller.
 */
extern const PIO_CHIP_T *const library_piochips[];
static struct pio_instance encoder;
static int fd=-1, sm=-1;
static unsigned step, high;
static bool loaded;
enum { LENGTH=21 };

/* 1 MHz. A nonzero word encodes [24-bit delay | count minus one].
 * RX tokens: 1 = all prior pulses complete; 2 = limit before next rise.
 * All stalls, including the terminal pull and error park, have STEP low.
 */
int fur_encode(uint16_t *dst, unsigned width, int active) {
    if (!dst || width < 5 || width > 32 || active < -1 || active > 1) return -1;
    /* The encoder is also callable by a hardware-free diagnostics process. */
    encoder.chip=library_piochips[0];
    encoder.in_use=1;
    pio_select(&encoder);
    dst[0] = pio_encode_pull(false,true);
    dst[1] = pio_encode_mov(pio_x,pio_osr);
    dst[2] = pio_encode_jmp_not_x(13);
    dst[3] = pio_encode_out(pio_x,8);
    dst[4] = pio_encode_mov(pio_isr,pio_osr);
    dst[5] = active<0 ? pio_encode_nop() : active ? pio_encode_jmp_pin(17)
                                                    : pio_encode_jmp_pin(7) | pio_encode_delay(1);
    dst[6] = active==0 ? pio_encode_jmp(17) : pio_encode_nop();
    dst[7] = pio_encode_set(pio_pins,1) | pio_encode_delay(width-1);
    dst[8] = pio_encode_set(pio_pins,0);
    dst[9] = pio_encode_mov(pio_y,pio_isr);
    dst[10] = pio_encode_jmp_y_dec(10);
    dst[11] = pio_encode_jmp_x_dec(5);
    dst[12] = pio_encode_jmp(0);
    dst[13] = pio_encode_set(pio_x,1);
    dst[14] = pio_encode_mov(pio_isr,pio_x);
    dst[15] = pio_encode_push(false,true);
    dst[16] = pio_encode_jmp(0);
    dst[17] = pio_encode_set(pio_x,2);
    dst[18] = pio_encode_mov(pio_isr,pio_x);
    dst[19] = pio_encode_push(false,true);
    dst[20] = pio_encode_jmp(20);
    return 21;
}

static int set_enabled(bool on) {
    struct rp1_pio_sm_set_enabled_args args={.mask=1u<<sm,.enable=on};
    return ioctl(fd,PIO_IOC_SM_SET_ENABLED,&args);
}

static int low(void) {
    struct rp1_pio_sm_set_pins_args args={.sm=sm,.mask=1u<<step,.values=0};
    return ioctl(fd,PIO_IOC_SM_SET_PINS,&args);
}

static int clear(void) {
    struct rp1_pio_sm_clear_fifos_args args={.sm=sm};
    return ioctl(fd,PIO_IOC_SM_CLEAR_FIFOS,&args);
}

int fur_stop(void) {
    if (fd<0 || sm<0) return 0;
    int error=0;
    if (set_enabled(false)<0) error=-1;
    if (low()<0) error=-2;
    if (clear()<0) error=-3;
    if (loaded) {
        struct rp1_pio_remove_program_args args={.origin=0,.num_instrs=LENGTH};
        if (ioctl(fd,PIO_IOC_REMOVE_PROGRAM,&args)<0) error=-4;
        else loaded=false;
    }
    return error;
}

int fur_close(void) {
    int rc=fur_stop();
    if (fd>=0) {
        if (sm>=0) {
            struct rp1_pio_sm_claim_args args={.mask=1u<<sm};
            if (ioctl(fd,PIO_IOC_SM_UNCLAIM,&args)<0) rc=-5;
        }
        if (close(fd)<0) rc=-6;
    }
    fd=sm=-1;
    loaded=false;
    return rc;
}

int fur_open(int pin,int width) {
    if (fd>=0 || pin<4 || pin>=RP1_PIO_GPIO_COUNT || width<5 || width>32) return -1;
    fd=open("/dev/pio0",O_RDWR|O_CLOEXEC);
    if (fd<0) return -2;
    step=pin;
    high=width;
    struct rp1_pio_sm_claim_args claim={.mask=0};
    int machine=ioctl(fd,PIO_IOC_SM_CLAIM,&claim);
    if (machine<0 || machine>=RP1_PIO_SM_COUNT) { fur_close(); return -3; }
    sm=machine;
    struct rp1_pio_sm_set_pindirs_args dir={.sm=sm,.dirs=1u<<step,.mask=1u<<step};
    struct rp1_gpio_set_function_args fn={.gpio=step,.fn=RP1_GPIO_FUNC_PIO};
    if (set_enabled(false)<0 || low()<0 || clear()<0 ||
        ioctl(fd,PIO_IOC_SM_SET_PINDIRS,&dir)<0 ||
        ioctl(fd,PIO_IOC_GPIO_SET_FUNCTION,&fn)<0) {
        fur_close();
        return -4;
    }
    return 0;
}

int fur_begin(int guard,int active) {
    if (fd<0 || sm<0 || loaded || guard>=RP1_PIO_GPIO_COUNT || (guard!=-1 && guard<4)) return -1;
    if (guard!=-1 && (guard==(int)step || (active!=0 && active!=1))) return -1;
    // Explicit origin: all jumps are absolute. Never clear other programs.
    struct rp1_pio_add_program_args prog={.num_instrs=LENGTH,.origin=0};
    if (fur_encode(prog.instrs,high,guard<0?-1:active)!=LENGTH) return -2;
    int origin=ioctl(fd,PIO_IOC_ADD_PROGRAM,&prog);
    if (origin<0) return -3;
    if (origin!=0) {
        struct rp1_pio_remove_program_args args={.origin=origin,.num_instrs=LENGTH};
        ioctl(fd,PIO_IOC_REMOVE_PROGRAM,&args);
        return -3;
    }
    loaded=true;
    pio_sm_config cfg=pio_get_default_sm_config();
    sm_config_set_set_pins(&cfg,step,1);
    sm_config_set_out_shift(&cfg,true,false,32);
    if (guard>=0) sm_config_set_jmp_pin(&cfg,guard);
    sm_config_set_clkdiv(&cfg,clock_get_hz(clk_sys)/1000000.0f);
    struct rp1_pio_sm_init_args init={.sm=sm,.initial_pc=0};
    _Static_assert(sizeof(cfg)>=sizeof(init.config),"incompatible RP1 state machine config");
    memcpy(&init.config,&cfg,sizeof(init.config));
    if (ioctl(fd,PIO_IOC_SM_INIT,&init)<0 || clear()<0 || set_enabled(true)<0) return -4;
    return 0;
}

static uint64_t micros(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC,&t);
    return (uint64_t)t.tv_sec*1000000+t.tv_nsec/1000;
}

/* Return control frequently for cancel, display changes and interlock.
 * An empty FIFO stalls at PULL with STEP low. No infinite pulse mode.
 */
int fur_pump(const uint32_t *words,uint32_t length,uint32_t *cursor) {
    if (!loaded || !length || !words || !cursor || *cursor>length || words[length-1]) return -1;
    uint64_t until=micros()+1500;
    do {
        struct rp1_pio_sm_fifo_state_args rx={.sm=sm,.tx=false};
        if (ioctl(fd,PIO_IOC_SM_FIFO_STATE,&rx)<0) return -2;
        if (!rx.empty) {
            struct rp1_pio_sm_get_args get={.sm=sm,.blocking=false};
            if (ioctl(fd,PIO_IOC_SM_GET,&get)<0) return -3;
            if (get.data==2) return 2;
            return get.data==1 && *cursor==length ? 1 : -4;
        }
        if (*cursor<length) {
            struct rp1_pio_sm_fifo_state_args tx={.sm=sm,.tx=true};
            if (ioctl(fd,PIO_IOC_SM_FIFO_STATE,&tx)<0) return -5;
            if (!tx.full) {
                struct rp1_pio_sm_put_args put={.sm=sm,.blocking=false,.data=words[*cursor]};
                if (ioctl(fd,PIO_IOC_SM_PUT,&put)<0) return -6;
                (*cursor)++;
                continue;
            }
        }
        struct timespec nap={.tv_nsec=40000};
        nanosleep(&nap,NULL);
    } while (micros()<until);
    return 0;
}
