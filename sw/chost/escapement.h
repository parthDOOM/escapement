/* A host for the Escapement chip in C99, for a microcontroller: the frames of docs/12-HOST-PROTOCOL.md, protocol version 12.
 *
 * No heap, no operating system, no waiting of its own. You give it one function that exchanges a frame with the chip, and a
 * buffer in which the frames are built: ESC_BUFFER(n) bytes carry n words at a time. 16 bytes are the least, ESC_BUFFER(16) is
 * a good size, and more than ESC_BUFFER(256) does not help. Every function returns ESC_OK or the first thing that went wrong, and after that has sent nothing more.
 *
 * An image comes from `esc header PROJECT`, which writes one only if its timing is CHECKED and the independent checker admits
 * it. This code cannot repeat that proof. It tests that the words are still those (a CRC-32) and that the clock you name is the
 * one they were checked for, before the first frame is sent. */
#ifndef ESCAPEMENT_H
#define ESCAPEMENT_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define ESC_PROTOCOL 12
#define ESC_BUFFER(words) (3 + 4 * (words))
#define ESC_BUFFER_LEAST 16      /* the frame with the settings */

typedef enum {
    ESC_OK = 0,
    ESC_TRANSPORT,   /* your function returned something else than 0: what the chip got is not known */
    ESC_ARGUMENT,    /* a context, a count or a buffer that cannot be */
    ESC_IMAGE,       /* the image is not as it was written: nothing was sent */
    ESC_CLOCK,       /* the image was checked for another clock: nothing was sent */
    ESC_VERSION,     /* the chip does not answer with this protocol version: nothing was changed */
    ESC_READBACK,    /* the chip holds something else than was written: it is stopped */
    ESC_REFUSED,     /* the chip's host error flag is set: it refused a command */
    ESC_FULL,        /* the context's mailbox has no room: the word was not sent */
    ESC_EMPTY        /* the context's mailbox has no word */
} esc_result;

/* Exchange one frame: CS_n low, n bytes out of buf on MOSI while those on MISO replace them, CS_n high. SPI mode 0, highest bit
 * first, at most an eighth of the chip's clock, and CS_n high for 4 of the chip's clock periods in between. Take MISO at SCK's
 * rise or just before it: 2 of the chip's clock periods later it can already be the next bit. Some SPI units look later than that as
 * they are set at first. Returns 0, or anything else if it failed or took longer than you allow: the library then gives up. */
typedef int (*esc_exchange)(void *user, uint8_t *buf, size_t n);

typedef struct {
    esc_exchange exchange;
    void *user;
    uint8_t *buf;
    size_t size;
} esc_host;

typedef struct {
    uint8_t running, irq, fault, host_error, version;
    uint8_t context[4];   /* 0 idle, 1 running, 2 halted, 3 stopped by a fault */
    uint8_t rx_full, tx_empty, irq_pending;   /* bit k for context k */
} esc_status;

typedef struct {
    uint8_t valid, cause, subcode, context;
    uint16_t address;
    uint32_t tick;
} esc_fault;

typedef struct {
    const uint32_t *words;      /* pages of 256, each filled up to its last word; page p has count[p] */
    uint16_t count[4];
    const uint32_t *tape;       /* tape_count words from tape_first, or NULL */
    uint16_t tape_first, tape_count;
    uint8_t config[15];         /* the bytes of WRITE_CFG */
    uint32_t clock_hz;
    uint32_t crc;               /* of everything above */
    const char *sha256;         /* the image's name in a record of `esc` */
} esc_image;

/* The buffer stays yours and has to outlive the host. At least ESC_BUFFER_LEAST bytes. */
esc_result esc_open(esc_host *h, esc_exchange exchange, void *user, uint8_t *buf, size_t size);

esc_result esc_read_status(esc_host *h, esc_status *out);
/* Checks the image, the clock and the version, and stops the chip. Then writes program, tape and settings and reads the first two
 * back. The settings cannot be read back. It does not start the chip. */
esc_result esc_load(esc_host *h, const esc_image *image, uint32_t chip_clock_hz);
esc_result esc_start(esc_host *h);
esc_result esc_stop(esc_host *h);

/* Mailboxes. esc_push asks the chip whether there is room, and sends the word only then. */
esc_result esc_push(esc_host *h, unsigned context, uint32_t word);
esc_result esc_pop(esc_host *h, unsigned context, uint32_t *word);

/* Write and read the program, and write the tape, while the chip is stopped. (A running chip refuses the tape, and takes program
 * words as they come: nothing here tests whether they are safe to change.) Reading the tape also works during a run: if the chip
 * could not fetch a word in time the answer is ESC_REFUSED, and after esc_clear_error you read again. */
esc_result esc_write_program(esc_host *h, unsigned page, unsigned address, const uint32_t *words, size_t n);
esc_result esc_read_program(esc_host *h, unsigned page, unsigned address, uint32_t *words, size_t n);
esc_result esc_write_tape(esc_host *h, unsigned address, const uint32_t *words, size_t n);
esc_result esc_read_tape(esc_host *h, unsigned address, uint32_t *words, size_t n);

esc_result esc_read_debug(esc_host *h, unsigned context, unsigned select, uint32_t *word);
esc_result esc_read_fault(esc_host *h, esc_fault *out);
esc_result esc_clear_irq(esc_host *h, unsigned contexts);
esc_result esc_clear_error(esc_host *h);

const char *esc_says(esc_result r);

#ifdef __cplusplus
}
#endif
#endif
