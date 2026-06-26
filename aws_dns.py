#!/usr/bin/env python3
"""Upsert a Route53 A record to point a name at this host's public IPv4.

Reads AWS credentials from ~/.env (AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY).
Usage:  ./.venv/bin/python aws_dns.py [--name wa.example.com] [--ip A.B.C.D] [--ttl 300]
"""
from __future__ import annotations

import argparse
import os
import sys
import urllib.request
from pathlib import Path


def load_env(path: Path) -> None:
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())


def public_ip() -> str:
    for url in ("https://checkip.amazonaws.com", "https://api.ipify.org"):
        try:
            with urllib.request.urlopen(url, timeout=5) as r:
                return r.read().decode().strip()
        except Exception:
            continue
    raise SystemExit("could not determine public IP; pass --ip")


def zone_name_for(name: str) -> str:
    # wa.example.com -> example.com  (last two labels won't work for .co.il;
    # instead, let Route53 match the longest hosted zone suffix)
    return name


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default="wa.example.com")
    ap.add_argument("--ip", default=None)
    ap.add_argument("--ttl", type=int, default=300)
    args = ap.parse_args()

    load_env(Path.home() / ".env")
    import boto3

    ip = args.ip or public_ip()
    fqdn = args.name.rstrip(".") + "."

    r53 = boto3.client("route53")

    # find the hosted zone whose name is the longest suffix of fqdn
    zones = []
    paginator = r53.get_paginator("list_hosted_zones")
    for page in paginator.paginate():
        zones.extend(page["HostedZones"])
    candidates = [z for z in zones if fqdn.endswith(z["Name"]) and not z.get("Config", {}).get("PrivateZone")]
    if not candidates:
        print(f"no hosted zone found matching {fqdn}; available: "
              f"{[z['Name'] for z in zones]}", file=sys.stderr)
        return 1
    zone = max(candidates, key=lambda z: len(z["Name"]))
    zone_id = zone["Id"].split("/")[-1]
    print(f"hosted zone: {zone['Name']} ({zone_id})")
    print(f"upserting:   {fqdn} A {ip} (ttl {args.ttl})")

    resp = r53.change_resource_record_sets(
        HostedZoneId=zone_id,
        ChangeBatch={
            "Comment": "wacli REST service",
            "Changes": [{
                "Action": "UPSERT",
                "ResourceRecordSet": {
                    "Name": fqdn,
                    "Type": "A",
                    "TTL": args.ttl,
                    "ResourceRecords": [{"Value": ip}],
                },
            }],
        },
    )
    info = resp["ChangeInfo"]
    print(f"change id:   {info['Id']}  status: {info['Status']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
