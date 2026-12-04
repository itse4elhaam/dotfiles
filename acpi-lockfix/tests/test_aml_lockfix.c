#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <stdbool.h>
#include <string.h>

typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef uint64_t u64;

#include "../aml_lockfix_core.h"

static u8 *read_file(const char *path, size_t *out_len)
{
	FILE *f = fopen(path, "rb");
	long sz;
	u8 *buf;

	assert(f != NULL);
	assert(fseek(f, 0, SEEK_END) == 0);
	sz = ftell(f);
	assert(sz > 0);
	assert(fseek(f, 0, SEEK_SET) == 0);
	buf = malloc((size_t)sz);
	assert(buf != NULL);
	assert(fread(buf, 1, (size_t)sz, f) == (size_t)sz);
	fclose(f);
	*out_len = (size_t)sz;
	return buf;
}

static void write_file(const char *path, const u8 *buf, size_t len)
{
	FILE *f = fopen(path, "wb");
	assert(f != NULL);
	assert(fwrite(buf, 1, len, f) == len);
	fclose(f);
}

static void fix_checksum(u8 *tbl, size_t len)
{
	tbl[9] = 0;
	tbl[9] = (u8)(0U - aml_checksum(tbl, len));
}

static void test_pkg_length_roundtrip(void)
{
	size_t cases[] = { 1, 5, 62, 63, 64, 157, 255, 4093, 4094, 4095, 65535, 1048572 };
	size_t i;

	for (i = 0; i < sizeof(cases) / sizeof(cases[0]); i++) {
		u8 buf[4];
		size_t used = 0, dec_used = 0;
		u32 dec_len = 0;
		u8 fake[4 + 1048580];

		assert(aml_encode_pkg_length(cases[i], buf, &used));
		memcpy(fake, buf, used);
		assert(aml_decode_pkg_length(fake, used + cases[i], 0, &dec_len, &dec_used));
		assert(dec_used == used);
		assert(dec_len == used + cases[i]);
	}
	printf("[PASS] test_pkg_length_roundtrip\n");
}

