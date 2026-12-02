#!/usr/bin/env python3
"""SitePulse SEO Pro — CLI (`audit-dir`, `audit-url`, `serve`, `verify-license`)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import List, Optional

from .engine import (
    audit_live_url,
    audit_local_directory,
    export_issues_csv_bytes,
    generate_clean_sitemap_xml,
)
from .license_verifier import DualLicenseVerifier
from .report_renderer import render_seo_scorecard_html


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="sitepulse-seo", description="SitePulse SEO Pro — Offline & Live SEO Auditor")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_dir = sub.add_parser("audit-dir", help="Audit a static website directory")
    p_dir.add_argument("site_dir")
    p_dir.add_argument("--out-html", help="Write HTML5 client scorecard")
    p_dir.add_argument("--out-csv", help="Write prioritized issues CSV")
    p_dir.add_argument("--out-sitemap", help="Write clean sitemap.xml")
    p_dir.add_argument("--base-url", default="https://example.com")

    p_url = sub.add_parser("audit-url", help="Politely crawl and audit a live URL")
    p_url.add_argument("url")
    p_url.add_argument("--max-pages", type=int, default=10)
    p_url.add_argument("--out-html")
    p_url.add_argument("--out-csv")

    p_srv = sub.add_parser("serve", help="Launch local drag-and-drop Web UI")
    p_srv.add_argument("--host", default="127.0.0.1")
    p_srv.add_argument("--port", type=int, default=8792)

    p_lic = sub.add_parser("verify-license", help="Verify Gumroad or ONCHAIN receipt token")
    p_lic.add_argument("license_key")
    p_lic.add_argument("--offline", action="store_true")

    args = parser.parse_args(argv)

    if args.cmd == "serve":
        try:
            from .web_ui import serve
        except ImportError:
            print("[SitePulse SEO LITE] Drag-and-Drop Web Studio is included in SitePulse SEO Pro ($29 / $26.10 USDC -10%).")
            return 2
        serve(host=args.host, port=args.port)
        return 0

    if args.cmd == "verify-license":
        res = DualLicenseVerifier().verify_key(args.license_key, online=not args.offline)
        print(json.dumps(res, indent=2))
        return 0 if res.get("valid") else 2

    if args.cmd == "audit-dir":
        res = audit_local_directory(args.site_dir)
        if args.out_html:
            Path(args.out_html).write_text(render_seo_scorecard_html(res), encoding="utf-8")
        if args.out_csv:
            Path(args.out_csv).write_bytes(export_issues_csv_bytes(res))
        if args.out_sitemap:
            Path(args.out_sitemap).write_text(generate_clean_sitemap_xml(args.base_url, res), encoding="utf-8")
        print(
            f"[SitePulse SEO Pro] {res['site']} | Score={res['overall_seo_score']}/100 ({res['grade']}) "
            f"| Pages={res['pages_audited']} | Issues={res['total_issues']} | Broken={len(res['broken_internal_links'])}"
        )
        return 0

    if args.cmd == "audit-url":
        res = audit_live_url(args.url, max_pages=args.max_pages)
        if args.out_html:
            Path(args.out_html).write_text(render_seo_scorecard_html(res), encoding="utf-8")
        if args.out_csv:
            Path(args.out_csv).write_bytes(export_issues_csv_bytes(res))
        print(f"[SitePulse SEO Pro] {res['site']} | Score={res['overall_seo_score']}/100 | Issues={res['total_issues']}")
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
