#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <assert.h>
#include "pi_collector/protocol.h"

static int tests_run = 0;
static int tests_passed = 0;
static int tests_failed = 0;

#define TEST(name) do { \
    tests_run++; \
    printf("  TEST %-50s ... ", #name); \
    if (name()) { \
        printf("PASS\n"); \
        tests_passed++; \
    } else { \
        printf("FAIL\n"); \
        tests_failed++; \
    } \
} while(0)

/* ============================================================ */
/*  Big-endian conversion helpers                                */
/* ============================================================ */

static int test_htobe16_roundtrip(void) {
    uint16_t val = 0x1234;
    uint16_t be = parrot_htobe16(val);
    uint16_t back = parrot_be16toh(be);
    return back == val;
}

static int test_htobe32_roundtrip(void) {
    uint32_t val = 0x12345678;
    uint32_t be = parrot_htobe32(val);
    uint32_t back = parrot_be32toh(be);
    return back == val;
}

static int test_htobe16_zero(void) {
    return parrot_htobe16(0) == 0 && parrot_be16toh(0) == 0;
}

static int test_htobe32_zero(void) {
    return parrot_htobe32(0) == 0 && parrot_be32toh(0) == 0;
}

static int test_htobe16_max(void) {
    uint16_t val = 0xFFFF;
    return parrot_be16toh(parrot_htobe16(val)) == val;
}

static int test_htobe32_max(void) {
    uint32_t val = 0xFFFFFFFF;
    return parrot_be32toh(parrot_htobe32(val)) == val;
}

/* ============================================================ */
/*  CRC16-CCITT                                                  */
/* ============================================================ */

static int test_crc16_empty(void) {
    /* CRC16 of empty input = init value 0xFFFF */
    return parrot_crc16(NULL, 0) == 0xFFFF;
}

static int test_crc16_known_value(void) {
    /* CRC16-CCITT of "123456789" = 0x29B1 */
    const char *str = "123456789";
    uint16_t crc = parrot_crc16((const uint8_t *)str, 9);
    return crc == 0x29B1;
}

static int test_crc16_single_byte(void) {
    uint8_t data = 0x00;
    uint16_t crc = parrot_crc16(&data, 1);
    /* CRC of single 0x00 byte with init 0xFFFF: (0xFFFF << 8) ^ table[0xFF] */
    /* We just check it is not equal to init (sanity check) */
    return crc != 0xFFFF;
}

static int test_crc16_deterministic(void) {
    const uint8_t data[] = "hello world";
    uint16_t crc1 = parrot_crc16(data, 11);
    uint16_t crc2 = parrot_crc16(data, 11);
    return crc1 == crc2;
}

static int test_crc16_different_inputs(void) {
    const uint8_t a[] = "hello";
    const uint8_t b[] = "world";
    return parrot_crc16(a, 5) != parrot_crc16(b, 5);
}

/* ============================================================ */
/*  Encode / Decode roundtrip                                    */
/* ============================================================ */

static int test_roundtrip_video(void) {
    uint8_t buf[256];
    uint8_t payload[] = {0x00, 0x00, 0x00, 0x01, 0x67}; /* H.264 SPS */
    size_t payload_len = sizeof(payload);

    parrot_encode_header(buf, PARROT_TYPE_VIDEO, 42, 1000000000UL,
                          (uint32_t)payload_len, payload, payload_len);

    uint8_t type, version;
    uint16_t seq_num;
    uint32_t timestamp, length;
    uint16_t crc16;
    int rc = parrot_decode_header(buf, PARROT_HDR_SIZE, &type, &version,
                                   &seq_num, &timestamp, &length, &crc16);
    if (rc != 0) return 0;
    return type == PARROT_TYPE_VIDEO &&
           version == PARROT_VERSION &&
           seq_num == 42 &&
           timestamp == 1000000000UL &&
           length == payload_len &&
           crc16 != 0;
}

static int test_roundtrip_audio(void) {
    uint8_t buf[512];
    uint8_t payload[256];
    memset(payload, 0xAA, sizeof(payload));

    parrot_encode_header(buf, PARROT_TYPE_AUDIO, 100, 999,
                          (uint32_t)sizeof(payload), payload, sizeof(payload));

    uint8_t type, version;
    uint16_t seq_num;
    uint32_t timestamp, length;
    uint16_t crc16;
    int rc = parrot_decode_header(buf, PARROT_HDR_SIZE + sizeof(payload),
                                   &type, &version, &seq_num, &timestamp, &length, &crc16);
    if (rc != 0) return 0;
    return type == PARROT_TYPE_AUDIO &&
           version == PARROT_VERSION &&
           seq_num == 100 &&
           timestamp == 999 &&
           length == sizeof(payload);
}