static void test_real_dsdt(const char *dsdt_path, const char *out_dir)
{
	size_t len = 0;
	u8 *dsdt = read_file(dsdt_path, &len);
	struct aml_method_match m;
	struct aml_inspect_result insp;
	u8 ssdt[1024];
	size_t ssdt_len = 0;
	char path_buf[512];

	assert(aml_verify_dsdt(dsdt, len, "HPQOEM") == AML_OK);
	assert(aml_verify_dsdt(dsdt, len, "LENOVO") == AML_ERR_WRONG_OEM);

	/* 1. GBAP */
	{
		const char segs[5][4] = {
			{ '_', 'S', 'B', '_' }, { 'P', 'C', '0', '0' },
			{ 'L', 'P', 'C', 'B' }, { 'E', 'C', '0', '_' },
			{ 'G', 'B', 'A', 'P' }
		};
		assert(aml_find_unique_method(dsdt, len, "GBAP", &m) == AML_OK);
		assert(m.flags == 0x08U);
		assert(m.body_len == 133U);
		assert(aml_inspect_body(dsdt + m.body_offset, m.body_len, &insp) == AML_OK);
		assert(insp.acquires_ecmx == true);
		assert(aml_build_override_ssdt(segs, 5, 0x00U,
					       dsdt + m.body_offset, m.body_len,
					       ssdt, sizeof(ssdt), &ssdt_len) == AML_OK);
		assert(aml_checksum(ssdt, ssdt_len) == 0);
		snprintf(path_buf, sizeof(path_buf), "%s/GBAP_override.aml", out_dir);
		write_file(path_buf, ssdt, ssdt_len);
	}

	/* 2. GFVE */
	{
		const char segs[2][4] = {
			{ '_', 'T', 'Z', '_' }, { 'G', 'F', 'V', 'E' }
		};
		assert(aml_find_unique_method(dsdt, len, "GFVE", &m) == AML_OK);
		assert(m.flags == 0x09U);
		assert(m.body_len == 146U);
		assert(aml_inspect_body(dsdt + m.body_offset, m.body_len, &insp) == AML_OK);
		assert(insp.acquires_ecmx == true);
		assert(aml_build_override_ssdt(segs, 2, 0x01U,
					       dsdt + m.body_offset, m.body_len,
					       ssdt, sizeof(ssdt), &ssdt_len) == AML_OK);
		assert(aml_checksum(ssdt, ssdt_len) == 0);
		snprintf(path_buf, sizeof(path_buf), "%s/GFVE_override.aml", out_dir);
		write_file(path_buf, ssdt, ssdt_len);
	}

	/* 3. EC19 */
	{
		const char segs[5][4] = {
			{ '_', 'S', 'B', '_' }, { 'P', 'C', '0', '0' },
			{ 'L', 'P', 'C', 'B' }, { 'E', 'C', '0', '_' },
			{ 'E', 'C', '1', '9' }
		};
		assert(aml_find_unique_method(dsdt, len, "EC19", &m) == AML_OK);
		assert(m.flags == 0x08U);
		assert(m.body_len == 83U);
		assert(aml_inspect_body(dsdt + m.body_offset, m.body_len, &insp) == AML_OK);
		assert(insp.acquires_ecmx == true);
		assert(aml_build_override_ssdt(segs, 5, 0x00U,
					       dsdt + m.body_offset, m.body_len,
					       ssdt, sizeof(ssdt), &ssdt_len) == AML_OK);
		assert(aml_checksum(ssdt, ssdt_len) == 0);
		snprintf(path_buf, sizeof(path_buf), "%s/EC19_override.aml", out_dir);
		write_file(path_buf, ssdt, ssdt_len);
	}

	/* 4. Negative check on REAL EC23 (uses CreateDWordField/CreateByteField): MUST reject! */
	{
		assert(aml_find_unique_method(dsdt, len, "EC23", &m) == AML_OK);
		assert(aml_inspect_body(dsdt + m.body_offset, m.body_len, &insp) == AML_ERR_CREATES_NAMED_OBJ);
		assert(insp.bad_opcode == 0x8AU); /* CreateDWordField */
	}

	/* 5. Negative check on REAL PWUP (does NOT acquire ECMX) */
	{
		assert(aml_find_unique_method(dsdt, len, "PWUP", &m) == AML_OK);
		assert(aml_inspect_body(dsdt + m.body_offset, m.body_len, &insp) == AML_OK);
		assert(insp.acquires_ecmx == false);
	}

	/* 6. Mutated DSDT checksum error */
	dsdt[100] ^= 0x01U;
	assert(aml_verify_dsdt(dsdt, len, "HPQOEM") == AML_ERR_BAD_CHECKSUM);
	dsdt[100] ^= 0x01U;

	/* 7. Already NotSerialized check */
	assert(aml_find_unique_method(dsdt, len, "GBAP", &m) == AML_OK);
	dsdt[m.flags_offset] = 0x00U;
	fix_checksum(dsdt, len);
	assert(aml_verify_dsdt(dsdt, len, "HPQOEM") == AML_OK);
	assert(aml_find_unique_method(dsdt, len, "GBAP", &m) == AML_OK);
	assert((m.flags & AML_METHOD_SERIALIZED) == 0);

	free(dsdt);
	printf("[PASS] test_real_dsdt (GBAP, GFVE, EC19 accepted; EC23 rejected; PWUP non-ECMX detected)\n");
}

