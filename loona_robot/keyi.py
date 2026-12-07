"""KEYi account sign-in for the local setup wizard."""

from contextlib import closing
import hashlib
import http.client
import json
from pathlib import Path
import ssl
import time
from urllib.parse import urlencode

from loona_robot.setup import SetupError


REGION_HOSTS = {
    "EU": "euloona.keyirobot.cn",
    "US": "usloona.keyirobot.cn",
    "JP": "jploona.keyirobot.cn",
    "CN": "bjloona.keyirobot.cn",
}
APP_VERSION = "3.0.1"
MAX_RESPONSE = 1_048_576
MAX_SIGNING_VALUE_BYTES = 1024


def _load_signing_value(client_key):
    path = Path(client_key).with_name("keyi-signing.key")
    try:
        with path.open("rb") as source:
            data = source.read(MAX_SIGNING_VALUE_BYTES + 1)
        if len(data) > MAX_SIGNING_VALUE_BYTES:
            raise ValueError
        value = data.decode("ascii").strip()
        if not value or not value.isprintable():
            raise ValueError
    except (OSError, ValueError):
        raise SetupError(
            "keyi_signing_key",
            "Put the KEYi signing value in keyi-signing.key next to the TLS client key, "
            "or select a saved account profile.",
        ) from None
    return value


def account_profile(email, password, region, *, ca, client_cert, client_key):
    if region not in REGION_HOSTS or not email or not password:
        raise SetupError("login_failed", "Enter the KEYi region, email address and password.")
    signing_value = _load_signing_value(client_key)
    host = REGION_HOSTS[region]
    timestamp = int(time.time())
    arguments = json.dumps({
        "email": email,
        "password": password,
        "lan": "en",
        "plat": "android",
        "app_version": APP_VERSION,
        "api_version": "1",
        "region": region,
        "time_stamp": timestamp,
        "os_version": "33 13",
        "app_device": "loona-bridge",
        "uuid": "loona-bridge-0001",
        "time_zone": -5,
        "sn_all": "",
        "version_type": "app_googleRelease",
        "issue_plat": 1,
    }, separators=(",", ":"))
    # The login protocol requires MD5 for this field. TLS protects the request.
    token = hashlib.md5(f"{timestamp}{signing_value}{timestamp}{arguments}".encode(),
                        usedforsecurity=False).hexdigest()
    body = urlencode({"param": json.dumps({"app_token": token, "arg": arguments},
                                         separators=(",", ":"))}).encode()

    try:
        context = ssl.create_default_context(cafile=str(ca))
        # Match the existing Loona trust chain while retaining hostname validation.
        context.verify_flags &= ~ssl.VERIFY_X509_STRICT
        context.load_cert_chain(client_cert, client_key)
    except OSError:
        raise SetupError("device_tls", "Could not load the TLS files for KEYi sign-in.") from None

    rejected = "KEYi sign-in failed or the account has no robot."
    try:
        with closing(http.client.HTTPSConnection(host, context=context, timeout=25)) as connection:
            connection.request("POST", "/api/v1/user/login", body=body, headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "User-Agent": f"com.keyitech.cutedogbot/{APP_VERSION}",
            })
            response = connection.getresponse()
            if response.status >= 500 or response.status == 429:
                raise SetupError("keyi_unavailable", "The KEYi sign-in service is temporarily unavailable.")
            if response.status != 200:
                raise SetupError("login_failed", rejected)
            payload = response.read(MAX_RESPONSE + 1)
    except (OSError, http.client.HTTPException):
        raise SetupError("keyi_unavailable", "Could not establish a connection to KEYi.") from None

    try:
        if len(payload) > MAX_RESPONSE:
            raise ValueError
        result = json.loads(payload)
        if result["result"] != 200:
            raise ValueError
        account = result["data"]["user_info"]
        if not account.get("robot_info"):
            raise ValueError
        user_id = int(account["user_id"])
        guide = int(account.get("finish_guide") or 0)
        if user_id <= 0:
            raise ValueError
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError, RecursionError):
        raise SetupError("login_failed", rejected) from None
    return {"user_id": user_id, "host": host, "guide": 50 if 0 < guide < 50 else guide}
