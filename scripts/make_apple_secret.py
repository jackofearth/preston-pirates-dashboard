#!/usr/bin/env python3
"""Make the 'client secret' Supabase needs for Sign in with Apple (a signed token Apple expires after at most 6 months).

Run this ON YOUR OWN COMPUTER. Your Apple .p8 key never leaves it, and the output is the only thing you paste into Supabase.

  pip3 install pyjwt cryptography
  python3 scripts/make_apple_secret.py --team-id ABCDE12345 --services-id com.example.app.web \
      --key-id XYZ1234567 --p8 ~/Downloads/AuthKey_XYZ1234567.p8

Re-run before it expires (default 180 days; Apple's limit is about 6 months) and paste the new value into
Supabase > Authentication > Sign In / Providers > Apple > Secret.
"""
import argparse, sys, time
from pathlib import Path

try:
    import jwt  # PyJWT
except ImportError:
    sys.exit("Missing a library. Run: pip3 install pyjwt cryptography")

ap = argparse.ArgumentParser()
ap.add_argument("--team-id", required=True, help="10-character Team ID from the Apple Developer account")
ap.add_argument("--services-id", required=True, help="the Services ID (e.g. com.example.app.web)")
ap.add_argument("--key-id", required=True, help="10-character Key ID of the Sign in with Apple key")
ap.add_argument("--p8", required=True, help="path to AuthKey_XXXXXXXXXX.p8")
ap.add_argument("--days", type=int, default=180, help="lifetime in days (Apple allows up to ~6 months)")
a = ap.parse_args()

if not 1 <= a.days <= 180:
    sys.exit("--days must be 1 to 180 (Apple rejects secrets that last longer than about 6 months)")
now = int(time.time())
claims = {"iss": a.team_id, "iat": now, "exp": now + a.days * 86400,
          "aud": "https://appleid.apple.com", "sub": a.services_id}
token = jwt.encode(claims, Path(a.p8).expanduser().read_text(), algorithm="ES256", headers={"kid": a.key_id})
print(token if isinstance(token, str) else token.decode())
print(f"\nExpires {time.strftime('%d %b %Y', time.localtime(claims['exp']))}. Put a reminder in your calendar a week before.", file=sys.stderr)