static void test_adversarial_aml(void)
{
	struct aml_inspect_result insp;

	/* BytePrefix 0x0A 0x08 (0x08 is an integer literal, NOT NameOp!): MUST NOT false-positive */
	{
		const u8 body[] = {
			0x70, 0x0A, 0x08, 0x60,             /* Local0 = 0x08 */
			0x5B, 0x23, 'E', 'C', 'M', 'X', 0xFF, 0xFF,
			0x5B, 0x27, 'E', 'C', 'M', 'X',
			0xA4, 0x60                          /* Return (Local0) */
		};
		assert(aml_inspect_body(body, sizeof(body), &insp) == AML_OK);
		assert(insp.acquires_ecmx == true);
	}

	/* NameOp 0x08 inside an If block: MUST reject */
	{
		const u8 body[] = {
			0xA0, 0x09, 0x01,                   /* If (One) { */
			0x08, 'F', 'O', 'O', '0', 0x00,     /*   Name (FOO0, Zero) */
			0xA4, 0x00
		};
		assert(aml_inspect_body(body, sizeof(body), &insp) == AML_ERR_CREATES_NAMED_OBJ);
		assert(insp.bad_opcode == 0x08U);
	}

	/* CreateField (0x5B 0x13): MUST reject */
	{
		const u8 body[] = {
			0x5B, 0x13, 0x60, 0x00, 0x01, 'F', 'L', 'D', '0'
		};
		assert(aml_inspect_body(body, sizeof(body), &insp) == AML_ERR_CREATES_NAMED_OBJ);
		assert(insp.bad_opcode == 0x5B13U);
	}

	/* OperationRegion (0x5B 0x80): MUST reject */
	{
		const u8 body[] = {
			0x5B, 0x80, 'R', 'E', 'G', '0', 0x03, 0x00, 0x01
		};
		assert(aml_inspect_body(body, sizeof(body), &insp) == AML_ERR_CREATES_NAMED_OBJ);
		assert(insp.bad_opcode == 0x5B80U);
	}

	/* Buffer containing 0x08 byte (raw data, NOT NameOp): MUST NOT false-positive */
	{
		const u8 body[] = {
			0x70, 0x11, 0x05, 0x0A, 0x02, 0x08, 0x8A, 0x60,
			0xA4, 0x60
		};
		assert(aml_inspect_body(body, sizeof(body), &insp) == AML_OK);
		assert(insp.acquires_ecmx == false);
	}

	/* Duplicate method definition in synthetic DSDT: MUST return AMBIGUOUS */
	{
		u8 synth[128];
		struct aml_method_match m;
		size_t pos = AML_HEADER_LEN;

		memset(synth, 0, sizeof(synth));
		memcpy(synth, "DSDT", 4);
		memcpy(synth + 10, "HPQOEM", 6);
		/* Method 1: GBAP */
		synth[pos++] = 0x14; synth[pos++] = 0x08;
		memcpy(synth + pos, "GBAP", 4); pos += 4;
		synth[pos++] = 0x08; synth[pos++] = 0xA4; synth[pos++] = 0x01;
		/* Method 2: GBAP */
		synth[pos++] = 0x14; synth[pos++] = 0x08;
		memcpy(synth + pos, "GBAP", 4); pos += 4;
		synth[pos++] = 0x08; synth[pos++] = 0xA4; synth[pos++] = 0x01;
		aml_write_le32(synth + 4, (u32)pos);
		fix_checksum(synth, pos);

		assert(aml_verify_dsdt(synth, pos, "HPQOEM") == AML_OK);
		assert(aml_find_unique_method(synth, pos, "GBAP", &m) == AML_ERR_AMBIGUOUS);
	}

	printf("[PASS] test_adversarial_aml\n");
}

int main(int argc, char **argv)
{
	if (argc != 3) {
		fprintf(stderr, "Usage: %s <dsdt.aml> <out_dir>\n", argv[0]);
		return 2;
	}
	test_pkg_length_roundtrip();
	test_real_dsdt(argv[1], argv[2]);
	test_adversarial_aml();
	printf("ALL C CORE TESTS PASSED\n");
	return 0;
}
