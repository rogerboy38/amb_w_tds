"""TASKS-433 item C.8 (decision 498): the fillers of both certificates (COA AMB, COA AMB2) are rows of the table
"Filled By (all)" (`fillers`, child DocType COA Filler). This patch gives each certificate filled before the table
existed its rows: one for each id of its stored text list (`fillers_since_draft`), in the order of the text, then one
for its stored last filler (`filled_by`) when the text does not name that user.

WHICH CERTIFICATES (the count query; the patch prints its result first, and with both counts 0 it reads nothing
else and writes nothing):

    select 'COA AMB' as certificate, count(*) as n from `tabCOA AMB`
     where ifnull(fillers_since_draft, '') != '' or ifnull(filled_by, '') != ''
    union all
    select 'COA AMB2', count(*) from `tabCOA AMB2`
     where ifnull(fillers_since_draft, '') != '' or ifnull(filled_by, '') != '';

that is: every certificate that has a stored text list or a stored last filler. The count is the same at every run
(the patch changes neither column). What a second run has left to do is seen by this query, which is 0 after the
patch for the last fillers (the text cannot be split in SQL):

    select 'COA AMB' as certificate, count(*) as n from `tabCOA AMB` c
     where ifnull(c.filled_by, '') != '' and not exists (
       select 1 from `tabCOA Filler` f where f.parent = c.name and f.parenttype = 'COA AMB'
        and f.parentfield = 'fillers' and lower(f.user) = lower(c.filled_by))
    union all
    select 'COA AMB2', count(*) from `tabCOA AMB2` c
     where ifnull(c.filled_by, '') != '' and not exists (
       select 1 from `tabCOA Filler` f where f.parent = c.name and f.parenttype = 'COA AMB2'
        and f.parentfield = 'fillers' and lower(f.user) = lower(c.filled_by));

HOW A STORED TEXT IS READ (`ids_of`): as TASKS-427 item B.7.1 split it (`t427_fillers_one_per_line`: its `cuts` is
used here, and its separators), against the site's users and never by guessing:

- at line breaks, spaces, tabs, commas and semicolons, and at "|" (review of TASKS-433, finding 6: the rule's own
  reader of the old text, `certificate_rules.filler_words`, separates at "|" too, so the ids of a text "a|b" are
  two rows here, as they are two fillers there; B.7.1's patch is left as shipped);
- a piece that is the id of a User of the site is one id. The id is compared WITHOUT REGARD TO CASE, as the
  database and the rule compare a user's id, and the row is written with the User's own spelling, so that the Link
  holds the real name of the User record (finding 6: an id that differs from a User only in case was listed as
  "no User of this site");
- any other piece that is, in EXACTLY ONE way, several ids of the site's Users written one after the other with
  nothing between them, is those ids;
- any other piece is written into ONE row as it is stored, and the certificate is named in the patch's output:
  under "an id that is no User of this site" when the piece holds at most one "@" (one id, of a user since renamed
  or deleted), under "ids that could not be told apart" when it holds two or more (several ids run together that
  the site's users do not cut in exactly one way). The rule no longer reads a user's id INSIDE another word
  (decision 498), so the users of such a piece are not refused by it until the certificate is corrected.

A PIECE TOO LONG TO BE ONE USER ID (review of TASKS-433, finding 5): a row's `user` is a Link, which holds 140
characters; a longer piece that is not cut into Users (ids run together that the site's users do not cut in exactly
one way) cannot be the id of a User and would stop the migrate with a data-too-long error. Such a piece is NOT
written as a row: it stays in the old text, which the rule still reads by whole words, and the certificate is named
on its own line of the output. The other ids of that certificate are moved as usual.

WHAT A ROW HOLDS: `user` in the User's own spelling when the id is a User of the site, else as stored; `role` empty and `filled_on` empty (NULL): neither was recorded for a filler of
before the table, and the certificate's own creation time is not when that user filled it. `docstatus` is the
certificate's.

HOW IT WRITES: each row is inserted directly (`db_insert` of the row): no save of the certificate (it may be
Approved, shared or cancelled), so no validation, no link check of the row's user, no Version row, and the
certificate's `modified` is not moved. The text field and `filled_by` are read and never written.

RUN AGAIN: a user who has a row on the certificate (compared without regard to case) gets no second one, so a second
run writes nothing. A certificate that already has rows (a fill between the code and the patch) is COMPLETED: the
users it lacks are added after its last row.

A SITE WITHOUT THE COLUMNS OR THE TABLES (a site that never had the text list, or where a table is missing): each
table and column is looked up before it is read; what does not exist is not read, and nothing is written for it.
"""

import re

import frappe
from frappe.utils import cint, cstr

from amb_w_tds.patches.t427_fillers_one_per_line import cuts

DOCTYPES = ("COA AMB", "COA AMB2")
ROW = "COA Filler"
TABLE = "fillers"
TEXT = "fillers_since_draft"
LAST = "filled_by"
NAME = "t433_fillers_to_rows"
# B.7.1's separators (line breaks, spaces, tabs, commas, semicolons) and "|", which the rule's reader of the old
# text separates at too (`certificate_rules.FILLER_LIST_SEPARATORS`).
SEPARATORS = re.compile(r"[\s,;|]+")
# What a Link holds (the framework's length of a varchar column): the longest a User's id can be.
LINK_LENGTH = 140


def spellings(users):
	"""A user id without regard to case -> the id as the User record spells it."""
	return {user.casefold(): user for user in users}