static int test_roundtrip_control(void) {
    uint8_t buf[256];
    const char *json = "{\"cmd\":\"start\"}";
    size_t payload_len = strlen(json);

    parrot_encode_header(buf, PARROT_TYPE_CONTROL, 1, 0,
                          (uint32_t)payload_len, (const uint8_t *)json, payload_len);

    uint8_t type, version;
    uint16_t seq_num;
    uint32_t timestamp, length;
    uint16_t crc16;
    int rc = parrot_decode_header(buf, PARROT_HDR_SIZE, &type, &version,
                                   &seq_num, &timestamp, &length, &crc16);
    if (rc != 0) return 0;
    return type == PARROT_TYPE_CONTROL &&
           version == PARROT_VERSION &&
           seq_num == 1 &&
           timestamp == 0 &&
           length == payload_len;
}

static int test_roundtrip_zero_length_payload(void) {
    uint8_t buf[PARROT_HDR_SIZE];

    parrot_encode_header(buf, PARROT_TYPE_VIDEO, 0, 0, 0, NULL, 0);

    uint8_t type, version;
    uint16_t seq_num;
    uint32_t timestamp, length;
    uint16_t crc16;
    int rc = parrot_decode_header(buf, PARROT_HDR_SIZE, &type, &version,
                                   &seq_num, &timestamp, &length, &crc16);
    if (rc != 0) return 0;
    return type == PARROT_TYPE_VIDEO && length == 0;
}

static int test_roundtrip_seq_max(void) {
    uint8_t buf[PARROT_HDR_SIZE];
    parrot_encode_header(buf, PARROT_TYPE_VIDEO, 0xFFFF, 0xFFFFFFFF,
                          0, NULL, 0);

    uint16_t seq_num;
    uint32_t timestamp;
    int rc = parrot_decode_header(buf, PARROT_HDR_SIZE, NULL, NULL,
                                   &seq_num, &timestamp, NULL, NULL);
    if (rc != 0) return 0;
    return seq_num == 0xFFFF && timestamp == 0xFFFFFFFF;
}

/* ============================================================ */
/*  CRC verification                                             */
/* ============================================================ */

static int test_crc_valid_frame(void) {
    uint8_t buf[64];
    uint8_t payload[] = {0xDE, 0xAD, 0xBE, 0xEF};
    size_t plen = sizeof(payload);

    parrot_encode_header(buf, PARROT_TYPE_VIDEO, 1, 1000,
                          (uint32_t)plen, payload, plen);
    /* Copy payload after header */
    memcpy(buf + PARROT_HDR_SIZE, payload, plen);

    return parrot_verify_crc(buf, PARROT_HDR_SIZE + plen) == 1;
}

static int test_crc_corrupted_payload(void) {
    uint8_t buf[64];
    uint8_t payload[] = {0xDE, 0xAD, 0xBE, 0xEF};
    size_t plen = sizeof(payload);

    parrot_encode_header(buf, PARROT_TYPE_VIDEO, 1, 1000,
                          (uint32_t)plen, payload, plen);
    memcpy(buf + PARROT_HDR_SIZE, payload, plen);

    /* Corrupt a payload byte */
    buf[PARROT_HDR_SIZE] ^= 0xFF;

    return parrot_verify_crc(buf, PARROT_HDR_SIZE + plen) == 0;
}

static int test_crc_corrupted_header(void) {
    uint8_t buf[64];
    uint8_t payload[] = {0xDE, 0xAD, 0xBE, 0xEF};
    size_t plen = sizeof(payload);

    parrot_encode_header(buf, PARROT_TYPE_VIDEO, 1, 1000,
                          (uint32_t)plen, payload, plen);
    memcpy(buf + PARROT_HDR_SIZE, payload, plen);

    /* Corrupt a header byte (type field) */
    buf[4] = PARROT_TYPE_AUDIO;

    return parrot_verify_crc(buf, PARROT_HDR_SIZE + plen) == 0;
}

static int test_crc_corrupted_crc_field(void) {
    uint8_t buf[64];
    uint8_t payload[] = {0xDE, 0xAD, 0xBE, 0xEF};
    size_t plen = sizeof(payload);

    parrot_encode_header(buf, PARROT_TYPE_VIDEO, 1, 1000,
                          (uint32_t)plen, payload, plen);
    memcpy(buf + PARROT_HDR_SIZE, payload, plen);

    /* Corrupt the CRC field itself */
    buf[16] ^= 0xFF;

    return parrot_verify_crc(buf, PARROT_HDR_SIZE + plen) == 0;
}

static int test_crc_header_only(void) {
    uint8_t buf[PARROT_HDR_SIZE];
    parrot_encode_header(buf, PARROT_TYPE_VIDEO, 1, 1000, 0, NULL, 0);
    return parrot_verify_crc(buf, PARROT_HDR_SIZE) == 1;
}

/* ============================================================ */
/*  Decode error cases                                           */
/* ============================================================ */

static int test_decode_bad_magic(void) {
    uint8_t buf[PARROT_HDR_SIZE];
    memset(buf, 0, sizeof(buf));
    buf[0] = 0xDE; buf[1] = 0xAD; buf[2] = 0xBE; buf[3] = 0xEF;
    return parrot_decode_header(buf, PARROT_HDR_SIZE, NULL, NULL,
                                 NULL, NULL, NULL, NULL) == -1;
}

