"""Check a sending domain's SPF, DKIM and DMARC records (docs/email-security.md).

    python scripts/check_email_dns.py topnotchlisting.com --dkim-selector resend --spf-domain send.topnotchlisting.com

Looks the records up over DNS-over-HTTPS (Cloudflare's public resolver, https://cloudflare-dns.com), so it needs no
extra packages. Only the domain names are sent. Exits non-zero if a required record is missing or unsafe.
"""
import argparse
import re
import sys

import httpx2 as httpx

RESOLVER = "https://cloudflare-dns.com/dns-query"
TXT, CNAME = 16, 5
LOOKUP_TERMS = ("include:", "a", "a:", "mx", "mx:", "ptr", "exists:", "redirect=")


def lookup(name: str, rtype: str, client: httpx.Client) -> list[tuple[int, str]]:
    """(type, data) answers for one name; TXT data comes back without quotes, its parts joined."""
    response = client.get(RESOLVER, params={"name": name, "type": rtype},
                          headers={"accept": "application/dns-json"}, timeout=10)
    response.raise_for_status()
    answers = []
    for answer in response.json().get("Answer", []):
        data = answer.get("data", "")
        if answer.get("type") == TXT:
            parts = re.findall(r'"((?:[^"\\]|\\.)*)"', data)
            data = "".join(parts) if parts else data
        answers.append((answer.get("type"), data.strip()))
    return answers


def txt(name: str, client) -> list[str]:
    return [data for rtype, data in lookup(name, "TXT", client) if rtype == TXT]


def check_spf(domain: str, client, include: str | None) -> list[tuple[bool, str]]:
    records = [r for r in txt(domain, client) if r.lower().startswith("v=spf1")]
    if len(records) != 1:
        return [(False, f"SPF on {domain}: found {len(records)} v=spf1 records, need exactly one")]
    record = records[0]
    terms = record.split()
    results = [(True, f"SPF on {domain}: {record}")]
    last = terms[-1].lower()
    if last in ("+all", "all", "?all"):
        results.append((False, f"SPF ends with {last}: anyone could send as you; use -all (or ~all while testing)"))
    elif last not in ("-all", "~all") and not last.startswith("redirect="):
        results.append((False, "SPF doesn't end with -all or ~all"))
    lookups = sum(1 for term in terms if term.lower().lstrip("+-~?").startswith(LOOKUP_TERMS))
    if lookups > 10:
        results.append((False, f"SPF uses {lookups} DNS lookups; the limit is 10"))
    if include and f"include:{include}".lower() not in record.lower():
        results.append((False, f"SPF doesn't include:{include} (your email provider)"))
    return results


def check_dkim(domain: str, selector: str, client) -> tuple[bool, str]:
    name = f"{selector}._domainkey.{domain}"
    answers = lookup(name, "TXT", client)
    if any(rtype == TXT and "p=" in data for rtype, data in answers):
        key = next(data for rtype, data in answers if rtype == TXT and "p=" in data)
        if "p=;" in key.replace(" ", "") or key.replace(" ", "").endswith("p="):
            return False, f"DKIM {name}: the key is empty (revoked)"
        return True, f"DKIM {name}: key published"
    if any(rtype == CNAME for rtype, _ in answers):
        return True, f"DKIM {name}: points to your provider (CNAME)"
    return False, f"DKIM {name}: no record found"


def check_dmarc(domain: str, client) -> list[tuple[bool, str]]:
    records = [r for r in txt(f"_dmarc.{domain}", client) if r.lower().startswith("v=dmarc1")]
    if len(records) != 1:
        return [(False, f"DMARC on _dmarc.{domain}: found {len(records)} records, need exactly one")]
    tags = dict(part.strip().split("=", 1) for part in records[0].split(";") if "=" in part)
    policy = tags.get("p", "").strip().lower()
    results = [(policy in ("none", "quarantine", "reject"), f"DMARC policy p={policy or '(missing)'}")]
    if policy == "none":
        results.append((True, "DMARC is monitor-only; move to p=quarantine, then p=reject, after two clean weeks"))
    if "rua" not in tags:
        results.append((False, "DMARC has no rua= address, so you'll get no reports"))
    return results


def main(argv=None, client: httpx.Client | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("domain", help="the domain in your From address, e.g. topnotchlisting.com")
    parser.add_argument("--dkim-selector", action="append", default=[], help="DKIM selector(s) from your provider")
    parser.add_argument("--spf-domain", help="where your provider wants SPF (its return-path domain); default: domain")
    parser.add_argument("--spf-include", help="the provider's SPF include, e.g. amazonses.com")
    args = parser.parse_args(argv)
    domain = args.domain.strip().lower().rstrip(".")
    if not domain or "/" in domain or " " in domain:
        print("Give a bare domain name, e.g. topnotchlisting.com")
        return 2
    if not args.dkim_selector:
        print("Give at least one --dkim-selector (your provider shows it with the DKIM record)")
        return 2
    client = client or httpx.Client()
    results = check_spf(args.spf_domain or domain, client, args.spf_include)
    results += [check_dkim(domain, selector, client) for selector in args.dkim_selector]
    results += check_dmarc(domain, client)
    for ok, message in results:
        print(("PASS  " if ok else "FAIL  ") + message)
    failed = sum(1 for ok, _ in results if not ok)
    print(f"\n{failed} problem(s)" if failed else "\nAll email DNS checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
