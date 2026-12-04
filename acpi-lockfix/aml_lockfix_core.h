/* SPDX-License-Identifier: GPL-2.0-only */
/*
 * Core AML parser, safety validator, and single-method SSDT builder for
 * hp-840g10-acpi-lockfix.
 *
 * Shared between the Linux kernel module and the userspace test suite so
 * every byte of parsing and validation logic is tested under ASan/UBSan
 * against the real firmware DSDT and adversarial inputs.
 */
#ifndef AML_LOCKFIX_CORE_H
#define AML_LOCKFIX_CORE_H

#ifdef __KERNEL__
#include <linux/types.h>
#include <linux/string.h>
#else
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#endif

#define AML_HEADER_LEN         36U
#define AML_METHOD_OP          0x14U
#define AML_METHOD_SERIALIZED  0x08U
#define AML_METHOD_ARGC_MASK   0x07U
#define AML_METHOD_SYNC_MASK   0xF0U

enum aml_lockfix_err {
	AML_OK = 0,
	AML_ERR_BAD_HEADER = 1,
	AML_ERR_WRONG_OEM = 2,
	AML_ERR_BAD_CHECKSUM = 3,
	AML_ERR_NOT_FOUND = 4,
	AML_ERR_AMBIGUOUS = 5,
	AML_ERR_ALREADY_NOT_SERIALIZED = 6,
	AML_ERR_BAD_FLAGS = 7,
	AML_ERR_NO_ECMX_ACQUIRE = 8,
	AML_ERR_CREATES_NAMED_OBJ = 9,
	AML_ERR_UNEXPECTED_OPCODE = 10,
	AML_ERR_TRUNCATED = 11,
	AML_ERR_BUF_TOO_SMALL = 12,
};

struct aml_method_match {
	size_t op_offset;
	size_t flags_offset;
	size_t body_offset;
	size_t body_len;
	u8 flags;
};

struct aml_inspect_result {
	bool acquires_ecmx;
	u16 bad_opcode;
	size_t bad_offset;
};

static inline u32 aml_read_le32(const u8 *p)
{
	return (u32)p[0] | ((u32)p[1] << 8) | ((u32)p[2] << 16) | ((u32)p[3] << 24);
}

static inline void aml_write_le32(u8 *p, u32 v)
{
	p[0] = (u8)(v & 0xFFU);
	p[1] = (u8)((v >> 8) & 0xFFU);
	p[2] = (u8)((v >> 16) & 0xFFU);
	p[3] = (u8)((v >> 24) & 0xFFU);
}

static inline bool aml_is_lead_name_char(u8 c)
{
	return (c >= 'A' && c <= 'Z') || c == '_';
}

static inline bool aml_is_name_char(u8 c)
{
	return aml_is_lead_name_char(c) || (c >= '0' && c <= '9');
}

static inline bool aml_is_valid_nameseg(const u8 *p)
{
	return aml_is_lead_name_char(p[0]) &&
	       aml_is_name_char(p[1]) &&
	       aml_is_name_char(p[2]) &&
	       aml_is_name_char(p[3]);
}

static inline u8 aml_checksum(const u8 *buf, size_t len)
{
	u8 sum = 0;
	size_t i;

	for (i = 0; i < len; i++)
		sum = (u8)(sum + buf[i]);
	return sum;
}

static inline enum aml_lockfix_err aml_verify_dsdt(const u8 *buf, size_t len,
						   const char oem_id[6])
{
	if (!buf || len < AML_HEADER_LEN)
		return AML_ERR_BAD_HEADER;
	if (memcmp(buf, "DSDT", 4) != 0)
		return AML_ERR_BAD_HEADER;
	if (aml_read_le32(buf + 4) != (u32)len)
		return AML_ERR_BAD_HEADER;
	if (oem_id && memcmp(buf + 10, oem_id, 6) != 0)
		return AML_ERR_WRONG_OEM;
	if (aml_checksum(buf, len) != 0)
		return AML_ERR_BAD_CHECKSUM;
	return AML_OK;
}

