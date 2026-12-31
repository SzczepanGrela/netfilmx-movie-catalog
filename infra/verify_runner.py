"""Verify the protected runner route without accepting a deployment token."""
import http.client
import os
import sys
import urllib.request

from infra import coolify_release as release


def verify(base_url: str, public_url: str, revision: str) -> None:
    if public_url.rstrip("/") != "https://netfilmx.grela.dev":
        raise release.ReleaseError("Unexpected public target")
    origin = release.coolify_origin(base_url)
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}), release.NoRedirect()
    )
    with opener.open(f"{origin}/api/health", timeout=8) as response:
        if response.status != 200 or response.read(32).strip() != b"OK":
            raise release.ReleaseError("Unexpected private health response")
    print("Private health check passed.")
    release.check_public_release(public_url, revision)
    print("Public release verified.")


def main() -> int:
    try:
        verify(os.environ["COOLIFY_URL"], os.environ["PRODUCTION_URL"], os.environ["REVISION"])
    except (KeyError, OSError, ValueError, http.client.HTTPException, release.ReleaseError):
        print("Runner verification failed. Check connectivity and active revision.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