def ids_of(value, users, spelled=None):
	"""-> (the ids of a stored text list, in their order, each once, a User's id in the User's own spelling; the
	pieces of it that are no User of the site and become a row as stored; the pieces too long to be a user id,
	which become no row). `spelled` is `spellings(users)`, when the caller has it."""
	spelled = spellings(users) if spelled is None else spelled
	ids, unknown, too_long = [], [], []
	for piece in SEPARATORS.split(cstr(value)):
		if not piece:
			continue
		if piece.casefold() in spelled:
			ids.append(spelled[piece.casefold()])
			continue
		ways = cuts(piece, users)
		if len(ways) == 1:
			ids.extend(ways[0])
		elif len(piece) > LINK_LENGTH:
			too_long.append(piece)
		else:
			ids.append(piece)
			unknown.append(piece)
	return once(ids), unknown, too_long


def once(ids):
	"""`ids` in their order, each user once (two ids that differ only in case are one user)."""
	kept = {}
	for user in ids:
		kept.setdefault(user.casefold(), user)
	return list(kept.values())


def columns(doctype):
	"""The two source columns that exist on this site for `doctype`; none when its table does not exist."""
	if not frappe.db.table_exists(doctype, cached=False):
		return []
	return [column for column in (TEXT, LAST) if frappe.db.has_column(doctype, column)]


def certificates(doctype):
	"""The certificates of `doctype` that have a stored text list or a stored last filler (the count query's rows)."""
	have = columns(doctype)
	if not have:
		return []
	select = ", ".join(f"`{column}`" if column in have else f"null as `{column}`" for column in (TEXT, LAST))
	where = " or ".join(f"ifnull(`{column}`, '') != ''" for column in have)
	return frappe.db.sql(
		f"select name, docstatus, {select} from `tab{doctype}` where {where} order by name", as_dict=True
	)


def rows_of(doctype):
	"""name of certificate -> its stored filler rows (user, idx), for every certificate of `doctype` that has any."""
	stored = {}
	for row in frappe.db.sql(
		f"select parent, `user`, idx from `tab{ROW}` where parenttype = %s and parentfield = %s order by parent, idx",
		(doctype, TABLE),
		as_dict=True,
	):
		stored.setdefault(row.parent, []).append(row)
	return stored


def execute():
	result = {"found": {}, "certificates": 0, "rows": 0, "no_user": [], "not_told_apart": [], "too_long": []}
	if not frappe.db.table_exists(ROW, cached=False):
		print(f"{NAME}: this site has no table of {ROW}; nothing read, nothing written")
		return result
	found = {doctype: certificates(doctype) for doctype in DOCTYPES}
	result["found"] = {doctype: len(rows) for doctype, rows in found.items()}
	print(
		f"{NAME}: count: "
		+ ", ".join(f"{doctype} {n}" for doctype, n in result["found"].items())
		+ " certificates with a stored list of fillers or a stored last filler"
	)
	if not sum(result["found"].values()):
		print(f"{NAME}: nothing to move; nothing written")
		return result
	users = set(frappe.get_all("User", pluck="name"))
	spelled = spellings(users)
	for doctype, rows in found.items():
		stored = rows_of(doctype) if rows else {}
		for certificate in rows:
			ids, unknown, too_long = ids_of(certificate.get(TEXT), users, spelled)
			last = cstr(certificate.get(LAST)).strip()
			if len(last) > LINK_LENGTH:  # cannot be stored in that column; never a row
				too_long.append(last)
			elif last:
				ids = once([*ids, spelled.get(last.casefold(), last)])
				if last.casefold() not in spelled:
					unknown.append(last)
			label = f"{doctype} {certificate.name}"
			if any(piece.count("@") > 1 for piece in unknown):
				result["not_told_apart"].append(label)
			if any(piece.count("@") <= 1 for piece in unknown):
				result["no_user"].append(label)
			if too_long:
				result["too_long"].append(label)
			have = stored.get(certificate.name, [])
			listed = {cstr(row.user).strip().casefold() for row in have}
			missing = [user for user in ids if user.casefold() not in listed]
			after = max([cint(row.idx) for row in have], default=0)
			for idx, user in enumerate(missing, after + 1):
				frappe.get_doc(
					{
						"doctype": ROW,
						"parent": certificate.name,
						"parenttype": doctype,
						"parentfield": TABLE,
						"idx": idx,
						"docstatus": cint(certificate.docstatus),
						"user": user,
						"role": None,
						"filled_on": None,
					}
				).db_insert()
			result["rows"] += len(missing)
			result["certificates"] += bool(missing)
	print(
		f"{NAME}: {result['rows']} rows written on {result['certificates']} certificates "
		"(role and time empty: not recorded before the table)"
	)
	print(
		f"{NAME}: {len(result['no_user'])} certificates name an id that is no User of this site "
		f"(written as stored): {', '.join(result['no_user']) or 'none'}"
	)
	print(
		f"{NAME}: {len(result['not_told_apart'])} certificates hold ids that could not be told apart "
		"(written as one row, as stored; correct them: the users in such a row are not refused by the rule): "
		f"{', '.join(result['not_told_apart']) or 'none'}"
	)
	print(
		f"{NAME}: {len(result['too_long'])} certificates hold a piece too long to be one user id: left in the old "
		f"list, which the rule still reads by whole words: {', '.join(result['too_long']) or 'none'}"
	)
	return result