static inline bool aml_decode_pkg_length(const u8 *buf, size_t buf_len,
					 size_t pos, u32 *out_pkg_len,
					 size_t *out_used)
{
	u8 lead;
	size_t extra, used, k;
	u32 val;

	if (pos >= buf_len)
		return false;
	lead = buf[pos];
	extra = (size_t)(lead >> 6);
	used = 1U + extra;
	if (pos + used > buf_len)
		return false;
	if (extra == 0) {
		val = (u32)(lead & 0x3FU);
	} else {
		/* ACPI spec 20.2.4: bits 4..5 of lead byte must be 0 when extra > 0 */
		if (lead & 0x30U)
			return false;
		val = (u32)(lead & 0x0FU);
		for (k = 0; k < extra; k++)
			val |= ((u32)buf[pos + 1U + k]) << (4U + 8U * k);
	}
	if (val < used || (size_t)val > buf_len - pos)
		return false;
	*out_pkg_len = val;
	*out_used = used;
	return true;
}

static inline bool aml_encode_pkg_length(size_t payload_len, u8 out[4],
					 size_t *out_used)
{
	u32 total;

	if (payload_len + 1U <= 0x3FU) {
		total = (u32)(payload_len + 1U);
		out[0] = (u8)total;
		*out_used = 1U;
		return true;
	}
	if (payload_len + 2U <= 0x0FFFU) {
		total = (u32)(payload_len + 2U);
		out[0] = (u8)(0x40U | (total & 0x0FU));
		out[1] = (u8)((total >> 4) & 0xFFU);
		*out_used = 2U;
		return true;
	}
	if (payload_len + 3U <= 0x0FFFFFU) {
		total = (u32)(payload_len + 3U);
		out[0] = (u8)(0x80U | (total & 0x0FU));
		out[1] = (u8)((total >> 4) & 0xFFU);
		out[2] = (u8)((total >> 12) & 0xFFU);
		*out_used = 3U;
		return true;
	}
	if (payload_len + 4U <= 0x0FFFFFFFU) {
		total = (u32)(payload_len + 4U);
		out[0] = (u8)(0xC0U | (total & 0x0FU));
		out[1] = (u8)((total >> 4) & 0xFFU);
		out[2] = (u8)((total >> 12) & 0xFFU);
		out[3] = (u8)((total >> 20) & 0xFFU);
		*out_used = 4U;
		return true;
	}
	return false;
}

/*
 * Parse an AML NameString starting at buf[pos].
 * Writes the consumed byte length into *out_consumed and the final 4-char
 * NameSeg (or all-zero for NullName) into out_last_seg.
 */
static inline bool aml_parse_namestring(const u8 *buf, size_t len, size_t pos,
					size_t *out_consumed, u8 out_last_seg[4])
{
	size_t p = pos;
	u8 cnt, i;

	memset(out_last_seg, 0, 4);
	if (p >= len)
		return false;

	if (buf[p] == 0x5CU) {
		p++;
	} else {
		while (p < len && buf[p] == 0x5EU)
			p++;
	}
	if (p >= len)
		return false;

	if (buf[p] == 0x00U) {
		/* NullName */
		*out_consumed = (p + 1U) - pos;
		return true;
	}
	if (buf[p] == 0x2EU) {
		/* DualNamePrefix */
		p++;
		if (p + 8U > len)
			return false;
		if (!aml_is_valid_nameseg(buf + p) ||
		    !aml_is_valid_nameseg(buf + p + 4U))
			return false;
		memcpy(out_last_seg, buf + p + 4U, 4);
		*out_consumed = (p + 8U) - pos;
		return true;
	}
	if (buf[p] == 0x2FU) {
		/* MultiNamePrefix */
		if (p + 2U > len)
			return false;
		cnt = buf[p + 1U];
		if (cnt == 0)
			return false;
		p += 2U;
		if ((size_t)cnt * 4U > len - p)
			return false;
		for (i = 0; i < cnt; i++) {
			if (!aml_is_valid_nameseg(buf + p + (size_t)i * 4U))
				return false;
		}
		memcpy(out_last_seg, buf + p + (size_t)(cnt - 1U) * 4U, 4);
		*out_consumed = (p + (size_t)cnt * 4U) - pos;
		return true;
	}
	if (aml_is_lead_name_char(buf[p])) {
		if (p + 4U > len || !aml_is_valid_nameseg(buf + p))
			return false;
		memcpy(out_last_seg, buf + p, 4);
		*out_consumed = (p + 4U) - pos;
		return true;
	}
	return false;
}

