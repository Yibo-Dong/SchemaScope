import traceback


def result(status, kind=None, **extra):
    out = {"status": status, "kind": kind}
    out.update(extra)
    return out


def exc_info(exc):
    return {"type": type(exc).__name__, "module": type(exc).__module__, "message": str(exc)[:4000],
            "traceback": "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))[-6000:]}
