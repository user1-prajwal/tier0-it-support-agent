"""Headers sent with every page of the static UI. Plain data, so a test can read it.

The Content-Security-Policy is the second line of defence for the rule "text from the model or a
document is inserted with textContent, never innerHTML" (BRIEF section 11). If a page ever did
insert markup by mistake, the browser would still refuse to run an inline script, load another
site's script, or send data anywhere but this server.
"""

CONTENT_SECURITY_POLICY = "; ".join(
    [
        "default-src 'none'",
        "script-src 'self'",  # our own files only: no inline script, no eval
        "style-src 'self'",  # our own stylesheet only: no inline style
        "connect-src 'self'",  # fetch() may only call this server
        "img-src 'self' data:",
        "base-uri 'none'",
        "form-action 'self'",
        "frame-ancestors 'none'",  # the pages cannot be put in someone else's frame
    ]
)

SECURITY_HEADERS = {
    "Content-Security-Policy": CONTENT_SECURITY_POLICY,
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-cache",  # a demo: always pick up the latest page after an edit
}