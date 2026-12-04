// SPDX-License-Identifier: GPL-2.0-only
/*
 * hp_840g10_acpi_lockfix - Fix HP EliteBook 840 G10 (board 8B41) ACPI ECMX
 * AB-BA mutex deadlocks at boot using Linux's official acpi_install_method().
 *
 * Root cause (confirmed across DSDT + all 29 SSDTs on V70 BIOS 01.11.00 and
 * 01.13.01):
 *   Three Serialized DSDT methods acquire EC0.ECMX while holding their own
 *   implicit method mutex, while other AML methods call them while already
 *   holding EC0.ECMX:
 *     1. \_SB.PC00.LPCB.EC0.GBAP  (called under ECMX by _Q08, _Q09, IETM.ODVP)
 *     2. \_TZ.GFVE                (called under ECMX by WMIV.GTMD)
 *     3. \_SB.PC00.LPCB.EC0.EC19  (called under ECMX by BTST, GBTI)
 *
 *   None of the three methods creates any named ACPI object, so clearing the
 *   Serialized flag (0x08) is safe and breaks 100% of the lock cycles around
 *   EC0.ECMX without copying the 338 KB DSDT or caching BIOS physical RAM
 *   addresses across boots or firmware updates.
 */
#define pr_fmt(fmt) "hp_840g10_acpi_lockfix: " fmt

#include <linux/acpi.h>
#include <linux/dmi.h>
#include <linux/init.h>
#include <linux/kobject.h>
#include <linux/ktime.h>
#include <linux/module.h>
#include <linux/slab.h>
#include <linux/sysfs.h>

#include "aml_lockfix_core.h"

#define LOCKFIX_VERSION "1.0.0"
#define LOCKFIX_LATE_BOOT_SECS 120

static bool dry_run;
module_param(dry_run, bool, 0444);
MODULE_PARM_DESC(dry_run, "Validate DSDT and build overrides without installing them");

static bool allow_late_load;
module_param(allow_late_load, bool, 0444);
MODULE_PARM_DESC(allow_late_load,
		 "Allow patching after 120s uptime (unsafe if GBAP is currently deadlocked)");

static bool skip_gbap;
module_param(skip_gbap, bool, 0444);
MODULE_PARM_DESC(skip_gbap, "Skip patching GBAP (only patch GFVE and EC19)");

struct lockfix_target {
	const char *acpi_path;
	const char seg4[4];
	const char (*path_segs)[4];
	size_t seg_count;
	u8 expected_args;
	char outcome[64];
	u8 old_flags;
	u8 new_flags;
	size_t body_len;
};

static const char gbap_segs[][4] = {
	{ '_', 'S', 'B', '_' },
	{ 'P', 'C', '0', '0' },
	{ 'L', 'P', 'C', 'B' },
	{ 'E', 'C', '0', '_' },
	{ 'G', 'B', 'A', 'P' },
};

static const char gfve_segs[][4] = {
	{ '_', 'T', 'Z', '_' },
	{ 'G', 'F', 'V', 'E' },
};

static const char ec19_segs[][4] = {
	{ '_', 'S', 'B', '_' },
	{ 'P', 'C', '0', '0' },
	{ 'L', 'P', 'C', 'B' },
	{ 'E', 'C', '0', '_' },
	{ 'E', 'C', '1', '9' },
};

static struct lockfix_target targets[] = {
	{
		.acpi_path = "\\_SB.PC00.LPCB.EC0.GBAP",
		.seg4 = { 'G', 'B', 'A', 'P' },
		.path_segs = gbap_segs,
		.seg_count = ARRAY_SIZE(gbap_segs),
		.expected_args = 0,
		.outcome = "uninitialized",
	},
	{
		.acpi_path = "\\_TZ.GFVE",
		.seg4 = { 'G', 'F', 'V', 'E' },
		.path_segs = gfve_segs,
		.seg_count = ARRAY_SIZE(gfve_segs),
		.expected_args = 1,
		.outcome = "uninitialized",
	},
	{
		.acpi_path = "\\_SB.PC00.LPCB.EC0.EC19",
		.seg4 = { 'E', 'C', '1', '9' },
		.path_segs = ec19_segs,
		.seg_count = ARRAY_SIZE(ec19_segs),
		.expected_args = 0,
		.outcome = "uninitialized",
	},
};

static char global_status[512] = "uninitialized\n";
static u32 recorded_dsdt_len;
static u32 recorded_dsdt_oem_rev;
static u64 recorded_boot_secs;

static const struct dmi_system_id hp_840g10_dmi_table[] __initconst = {
	{
		.ident = "HP EliteBook 840 G10 (8B41)",
		.matches = {
			DMI_EXACT_MATCH(DMI_SYS_VENDOR, "HP"),
			DMI_EXACT_MATCH(DMI_BOARD_NAME, "8B41"),
		},
	},
	{ }
};

static ssize_t status_show(struct kobject *kobj, struct kobj_attribute *attr,
			   char *buf)
{
	return sysfs_emit(buf, "%s", global_status);
}

static struct kobj_attribute status_attr = __ATTR_RO(status);
static struct kobject *lockfix_kobj;

