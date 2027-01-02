#include "escapement.h"

enum { STATUS = 0x00, WRITE_IMEM = 0x10, READ_IMEM = 0x11, WRITE_CFG = 0x12, WRITE_TAPE = 0x13, READ_TAPE = 0x14, START = 0x20, STOP = 0x21,
       IMEM_PAGE = 0x24, READ_DBG = 0x30, MBX_PUSH = 0x40, MBX_POP = 0x41, IRQ_CLEAR = 0x50, CLEAR_ERR = 0x51 };
enum { HOST_ERROR = 0x10 };

static void put32(uint8_t *b, uint32_t v)
{
    b[0] = (uint8_t)(v >> 24), b[1] = (uint8_t)(v >> 16), b[2] = (uint8_t)(v >> 8), b[3] = (uint8_t)v;
}

static uint32_t get32(const uint8_t *b)
{
    return (uint32_t)b[0] << 24 | (uint32_t)b[1] << 16 | (uint32_t)b[2] << 8 | b[3];
}

/* One frame. The first byte of every answer is the status byte as it was before the command. */
static esc_result frame(esc_host *h, size_t n)
{
    return h->exchange(h->user, h->buf, n) ? ESC_TRANSPORT : ESC_OK;
}

static esc_result command(esc_host *h, uint8_t c, uint8_t a, size_t n)
{
    h->buf[0] = c;
    h->buf[1] = a;
    return frame(h, n);
}

esc_result esc_open(esc_host *h, esc_exchange exchange, void *user, uint8_t *buf, size_t size)
{
    if (!h || !exchange || !buf || size < ESC_BUFFER_LEAST)
        return ESC_ARGUMENT;
    h->exchange = exchange, h->user = user, h->buf = buf, h->size = size;
    return ESC_OK;
}

esc_result esc_read_status(esc_host *h, esc_status *s)
{
    uint8_t *b = h->buf;
    b[0] = STATUS, b[1] = b[2] = b[3] = 0;
    esc_result r = frame(h, 4);
    if (r)
        return r;
    s->running = b[0] >> 7, s->irq = b[0] >> 6 & 1, s->fault = b[0] >> 5 & 1, s->host_error = b[0] >> 4 & 1, s->version = b[0] & 15;
    for (unsigned k = 0; k < 4; k++)
        s->context[k] = b[1] >> (2 * k) & 3;
    s->rx_full = b[2] >> 4, s->tx_empty = b[2] & 15, s->irq_pending = b[3] & 15;
    return ESC_OK;
}

esc_result esc_start(esc_host *h) { return command(h, START, 0, 1); }
esc_result esc_stop(esc_host *h) { return command(h, STOP, 0, 1); }
esc_result esc_clear_error(esc_host *h) { return command(h, CLEAR_ERR, 0, 1); }

esc_result esc_clear_irq(esc_host *h, unsigned contexts)
{
    return contexts > 15 ? ESC_ARGUMENT : command(h, IRQ_CLEAR, (uint8_t)contexts, 2);
}

static esc_result put(esc_host *h, uint8_t c, unsigned address, const uint32_t *words, size_t n)
{
    size_t most = (h->size - 2) / 4;
    if (!words || address > 256 || n > 256 - address)
        return ESC_ARGUMENT;
    while (n) {
        size_t now = n < most ? n : most;
        for (size_t i = 0; i < now; i++)
            put32(h->buf + 2 + 4 * i, words[i]);
        esc_result r = command(h, c, (uint8_t)address, 2 + 4 * now);
        if (r)
            return r;
        words += now, address += (unsigned)now, n -= now;
    }
    return ESC_OK;
}

/* Into `words`, or compared with `want`. */
static esc_result take(esc_host *h, uint8_t c, unsigned address, uint32_t *words, const uint32_t *want, size_t n)
{
    size_t most = (h->size - 3) / 4;
    if ((!words && !want) || address > 256 || n > 256 - address)
        return ESC_ARGUMENT;
    while (n) {
        size_t now = n < most ? n : most;
        for (size_t i = 2; i < 3 + 4 * now; i++)
            h->buf[i] = 0;
        esc_result r = command(h, c, (uint8_t)address, 3 + 4 * now);
        if (r)
            return r;
        for (size_t i = 0; i < now; i++) {
            uint32_t v = get32(h->buf + 3 + 4 * i);
            if (words)
                *words++ = v;
            else if (v != *want++)
                return ESC_READBACK;
        }
        address += (unsigned)now, n -= now;
    }
    return ESC_OK;
}

static esc_result page(esc_host *h, unsigned p)
{
    return p > 3 ? ESC_ARGUMENT : command(h, IMEM_PAGE, (uint8_t)p, 2);
}

esc_result esc_write_program(esc_host *h, unsigned p, unsigned address, const uint32_t *words, size_t n)
{
    esc_result r = page(h, p);
    return r ? r : put(h, WRITE_IMEM, address, words, n);
}

esc_result esc_read_program(esc_host *h, unsigned p, unsigned address, uint32_t *words, size_t n)
{
    esc_result r = page(h, p);
    return r ? r : take(h, READ_IMEM, address, words, NULL, n);
}

esc_result esc_write_tape(esc_host *h, unsigned address, const uint32_t *words, size_t n) { return put(h, WRITE_TAPE, address, words, n); }

/* Whether a word came too late shows in the status byte of the next frame. */
static esc_result settled(esc_host *h)
{
    esc_status s;
    esc_result r = esc_read_status(h, &s);
    return r ? r : s.host_error ? ESC_REFUSED : ESC_OK;
}

