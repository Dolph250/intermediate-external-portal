"""Run a slow step (sending e-mail) after the answer has gone back to the visitor."""
import threading


def later(fn, *args, **kw):
    """Send e-mail in the background: the person gets their answer at once, even when the mail
    server is slow or unreachable (the result is printed in the server log)."""
    threading.Thread(target=lambda: fn(*args, **kw), daemon=True).start()