/*
 * Locate the unique DefMethod matching 4-char NameSeg `seg4` in a DSDT.
 * Fails closed if 0 or >1 valid DefMethod definitions exist.
 */
static inline enum aml_lockfix_err aml_find_unique_method(
	const u8 *dsdt, size_t dsdt_len, const char seg4[4],
	struct aml_method_match *out)
{
	size_t pos;
	int hits = 0;

	if (!dsdt || dsdt_len < AML_HEADER_LEN || !seg4 || !out)
		return AML_ERR_BAD_HEADER;

	for (pos = AML_HEADER_LEN; pos + 6U < dsdt_len; pos++) {
		u32 pkg_len;
		size_t used, name_off, flags_off, body_off, end_off;

		if (dsdt[pos] != AML_METHOD_OP)
			continue;
		if (!aml_decode_pkg_length(dsdt, dsdt_len, pos + 1U, &pkg_len, &used))
			continue;
		name_off = pos + 1U + used;
		flags_off = name_off + 4U;
		body_off = flags_off + 1U;
		end_off = pos + 1U + (size_t)pkg_len;
		if (body_off >= end_off || end_off > dsdt_len)
			continue;
		if (memcmp(dsdt + name_off, seg4, 4) != 0)
			continue;

		out->op_offset = pos;
		out->flags_offset = flags_off;
		out->body_offset = body_off;
		out->body_len = end_off - body_off;
		out->flags = dsdt[flags_off];
		hits++;
		if (hits > 1)
			return AML_ERR_AMBIGUOUS;
	}

	if (hits == 0)
		return AML_ERR_NOT_FOUND;
	return AML_OK;
}

/*
 * Walk an AML method body fail-closed to verify two invariants:
 *   1. It creates ZERO named objects (safe to run NotSerialized without
 *      AE_ALREADY_EXISTS or ACPICA acpi_ds_auto_serialize_method()).
 *   2. Whether it contains an Acquire(...ECMX) operation.
 */
