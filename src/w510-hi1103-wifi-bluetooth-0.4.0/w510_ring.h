/* SPDX-License-Identifier: GPL-2.0 */
/* Shared parser for current-address reads. The byte pointer can start anywhere. */
#ifndef W510_RING_H
#define W510_RING_H
#define W510_RING 32768u
#define W510_CHUNK 512u
#define W510_SPAN 0x110cu
#define W510_WLAN_OFF 0x1080u
#define W510_BT_OFF 0x1100u
#define W510_SPACE (W510_RING + W510_SPAN)

static bool w510_row_ok(const unsigned char *row, const char *key)
{
    unsigned int j = strlen(key);
    if (memcmp(row, key, j) || row[j++] != '=')
        return false;
    while (j < 128) {
        if (row[j] == '-')
            j++;
        if (j == 128 || row[j] < '0' || row[j] > '9')
            return false;
        while (j < 128 && row[j] >= '0' && row[j] <= '9')
            j++;
        if (j == 128)
            return false;
        if (row[j] == ';') {
            while (++j < 128)
                if (row[j] != 0xff)
                    return false;
            return true;
        }
        if (row[j++] != ',')
            return false;
    }
    return false;
}

static int w510_find_record(unsigned char *ring, unsigned int *pos)
{
    static const char *const keys[] = {
        "pa2ga0", "pa5ga0", "pa2gccka0", "pa2gccka1", "pa2ga1",
        "pa5ga1", "pa5glowa0", "pa5glowa1", "pa2g40a0", "pa2g40a1"
    };
    unsigned int i, j, count = 0;
    if (memcmp(ring, ring + W510_RING, W510_CHUNK))
        return -EBADMSG;
    memcpy(ring + W510_RING, ring, W510_SPAN);
    for (i = 0; i < W510_RING; ++i) {
        const unsigned char *p = ring + i;
        unsigned char wifi[6], bt[6];
        if (memcmp(p, "pa2ga0=", 7))
            continue;
        for (j = 0; j < sizeof(keys) / sizeof(keys[0]); ++j)
            if (!w510_row_ok(p + j * 128, keys[j]))
                break;
        if (j != sizeof(keys) / sizeof(keys[0]))
            continue;
        if (hex2bin(wifi, (const char *)p + W510_WLAN_OFF, 6) ||
            hex2bin(bt, (const char *)p + W510_BT_OFF, 6) ||
            !is_valid_ether_addr(wifi) || !is_valid_ether_addr(bt) ||
            !memcmp(wifi, bt, 6))
            continue;
        *pos = i;
        count++;
    }
    return count == 1 ? 0 : -EBADMSG;
}
#endif
