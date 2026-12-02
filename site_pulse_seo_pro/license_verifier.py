"""
Dual License Verifier for SitePulse SEO Pro (Gumroad License Key + On-Chain Receipt Token).
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Optional

PRODUCT_SKU = "SITE-PULSE-SEO-PRO"
GUMROAD_PRODUCT_PERMALINK = "site-pulse-seo-pro"
PUBLIC_USDC_TREASURY_ADDRESS = "0x24b41A1A536aA9969AEC93aDf2E2f4A9eC22c2Dc"
OFFLINE_GRACE_DAYS = 7


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _default_cache_path() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "sitepulse_seo_pro" / "license_cache.json"


def parse_onchain_receipt(token: str) -> Optional[Dict[str, Any]]:
    clean = (token or "").strip()
    if not clean.startswith("ONCHAIN-") or "." not in clean:
        return None
    try:
        body, sig = clean.removeprefix("ONCHAIN-").rsplit(".", 1)
        if len(sig) < 12 or not all(c in "0123456789ABCDEFabcdef" for c in sig):
            return None
        padded = body + "=" * ((4 - len(body) % 4) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
        if not isinstance(payload, dict) or not {"v", "sku", "oid", "ch", "tx", "usd"}.issubset(payload.keys()):
            return None
        return {"payload": payload, "signature": sig.upper()}
    except Exception:
        return None


class DualLicenseVerifier:
    def __init__(
        self,
        product_sku: str = PRODUCT_SKU,
        gumroad_permalink: str = GUMROAD_PRODUCT_PERMALINK,
        cache_path: Optional[Path] = None,
    ) -> None:
        self.product_sku = product_sku.upper()
        self.gumroad_permalink = gumroad_permalink
        self.cache_path = cache_path or _default_cache_path()

    def _save_cache(self, record: Dict[str, Any]) -> None:
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        self.cache_path.write_text(json.dumps(record, indent=2), encoding="utf-8")

    def _load_cache(self) -> Optional[Dict[str, Any]]:
        if not self.cache_path.exists():
            return None
        try:
            return json.loads(self.cache_path.read_text(encoding="utf-8"))
        except Exception:
            return None

    def verify_key(self, license_key: str, online: bool = True) -> Dict[str, Any]:
        key = (license_key or "").strip()
        if not key:
            return {
                "valid": False,
                "tier": "LITE",
                "mode": "free_lite",
                "message": "No license key provided — running in LITE mode.",
                "treasury_usdc_address": PUBLIC_USDC_TREASURY_ADDRESS,
            }

        if key.upper().startswith("ONCHAIN-"):
            parsed = parse_onchain_receipt(key)
            if not parsed:
                return {"valid": False, "tier": "LITE", "mode": "onchain_invalid", "message": "Malformed ONCHAIN receipt."}
            payload = parsed["payload"]
            sku = str(payload.get("sku", "")).upper()
            if sku != self.product_sku:
                return {"valid": False, "tier": "LITE", "mode": "onchain_sku_mismatch", "message": f"SKU mismatch ({sku})."}
            tier = "AGENCY" if float(payload.get("usd", 0.0)) >= 45.0 else "PRO"
            rec = {
                "valid": True,
                "tier": tier,
                "mode": "onchain_receipt",
                "chain": payload.get("ch"),
                "tx_prefix": payload.get("tx"),
                "order_id": payload.get("oid"),
                "verified_at": _utc_now().isoformat(),
                "key_fingerprint": hashlib.sha256(key.encode("utf-8")).hexdigest()[:16],
            }
            self._save_cache(rec)
            return rec

        cached = self._load_cache()
        key_fp = hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]
        if cached and cached.get("key_fingerprint") == key_fp and cached.get("valid"):
            try:
                if _utc_now() - datetime.fromisoformat(cached["verified_at"]) <= timedelta(days=OFFLINE_GRACE_DAYS):
                    if not online:
                        res = dict(cached)
                        res["mode"] = "offline_grace_cache"
                        return res
            except Exception:
                pass

        if online:
            form_data = urllib.parse.urlencode(
                {
                    "product_permalink": self.gumroad_permalink,
                    "license_key": key,
                    "increment_uses_count": "false",
                }
            ).encode("utf-8")
            req = urllib.request.Request(
                "https://api.gumroad.com/v2/licenses/verify",
                data=form_data,
                headers={"User-Agent": f"{self.product_sku}/1.0", "Content-Type": "application/x-www-form-urlencoded"},
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=8.0) as resp:
                    body = json.loads(resp.read().decode("utf-8", errors="replace"))
                if body.get("success"):
                    purchase = body.get("purchase") or {}
                    tier = "AGENCY" if int(purchase.get("price") or 0) >= 4500 else "PRO"
                    rec = {
                        "valid": True,
                        "tier": tier,
                        "mode": "gumroad_verified",
                        "email": purchase.get("email", ""),
                        "verified_at": _utc_now().isoformat(),
                        "key_fingerprint": key_fp,
                    }
                    self._save_cache(rec)
                    return rec
                return {"valid": False, "tier": "LITE", "mode": "gumroad_rejected", "message": str(body.get("message") or "Invalid key.")}
            except urllib.error.URLError:
                if cached and cached.get("key_fingerprint") == key_fp and cached.get("valid"):
                    res = dict(cached)
                    res["mode"] = "offline_grace_fallback"
                    return res
                return {"valid": False, "tier": "LITE", "mode": "network_unavailable", "message": "Network unreachable."}

        return {"valid": False, "tier": "LITE", "mode": "unverified", "message": "Unverified license key."}