static inline enum aml_lockfix_err aml_inspect_body(
	const u8 *body, size_t body_len, struct aml_inspect_result *res)
{
	size_t pos = 0;

	memset(res, 0, sizeof(*res));

	while (pos < body_len) {
		u8 op = body[pos];

		/* Zero, One, Ones */
		if (op == 0x00U || op == 0x01U || op == 0xFFU) {
			pos += 1U;
			continue;
		}
		/* Constant prefixes */
		if (op == 0x0AU) { /* BytePrefix */
			if (pos + 2U > body_len)
				return AML_ERR_TRUNCATED;
			pos += 2U;
			continue;
		}
		if (op == 0x0BU) { /* WordPrefix */
			if (pos + 3U > body_len)
				return AML_ERR_TRUNCATED;
			pos += 3U;
			continue;
		}
		if (op == 0x0CU) { /* DWordPrefix */
			if (pos + 5U > body_len)
				return AML_ERR_TRUNCATED;
			pos += 5U;
			continue;
		}
		if (op == 0x0EU) { /* QWordPrefix */
			if (pos + 9U > body_len)
				return AML_ERR_TRUNCATED;
			pos += 9U;
			continue;
		}
		if (op == 0x0DU) { /* StringPrefix */
			pos += 1U;
			while (pos < body_len && body[pos] != 0x00U)
				pos++;
			if (pos >= body_len)
				return AML_ERR_TRUNCATED;
			pos += 1U;
			continue;
		}

		/* Named-object-creating single-byte opcodes: MUST reject */
		if (op == 0x06U || op == 0x08U || op == 0x10U ||
		    op == 0x14U || op == 0x15U ||
		    op == 0x8AU || op == 0x8BU || op == 0x8CU ||
		    op == 0x8DU || op == 0x8FU) {
			res->bad_opcode = op;
			res->bad_offset = pos;
			return AML_ERR_CREATES_NAMED_OBJ;
		}

		/* BufferOp: raw byte payload, skip whole buffer */
		if (op == 0x11U) {
			u32 pkg_len;
			size_t used;

			if (!aml_decode_pkg_length(body, body_len, pos + 1U, &pkg_len, &used))
				return AML_ERR_TRUNCATED;
			pos = pos + 1U + (size_t)pkg_len;
			continue;
		}

		/* Container opcodes with PkgLength: walk inside them */
		if (op == 0x12U || op == 0x13U ||
		    op == 0xA0U || op == 0xA1U || op == 0xA2U) {
			u32 pkg_len;
			size_t used;

			if (!aml_decode_pkg_length(body, body_len, pos + 1U, &pkg_len, &used))
				return AML_ERR_TRUNCATED;
			pos += 1U + used;
			continue;
		}

		/* Extended opcodes (0x5B xx) */
		if (op == 0x5BU) {
			u8 ext;

			if (pos + 2U > body_len)
				return AML_ERR_TRUNCATED;
			ext = body[pos + 1U];

			/* Named-object-creating ExtOps: MUST reject */
			if (ext == 0x01U || ext == 0x02U || ext == 0x13U ||
			    (ext >= 0x80U && ext <= 0x88U)) {
				res->bad_opcode = (u16)(0x5B00U | ext);
				res->bad_offset = pos;
				return AML_ERR_CREATES_NAMED_OBJ;
			}

			if (ext == 0x23U) { /* AcquireOp: SuperName + WordData Timeout */
				size_t consumed;
				u8 last_seg[4];

				pos += 2U;
				if (!aml_parse_namestring(body, body_len, pos,
							  &consumed, last_seg)) {
					res->bad_opcode = 0x5B23U;
					res->bad_offset = pos;
					return AML_ERR_UNEXPECTED_OPCODE;
				}
				if (memcmp(last_seg, "ECMX", 4) == 0)
					res->acquires_ecmx = true;
				pos += consumed;
				if (pos + 2U > body_len)
					return AML_ERR_TRUNCATED;
				pos += 2U; /* 16-bit timeout */
				continue;
			}

			if (ext == 0x32U) { /* FatalOp: Byte Type, DWord Code, TermArg */
				if (pos + 7U > body_len)
					return AML_ERR_TRUNCATED;
				pos += 7U;
				continue;
			}

			/* Known non-creating ExtOps */
			if (ext == 0x12U || ext == 0x1FU || ext == 0x20U ||
			    ext == 0x21U || ext == 0x22U || ext == 0x24U ||
			    ext == 0x25U || ext == 0x26U || ext == 0x27U ||
			    ext == 0x28U || ext == 0x29U || ext == 0x2AU ||
			    ext == 0x30U || ext == 0x31U || ext == 0x33U) {
				pos += 2U;
				continue;
			}

			res->bad_opcode = (u16)(0x5B00U | ext);
			res->bad_offset = pos;
			return AML_ERR_UNEXPECTED_OPCODE;
		}

		/* Local0..7, Arg0..6 */
		if (op >= 0x60U && op <= 0x6EU) {
			pos += 1U;
			continue;
		}

		/* Standard expression / flow single-byte opcodes (Create*Field already rejected) */
		if ((op >= 0x70U && op <= 0x9FU) ||
		    (op >= 0xA3U && op <= 0xA5U) ||
		    op == 0xCCU) {
			pos += 1U;
			continue;
		}

		/* NameString (root, parent, dual, multi, or lead char) */
		if (op == 0x5CU || op == 0x5EU || op == 0x2EU || op == 0x2FU ||
		    aml_is_lead_name_char(op)) {
			size_t consumed;
			u8 last_seg[4];

			if (!aml_parse_namestring(body, body_len, pos,
						  &consumed, last_seg)) {
				res->bad_opcode = op;
				res->bad_offset = pos;
				return AML_ERR_UNEXPECTED_OPCODE;
			}
			pos += consumed;
			continue;
		}

		res->bad_opcode = op;
		res->bad_offset = pos;
		return AML_ERR_UNEXPECTED_OPCODE;
	}

	return AML_OK;
}

