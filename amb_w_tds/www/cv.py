"""Public COA verification endpoint: /cv?t=<token>  (P1.4, T120 §8).

Resolves an opaque per-lot token to the COA's CURRENT shared PDF and 302-redirects to it
(double validation: the scan opens the real document). TASKS-425 item F (decision 435): of the certificates that
carry the token (an amendment keeps its original's), the one in force is shown; a PDF is opened only for a shared
certificate; when every certificate of the token is cancelled the page says "withdrawn". Fail-safe: if the token is unknown or
no reachable shared PDF exists, render a minimal confirmation page (NOT a data dump) instead of
erroring — the printed PDF in hand stays the source of truth. Guest-accessible.
TASKS-426 item A (decision 449): the page prints nothing about who approved a certificate (no name, no title, no
role): the released block ends at the status.
"""
import frappe

no_cache = 1


def get_context(context):
    token = (frappe.form_dict.get("t") or "").strip()
    coa = None
    if token:
        # TASKS-425 item F (decision 435): a token can be carried by a cancelled original and its amendments; the
        # scan shows the certificate in force (`coa_qr.certificate_for_token`), not whichever row the database
        # returns first.
        from amb_w_tds.coa_qr import certificate_for_token

        coa = certificate_for_token(token)

    released = bool(coa) and coa.get("docstatus") == 1
    # every certificate of this token is cancelled: the page says so and opens NO PDF (the safer of the two; before,
    # the shared PDF of a cancelled certificate was opened like that of a certificate in force)
    withdrawn = bool(coa) and coa.get("docstatus") == 2

    if released:
        try:
            from amb_w_tds.coa_qr import shared_pdf_url

            url = shared_pdf_url(coa.name)
        except Exception:
            url = None
        if url:
            # 302 (temporary) so the redirect is NEVER cached — the token must always
            # follow the CURRENT shared PDF, which changes when the COA PDF is re-generated.
            frappe.local.flags.redirect_location = url
            raise frappe.Redirect(302)

    # fail-safe confirmation page (minimal metadata only; never errors, never dumps results)
    context.token = token
    context.coa = coa
    context.released = released
    context.withdrawn = withdrawn
    context.no_cache = 1
    return context