static int test_decode_bad_version(void) {
    uint8_t buf[PARROT_HDR_SIZE];
    /* Set correct magic */
    buf[0] = 0x50; buf[1] = 0x41; buf[2] = 0x52; buf[3] = 0x52;
    /* Wrong version */
    buf[5] = 0x02;
    return parrot_decode_header(buf, PARROT_HDR_SIZE, NULL, NULL,
                                 NULL, NULL, NULL, NULL) == -1;
}

static int test_decode_buffer_too_small(void) {
    uint8_t buf[10];
    memset(buf, 0, sizeof(buf));
    return parrot_decode_header(buf, 10, NULL, NULL,
                                 NULL, NULL, NULL, NULL) == -1;
}

/* ============================================================ */
/*  Header encoding byte layout verification                     */
/* ============================================================ */

static int test_encode_magic_bytes(void) {
    uint8_t buf[PARROT_HDR_SIZE];
    parrot_encode_header(buf, PARROT_TYPE_VIDEO, 0, 0, 0, NULL, 0);
    return buf[0] == 0x50 && buf[1] == 0x41 && buf[2] == 0x52 && buf[3] == 0x52;
}

static int test_encode_type_version_bytes(void) {
    uint8_t buf[PARROT_HDR_SIZE];
    parrot_encode_header(buf, PARROT_TYPE_AUDIO, 0, 0, 0, NULL, 0);
    return buf[4] == PARROT_TYPE_AUDIO && buf[5] == PARROT_VERSION;
}

static int test_encode_seq_big_endian(void) {
    uint8_t buf[PARROT_HDR_SIZE];
    parrot_encode_header(buf, PARROT_TYPE_VIDEO, 0x0102, 0, 0, NULL, 0);
    /* Bytes 6-7 should be 0x01, 0x02 */
    return buf[6] == 0x01 && buf[7] == 0x02;
}

static int test_encode_timestamp_big_endian(void) {
    uint8_t buf[PARROT_HDR_SIZE];
    parrot_encode_header(buf, PARROT_TYPE_VIDEO, 0, 0x01020304, 0, NULL, 0);
    /* Bytes 8-11 should be 0x01, 0x02, 0x03, 0x04 */
    return buf[8] == 0x01 && buf[9] == 0x02 && buf[10] == 0x03 && buf[11] == 0x04;
}

static int test_encode_length_big_endian(void) {
    uint8_t buf[PARROT_HDR_SIZE];
    parrot_encode_header(buf, PARROT_TYPE_VIDEO, 0, 0, 0x0A0B0C0D, NULL, 0);
    /* Bytes 12-15 should be 0x0A, 0x0B, 0x0C, 0x0D */
    return buf[12] == 0x0A && buf[13] == 0x0B && buf[14] == 0x0C && buf[15] == 0x0D;
}

static int test_encode_returns_buffer(void) {
    uint8_t buf[PARROT_HDR_SIZE];
    uint8_t *result = parrot_encode_header(buf, PARROT_TYPE_VIDEO, 0, 0, 0, NULL, 0);
    return result == buf;
}

/* ============================================================ */
/*  Main                                                         */
/* ============================================================ */

int main(void) {
    printf("PARROT v1 Protocol Tests\n");
    printf("========================\n\n");

    printf("Big-endian conversions:\n");
    TEST(test_htobe16_roundtrip);
    TEST(test_htobe32_roundtrip);
    TEST(test_htobe16_zero);
    TEST(test_htobe32_zero);
    TEST(test_htobe16_max);
    TEST(test_htobe32_max);

    printf("\nCRC16-CCITT:\n");
    TEST(test_crc16_empty);
    TEST(test_crc16_known_value);
    TEST(test_crc16_single_byte);
    TEST(test_crc16_deterministic);
    TEST(test_crc16_different_inputs);

    printf("\nEncode/Decode roundtrip:\n");
    TEST(test_roundtrip_video);
    TEST(test_roundtrip_audio);
    TEST(test_roundtrip_control);
    TEST(test_roundtrip_zero_length_payload);
    TEST(test_roundtrip_seq_max);

    printf("\nCRC verification:\n");
    TEST(test_crc_valid_frame);
    TEST(test_crc_corrupted_payload);
    TEST(test_crc_corrupted_header);
    TEST(test_crc_corrupted_crc_field);
    TEST(test_crc_header_only);

    printf("\nDecode error cases:\n");
    TEST(test_decode_bad_magic);
    TEST(test_decode_bad_version);
    TEST(test_decode_buffer_too_small);

    printf("\nHeader byte layout:\n");
    TEST(test_encode_magic_bytes);
    TEST(test_encode_type_version_bytes);
    TEST(test_encode_seq_big_endian);
    TEST(test_encode_timestamp_big_endian);
    TEST(test_encode_length_big_endian);
    TEST(test_encode_returns_buffer);

    printf("\n========================\n");
    printf("Results: %d/%d passed", tests_passed, tests_run);
    if (tests_failed > 0) {
        printf(", %d FAILED", tests_failed);
    }
    printf("\n");

    return tests_failed > 0 ? 1 : 0;
}