/*
 * Build a minimal checksummed ACPI SSDT containing a single DefMethod with a
 * rooted absolute NameString (ready for acpi_install_method()).
 *
 * segs: array of `seg_count` 4-byte ACPI NameSegs, e.g.
 *       {"_SB_", "PC00", "LPCB", "EC0_", "GBAP"} or {"_TZ_", "GFVE"}.
 */
static inline enum aml_lockfix_err aml_build_override_ssdt(
	const char (*segs)[4], size_t seg_count, u8 new_flags,
	const u8 *body, size_t body_len,
	u8 *out_buf, size_t out_cap, size_t *out_len)
{
	u8 name_buf[64];
	size_t name_len = 0;
	u8 pkg_buf[4];
	size_t pkg_used = 0;
	size_t payload_len, total_len, i;
	u8 *p;

	if (!segs || seg_count == 0 || seg_count > 12 || !body || body_len == 0)
		return AML_ERR_BAD_HEADER;

	/* Encode rooted NameString */
	name_buf[name_len++] = 0x5CU; /* '\' */
	if (seg_count == 1U) {
		memcpy(name_buf + name_len, segs[0], 4);
		name_len += 4U;
	} else if (seg_count == 2U) {
		name_buf[name_len++] = 0x2EU; /* DualNamePrefix */
		memcpy(name_buf + name_len, segs[0], 4);
		name_len += 4U;
		memcpy(name_buf + name_len, segs[1], 4);
		name_len += 4U;
	} else {
		name_buf[name_len++] = 0x2FU; /* MultiNamePrefix */
		name_buf[name_len++] = (u8)seg_count;
		for (i = 0; i < seg_count; i++) {
			memcpy(name_buf + name_len, segs[i], 4);
			name_len += 4U;
		}
	}

	payload_len = name_len + 1U + body_len;
	if (!aml_encode_pkg_length(payload_len, pkg_buf, &pkg_used))
		return AML_ERR_BUF_TOO_SMALL;

	total_len = AML_HEADER_LEN + 1U + pkg_used + payload_len;
	if (total_len > out_cap)
		return AML_ERR_BUF_TOO_SMALL;

	memset(out_buf, 0, AML_HEADER_LEN);
	memcpy(out_buf + 0, "SSDT", 4);
	aml_write_le32(out_buf + 4, (u32)total_len);
	out_buf[8] = 2U; /* Revision 2 (64-bit ACPI integers) */
	out_buf[9] = 0U; /* Checksum filled below */
	memcpy(out_buf + 10, "HPFIX ", 6);
	memcpy(out_buf + 16, "LOCKFIX ", 8);
	aml_write_le32(out_buf + 24, 1U); /* OEM Revision */
	memcpy(out_buf + 28, "INTL", 4);
	aml_write_le32(out_buf + 32, 0x20200717U);

	p = out_buf + AML_HEADER_LEN;
	*p++ = AML_METHOD_OP;
	memcpy(p, pkg_buf, pkg_used);
	p += pkg_used;
	memcpy(p, name_buf, name_len);
	p += name_len;
	*p++ = new_flags;
	memcpy(p, body, body_len);

	out_buf[9] = (u8)(0U - aml_checksum(out_buf, total_len));
	*out_len = total_len;
	return AML_OK;
}

#endif /* AML_LOCKFIX_CORE_H */