esc_result esc_read_tape(esc_host *h, unsigned address, uint32_t *words, size_t n)
{
    esc_result r = take(h, READ_TAPE, address, words, NULL, n);
    return r ? r : settled(h);
}

static uint32_t crc32(uint32_t c, uint32_t v, unsigned bytes)
{
    for (unsigned i = 0; i < bytes; i++) {
        c ^= v >> (8 * i) & 0xFF;
        for (unsigned k = 0; k < 8; k++)
            c = c >> 1 ^ (0xEDB88320u & (0u - (c & 1)));
    }
    return c;
}

static int whole(const esc_image *m)
{
    uint32_t c = 0xFFFFFFFFu;
    size_t n = 0;
    for (unsigned p = 0; p < 4; p++) {
        if (m->count[p] > 256)
            return 0;
        c = crc32(c, m->count[p], 2);
        n += m->count[p];
    }
    if (!n || !m->words || m->tape_first > 256 || m->tape_count > 256 - m->tape_first || (m->tape_count && !m->tape))
        return 0;
    for (size_t i = 0; i < n; i++)
        c = crc32(c, m->words[i], 4);
    c = crc32(crc32(c, m->tape_first, 2), m->tape_count, 2);
    for (size_t i = 0; i < m->tape_count; i++)
        c = crc32(c, m->tape[i], 4);
    for (size_t i = 0; i < sizeof m->config; i++)
        c = crc32(c, m->config[i], 1);
    return (crc32(c, m->clock_hz, 4) ^ 0xFFFFFFFFu) == m->crc;
}

esc_result esc_load(esc_host *h, const esc_image *m, uint32_t chip_clock_hz)
{
    esc_status s;
    esc_result r;
    if (!m || !whole(m))
        return ESC_IMAGE;
    if (m->clock_hz != chip_clock_hz)
        return ESC_CLOCK;
    if ((r = esc_read_status(h, &s)))
        return r;
    if (s.version != ESC_PROTOCOL)
        return ESC_VERSION;
    if ((r = esc_stop(h)) || (r = esc_clear_error(h)))
        return r;
    const uint32_t *words = m->words;
    for (unsigned p = 0; p < 4; words += m->count[p++])
        if (m->count[p] && ((r = page(h, p)) || (r = put(h, WRITE_IMEM, 0, words, m->count[p])) || (r = take(h, READ_IMEM, 0, NULL, words, m->count[p]))))
            return r;
    if ((r = page(h, 0)))
        return r;
    if (m->tape_count && ((r = put(h, WRITE_TAPE, m->tape_first, m->tape, m->tape_count)) || (r = take(h, READ_TAPE, m->tape_first, NULL, m->tape, m->tape_count))))
        return r;
    /* The settings in one frame, whatever the buffer: a part of them alone would leave the rest as the last program had it. */
    for (size_t i = 0; i < sizeof m->config; i++)
        h->buf[1 + i] = m->config[i];
    h->buf[0] = WRITE_CFG;
    return (r = frame(h, 1 + sizeof m->config)) ? r : settled(h);
}

esc_result esc_push(esc_host *h, unsigned context, uint32_t word)
{
    esc_status s;
    esc_result r;
    if (context > 3)
        return ESC_ARGUMENT;
    if ((r = esc_read_status(h, &s)))
        return r;
    if (s.rx_full >> context & 1)
        return ESC_FULL;
    put32(h->buf + 2, word);
    return command(h, MBX_PUSH, (uint8_t)context, 6);
}

/* The seven bytes of MBX_POP and READ_DBG. */
static esc_result ask(esc_host *h, uint8_t c, uint8_t a, uint32_t *word)
{
    for (unsigned i = 2; i < 7; i++)
        h->buf[i] = 0;
    esc_result r = command(h, c, a, 7);
    if (!r)
        *word = get32(h->buf + 3);
    return r;
}

esc_result esc_pop(esc_host *h, unsigned context, uint32_t *word)
{
    uint32_t v;
    if (context > 3)
        return ESC_ARGUMENT;
    esc_result r = ask(h, MBX_POP, (uint8_t)context, &v);
    if (r)
        return r;
    if (!(h->buf[2] & 1))
        return ESC_EMPTY;
    *word = v;
    return ESC_OK;
}

esc_result esc_read_debug(esc_host *h, unsigned context, unsigned select, uint32_t *word)
{
    if (context > 3 || select > 31)
        return ESC_ARGUMENT;
    return ask(h, READ_DBG, (uint8_t)((select & 16) << 2 | context << 4 | (select & 15)), word);
}

esc_result esc_read_fault(esc_host *h, esc_fault *f)
{
    uint32_t w, t;
    esc_result r;
    if ((r = esc_read_debug(h, 0, 14, &w)) || (r = esc_read_debug(h, 0, 15, &t)))
        return r;
    f->valid = (uint8_t)(w >> 31), f->cause = w >> 24 & 15, f->subcode = w >> 20 & 15, f->context = w >> 16 & 3, f->address = w & 0x1FF, f->tick = t;
    return ESC_OK;
}

const char *esc_says(esc_result r)
{
    static const char *const says[] = {"ok", "the exchange with the chip failed", "not a possible argument", "the image was changed", "the image is for another clock",
                                       "no answer with protocol version 12", "read back something else", "the chip refused a command", "the mailbox is full",
                                       "the mailbox is empty"};
    return (unsigned)r < sizeof says / sizeof says[0] ? says[r] : "unknown";
}
