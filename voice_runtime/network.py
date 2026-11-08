import os


def profile_proxy(config):
    primary = config.get("proxy_env")
    fallback = config.get("proxy_fallback_env")
    proxy = (os.environ.get(primary) if primary else None) or (os.environ.get(fallback) if fallback else None)
    if config.get("require_proxy") and not proxy:
        raise ValueError("missing_voice_proxy")
    return proxy
