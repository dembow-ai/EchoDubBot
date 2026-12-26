#!/usr/bin/env python3
"""Patch streamrip's Tidal client for WAF-blocked environments.

Tidal's auth.tidal.com sits behind a CloudFront WAF that rejects requests
whose Authorization header carries the well-known streamrip client secret.
Sending the credentials in the POST body (client_secret_post, an OAuth
standard method) passes the WAF and Tidal accepts it. This script rewrites
the installed client's /token and /device_authorization calls accordingly.

Idempotent: runs before the bot service starts on every deploy.
"""
from __future__ import annotations

import glob
import sys

TARGETS = glob.glob(
    "/root/apps/streamrip/.venv/lib/python3*/site-packages/streamrip/client/tidal.py"
)
if not TARGETS:
    print("streamrip tidal client not found")
    sys.exit(0)

path = TARGETS[0]
src = open(path, encoding="utf-8").read()

if 'SECRET_IN_BODY' in src:
    print("already patched")
    sys.exit(0)

src = src.replace(
    'resp = await self._api_post(f"{AUTH_URL}/device_authorization", data)',
    'data["client_secret"] = CLIENT_SECRET  # SECRET_IN_BODY\n'
    '        resp = await self._api_post(f"{AUTH_URL}/device_authorization", data)',
)
src = src.replace(
    'resp = await self._api_post(f"{AUTH_URL}/token", data, AUTH)',
    'data["client_secret"] = CLIENT_SECRET  # SECRET_IN_BODY\n'
    '        resp = await self._api_post(f"{AUTH_URL}/token", data)',
)
# Tokens imported from Orpheus may carry a reduced scope set (no w_sub);
# requesting the original triple during refresh fails with invalid_scope.
src = src.replace(
    '''            "grant_type": "refresh_token",
            "scope": "r_usr+w_usr+w_sub",
        }
        data["client_secret"] = CLIENT_SECRET  # SECRET_IN_BODY''',
    '''            "grant_type": "refresh_token",
            "scope": "r_usr+w_usr",  # WAF-SCOPED: token carries no w_sub
        }
        data["client_secret"] = CLIENT_SECRET  # SECRET_IN_BODY''',
)

if "SECRET_IN_BODY" not in src:
    print("patch anchors not found; streamrip version changed?")
    sys.exit(1)

open(path, "w", encoding="utf-8").write(src)
print(f"patched {path}")
