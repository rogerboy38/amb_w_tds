"""TASKS-427 item B.7.1 (decision 471): "Filled By (all)" (`fillers_since_draft`, both certificates) is stored one
user id per line. This patch splits the values that are stored otherwise.

WHICH ROWS (the count query; `PATTERN` is the same expression the patch selects by):

    select 'COA AMB' as certificate, count(*) as n from `tabCOA AMB`
     where fillers_since_draft regexp '@[^\\\\n]*@|[ \\\\t,;]'
    union all
    select 'COA AMB2', count(*) from `tabCOA AMB2`
     where fillers_since_draft regexp '@[^\\\\n]*@|[ \\\\t,;]';

that is: a line that holds two "@" (two e-mail ids on one line, with or without something between them), or a
space, a tab, a comma or a semicolon anywhere in the value. When both counts are 0 the patch reads nothing else and
writes nothing.

WHAT THE COUNT DOES NOT SEE (review of TASKS-427, finding 9; the patch prints it as `NOT_SEEN`): a value in which
an id that has no "@" (such as "Administrator") is written together with another id, with nothing between them.
Such a line holds at most one "@" and none of the separators, so it is not selected, not counted and not split,
although `one_per_line` would split it. A count of 0 therefore says nothing about such values. Since TASKS-433
item C.8 (decision 498) the rule no longer reads a user's id inside another word; the patch that follows this one,
`t433_fillers_to_rows`, reads every stored value (not only the ones counted here), splits such a value against the
site's users into one row per id, and names the certificate whose value it cannot split.

HOW A VALUE IS SPLIT (`one_per_line`), never by guessing:

- at line breaks, spaces, tabs, commas and semicolons (a user id contains none of them);
- a piece that is the id of a User of the site is kept as it is;
- any other piece is split only when it is, in EXACTLY ONE way, several ids of the site's Users written one after
  the other with nothing between them;
- a piece that cannot be split so and holds at most one "@" is one id (of a user who no longer exists) and is kept;
- a piece with two or more "@" that cannot be split in exactly one way (an id that is no User, or two ways to cut
  it) is not touched: the WHOLE value of that certificate is left as it is, and the certificate is counted and
  named in the patch's output.

The write is `db.set_value(..., update_modified=False)` on that one column: no save of the certificate (it may be
Approved, shared or cancelled), no Version row, `modified` unchanged. Running it again finds only the values it
left. The order of the ids is kept; an id that appears twice is kept once.
"""

import re

import frappe
from frappe.utils import cstr

FIELD = "fillers_since_draft"
DOCTYPES = ("COA AMB", "COA AMB2")
PATTERN = r"@[^\n]*@|[ \t,;]"
SEPARATORS = re.compile(r"[\s,;]+")
# what the installer must know about the count, printed at every run
NOT_SEEN = (
	't427_fillers_one_per_line: not selected and not counted: a value in which an id without "@" is written '
	"together with another id, with nothing between them"
)


def cuts(piece, users, limit=2):
	"""The ways (at most `limit`) to write `piece` as ids of `users` one after the other."""
	found, dead = [], set()

	def walk(start, parts):
		if start == len(piece):
			found.append(list(parts))
			return True
		reached = False
		for end in range(start + 1, len(piece) + 1):
			if len(found) >= limit:
				return True
			if end not in dead and piece[start:end] in users:
				reached = walk(end, [*parts, piece[start:end]]) or reached
		if not reached:
			dead.add(start)
		return reached

	walk(0, [])
	return found


def one_per_line(value, users):
	"""-> the value with one user id per line, or None when a piece of it cannot be split safely."""
	ids = []
	for piece in SEPARATORS.split(cstr(value)):
		if not piece:
			continue
		if piece in users:
			ids.append(piece)
			continue
		ways = cuts(piece, users)
		if len(ways) == 1:
			ids.extend(ways[0])
		elif not ways and piece.count("@") <= 1:
			ids.append(piece)
		else:
			return None
	return "\n".join(dict.fromkeys(ids))


def rows(doctype):
	"""The certificates of `doctype` whose stored list is not one id per line (the count query's rows)."""
	if not frappe.db.has_column(doctype, FIELD):
		return []
	return frappe.db.sql(
		f"select name, `{FIELD}` as fillers from `tab{doctype}` where `{FIELD}` regexp %s order by name",
		(PATTERN,),
		as_dict=True,
	)


def execute():
	found = {doctype: rows(doctype) for doctype in DOCTYPES}
	result = {"found": sum(len(r) for r in found.values()), "split": 0, "left": []}
	if not result["found"]:
		print(
			"t427_fillers_one_per_line: 0 certificates with a list that is not one id per line; nothing written"
		)
		print(NOT_SEEN)
		return result
	users = set(frappe.get_all("User", pluck="name"))
	for doctype, certificates in found.items():
		for row in certificates:
			split = one_per_line(row.fillers, users)
			if split is None:
				result["left"].append(f"{doctype} {row.name}")
			elif split != cstr(row.fillers):
				frappe.db.set_value(doctype, row.name, FIELD, split, update_modified=False)
				result["split"] += 1
	print(
		f"t427_fillers_one_per_line: {result['found']} found, {result['split']} split, "
		f"{len(result['left'])} left as they are (cannot be split safely): {', '.join(result['left']) or 'none'}"
	)
	print(NOT_SEEN)
	return result