static void format_global_status(const char *summary)
{
	size_t i;
	int off = 0;
	const char *bios = dmi_get_system_info(DMI_BIOS_VERSION);

	off += scnprintf(global_status + off, sizeof(global_status) - off,
			 "version=%s summary=%s bios=%s dsdt_len=%u oem_rev=%u loaded_at_s=%llu dry_run=%d\n",
			 LOCKFIX_VERSION, summary, bios ? bios : "?",
			 recorded_dsdt_len, recorded_dsdt_oem_rev,
			 (unsigned long long)recorded_boot_secs, dry_run ? 1 : 0);

	for (i = 0; i < ARRAY_SIZE(targets); i++) {
		off += scnprintf(global_status + off, sizeof(global_status) - off,
				 "%s status=%s old_flags=0x%02x new_flags=0x%02x body_len=%zu\n",
				 targets[i].acpi_path, targets[i].outcome,
				 targets[i].old_flags, targets[i].new_flags,
				 targets[i].body_len);
	}
}

static int patch_one_target(const u8 *dsdt, size_t dsdt_len,
			    struct lockfix_target *t)
{
	acpi_handle handle = NULL;
	acpi_status st;
	struct aml_method_match match;
	struct aml_inspect_result insp;
	enum aml_lockfix_err err;
	u8 new_flags;
	u8 *ssdt_buf;
	size_t ssdt_cap, ssdt_len = 0;

	if (skip_gbap && memcmp(t->seg4, "GBAP", 4) == 0) {
		strscpy(t->outcome, "skipped_by_param", sizeof(t->outcome));
		pr_info("%s: skipped (skip_gbap=1)\n", t->acpi_path);
		return 0;
	}

	st = acpi_get_handle(NULL, t->acpi_path, &handle);
	if (ACPI_FAILURE(st)) {
		snprintf(t->outcome, sizeof(t->outcome), "missing_handle_%u", st);
		pr_warn("%s: acpi_get_handle failed (0x%x), skipping\n",
			t->acpi_path, st);
		return -ENOENT;
	}

	err = aml_find_unique_method(dsdt, dsdt_len, t->seg4, &match);
	if (err != AML_OK) {
		snprintf(t->outcome, sizeof(t->outcome), "find_err_%d", err);
		pr_warn("%s: unique DSDT method lookup failed (err=%d), skipping\n",
			t->acpi_path, err);
		return -EINVAL;
	}

	t->old_flags = match.flags;
	t->body_len = match.body_len;

	if ((match.flags & AML_METHOD_ARGC_MASK) != t->expected_args ||
	    (match.flags & AML_METHOD_SYNC_MASK) != 0) {
		snprintf(t->outcome, sizeof(t->outcome), "unexpected_flags_0x%02x",
			 match.flags);
		pr_warn("%s: unexpected method flags 0x%02x (expected args=%u sync=0), skipping\n",
			t->acpi_path, match.flags, t->expected_args);
		return -EINVAL;
	}

	if (!(match.flags & AML_METHOD_SERIALIZED)) {
		t->new_flags = match.flags;
		strscpy(t->outcome, "already_not_serialized", sizeof(t->outcome));
		pr_info("%s: already NotSerialized (flags=0x%02x) - BIOS fixed?\n",
			t->acpi_path, match.flags);
		return 0;
	}

	err = aml_inspect_body(dsdt + match.body_offset, match.body_len, &insp);
	if (err != AML_OK) {
		snprintf(t->outcome, sizeof(t->outcome), "unsafe_aml_err_%d_op_0x%x",
			 err, insp.bad_opcode);
		pr_warn("%s: AML safety check failed (err=%d opcode=0x%x at +%zu), refusing\n",
			t->acpi_path, err, insp.bad_opcode, insp.bad_offset);
		return -EINVAL;
	}

	if (!insp.acquires_ecmx) {
		strscpy(t->outcome, "no_ecmx_acquire", sizeof(t->outcome));
		pr_warn("%s: body no longer acquires ECMX, refusing\n",
			t->acpi_path);
		return -EINVAL;
	}

	new_flags = (u8)(match.flags & ~AML_METHOD_SERIALIZED);
	t->new_flags = new_flags;

	ssdt_cap = AML_HEADER_LEN + 80U + match.body_len;
	ssdt_buf = kzalloc(ssdt_cap, GFP_KERNEL);
	if (!ssdt_buf) {
		strscpy(t->outcome, "nomem", sizeof(t->outcome));
		return -ENOMEM;
	}

	err = aml_build_override_ssdt(t->path_segs, t->seg_count, new_flags,
				      dsdt + match.body_offset, match.body_len,
				      ssdt_buf, ssdt_cap, &ssdt_len);
	if (err != AML_OK) {
		kfree(ssdt_buf);
		snprintf(t->outcome, sizeof(t->outcome), "build_err_%d", err);
		pr_err("%s: failed to build SSDT override (err=%d)\n",
		       t->acpi_path, err);
		return -EINVAL;
	}

