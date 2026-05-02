#ifndef PROTOCOL_H
#define PROTOCOL_H

#include <stdint.h>
#include <stddef.h>

#define PARROT_MAGIC    0x50415252  /* "PARR" big-endian */
#define PARROT_VERSION  0x01
#define PARROT_HDR_SIZE 18

/* Frame types */
#define PARROT_TYPE_VIDEO   0x01  /* H.264 NALU */
#define PARROT_TYPE_AUDIO   0x02  /* PCM 48kHz/16bit/stereo */
#define PARROT_TYPE_MEDIA   0x03  /* MPEG-TS segment (A/V combined, replaces VIDEO+AUDIO) */
#define PARROT_TYPE_CONTROL 0xFF  /* JSON control message */

/* Header layout (all multi-byte fields big-endian):
 * [0-3]   MAGIC:    0x50415252
 * [4]     TYPE:     0x01/0x02/0xFF
 * [5]     VERSION:  0x01
 * [6-7]   SEQ_NUM:  uint16 per-frame-type counter
 * [8-11]  TIMESTAMP: uint32 Unix ms
 * [12-15] LENGTH:   uint32 payload length
 * [16-17] CRC16:    CRC16-CCITT of header[0..15] + payload
 * [18+]   PAYLOAD:  variable length
 */

typedef struct {
    uint32_t magic;      /* always PARROT_MAGIC, big-endian */
    uint8_t  type;
    uint8_t  version;
    uint16_t seq_num;    /* big-endian */
    uint32_t timestamp;  /* big-endian, ms since epoch */
    uint32_t length;     /* big-endian, payload bytes */
    uint16_t crc16;      /* big-endian */
} __attribute__((packed)) parrot_header_t;

/* CRC16-CCITT (polynomial 0x1021, init 0xFFFF) */
uint16_t parrot_crc16(const uint8_t *data, size_t len);

/* Encode a frame header into a byte buffer (PARROT_HDR_SIZE bytes).
 * Returns pointer to the buffer (same as hdr_out).
 * seq_num, timestamp, length are host-byte-order inputs; function converts to big-endian.
 * crc16 is computed over the 16 header bytes + payload. */
uint8_t *parrot_encode_header(uint8_t *hdr_out, uint8_t type, uint16_t seq_num,
                               uint32_t timestamp, uint32_t length,
                               const uint8_t *payload, size_t payload_len);

/* Decode a frame header from a byte buffer.
 * Returns 0 on success, -1 on bad magic/version.
 * Outputs are in host byte order. */
int parrot_decode_header(const uint8_t *buf, size_t buf_len,
                          uint8_t *type, uint8_t *version,
                          uint16_t *seq_num, uint32_t *timestamp,
                          uint32_t *length, uint16_t *crc16);

/* Verify CRC16 of a complete frame (header + payload).
 * Returns 1 if valid, 0 if corrupt. */
int parrot_verify_crc(const uint8_t *buf, size_t hdr_len_plus_payload);

/* Helper: convert uint16/uint32 to/from big-endian (portable) */
static inline uint16_t parrot_htobe16(uint16_t x) {
    uint8_t b[2] = {(uint8_t)(x >> 8), (uint8_t)(x & 0xFF)};
    uint16_t r;
    __builtin_memcpy(&r, b, 2);
    return r;
}
static inline uint16_t parrot_be16toh(uint16_t x) {
    uint8_t b[2];
    __builtin_memcpy(b, &x, 2);
    return (uint16_t)(b[0] << 8 | b[1]);
}
static inline uint32_t parrot_htobe32(uint32_t x) {
    uint8_t b[4] = {(uint8_t)(x>>24), (uint8_t)((x>>16)&0xFF),
                    (uint8_t)((x>>8)&0xFF), (uint8_t)(x&0xFF)};
    uint32_t r;
    __builtin_memcpy(&r, b, 4);
    return r;
}
static inline uint32_t parrot_be32toh(uint32_t x) {
    uint8_t b[4];
    __builtin_memcpy(b, &x, 4);
    return (uint32_t)(b[0]<<24 | b[1]<<16 | b[2]<<8 | b[3]);
}

#endif /* PROTOCOL_H */