	if (dry_run) {
		kfree(ssdt_buf);
		strscpy(t->outcome, "dry_run_ok", sizeof(t->outcome));
		pr_info("%s: dry_run valid (flags 0x%02x -> 0x%02x, body=%zuB, ssdt=%zuB)\n",
			t->acpi_path, match.flags, new_flags, match.body_len,
			ssdt_len);
		return 0;
	}

	/* At fresh boot, flush any queued ACPI notifications before replacing method.
	 * Skip on late loads so a wedged kacpi_notify queue cannot block the call. */
	if (recorded_boot_secs <= LOCKFIX_LATE_BOOT_SECS)
		acpi_os_wait_events_complete();

	st = acpi_install_method(ssdt_buf);
	kfree(ssdt_buf);

	if (ACPI_FAILURE(st)) {
		snprintf(t->outcome, sizeof(t->outcome), "install_failed_0x%x", st);
		pr_err("%s: acpi_install_method failed (0x%x)\n",
		       t->acpi_path, st);
		return -EIO;
	}

	strscpy(t->outcome, "patched", sizeof(t->outcome));
	pr_info("%s: patched NotSerialized (flags 0x%02x -> 0x%02x, body=%zuB)\n",
		t->acpi_path, match.flags, new_flags, match.body_len);
	return 0;
}

static int __init hp_840g10_acpi_lockfix_init(void)
{
	struct acpi_table_header *dsdt_hdr = NULL;
	acpi_status st;
	enum aml_lockfix_err err;
	size_t i;
	int patched = 0, already = 0, errors = 0;

	if (!dmi_check_system(hp_840g10_dmi_table)) {
		pr_info("not an HP EliteBook 840 G10 (board 8B41), exiting\n");
		return -ENODEV;
	}

	recorded_boot_secs = (u64)ktime_get_boottime_seconds();

	if (!dry_run && recorded_boot_secs > LOCKFIX_LATE_BOOT_SECS &&
	    !allow_late_load) {
		pr_warn("refusing late load at uptime %llus without allow_late_load=1 (load at boot/initramfs to avoid replacing an active deadlocked GBAP)\n",
			(unsigned long long)recorded_boot_secs);
		return -EBUSY;
	}

	st = acpi_get_table(ACPI_SIG_DSDT, 0, &dsdt_hdr);
	if (ACPI_FAILURE(st) || !dsdt_hdr) {
		pr_err("acpi_get_table(DSDT) failed (0x%x)\n", st);
		return -ENOENT;
	}

	recorded_dsdt_len = dsdt_hdr->length;
	recorded_dsdt_oem_rev = dsdt_hdr->oem_revision;

	err = aml_verify_dsdt((const u8 *)dsdt_hdr, dsdt_hdr->length, "HPQOEM");
	if (err != AML_OK) {
		pr_err("DSDT verification failed (err=%d, len=%u, oem=%.6s)\n",
		       err, dsdt_hdr->length, dsdt_hdr->oem_id);
		acpi_put_table(dsdt_hdr);
		return -EINVAL;
	}

	for (i = 0; i < ARRAY_SIZE(targets); i++) {
		int rc = patch_one_target((const u8 *)dsdt_hdr,
					  dsdt_hdr->length, &targets[i]);
		if (rc < 0)
			errors++;
		else if (strcmp(targets[i].outcome, "patched") == 0)
			patched++;
		else if (strcmp(targets[i].outcome, "already_not_serialized") == 0)
			already++;
	}

	acpi_put_table(dsdt_hdr);

	if (dry_run)
		format_global_status("dry_run");
	else if (errors == 0 && patched + already == (int)ARRAY_SIZE(targets))
		format_global_status(patched > 0 ? "active" : "not_needed_bios_fixed");
	else if (errors == 0)
		format_global_status("partial");
	else
		format_global_status("degraded");

	lockfix_kobj = kobject_create_and_add("hp_840g10_acpi_lockfix",
					      kernel_kobj);
	if (lockfix_kobj) {
		if (sysfs_create_file(lockfix_kobj, &status_attr.attr))
			pr_warn("failed to create sysfs status file\n");
	}

	pr_info("done: patched=%d already_fixed=%d errors=%d (bios=%s)\n",
		patched, already, errors,
		dmi_get_system_info(DMI_BIOS_VERSION) ?: "?");
	return 0;
}

static void __exit hp_840g10_acpi_lockfix_exit(void)
{
	if (lockfix_kobj) {
		sysfs_remove_file(lockfix_kobj, &status_attr.attr);
		kobject_put(lockfix_kobj);
		lockfix_kobj = NULL;
	}
	pr_info("unloaded (ACPI method overrides remain active until reboot)\n");
}

module_init(hp_840g10_acpi_lockfix_init);
module_exit(hp_840g10_acpi_lockfix_exit);

MODULE_LICENSE("GPL");
MODULE_AUTHOR("Elhaam (diagnosed and authored for HP EliteBook 840 G10 / 8B41)");
MODULE_DESCRIPTION("Fix HP EliteBook 840 G10 ACPI ECMX/GBAP/GFVE/EC19 mutex deadlocks via acpi_install_method");
MODULE_VERSION(LOCKFIX_VERSION);
