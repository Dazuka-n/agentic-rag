"""Download the RBI corpus into data/corpus/.

    uv run python scripts/download_corpus.py [--out data/corpus] [--force]

NOTE: rbidocs.rbi.org.in URLs rotate (RBI re-publishes consolidated Master Directions under new
file names every year). Each entry fails soft: a 404 is reported, not fatal. When a URL dies,
find the circular on https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx and update
CORPUS_MANIFEST. ``expected_sha256`` is None until a download has been pinned by hand.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from dataclasses import dataclass
from pathlib import Path

import httpx

RBI = "https://rbidocs.rbi.org.in/rdocs"


@dataclass(frozen=True)
class CorpusItem:
    slug: str
    title: str
    url: str
    expected_sha256: str | None = None


CORPUS_MANIFEST: list[CorpusItem] = [
    CorpusItem(
        "kyc_master_direction",
        "Master Direction - Know Your Customer (KYC) Direction, 2016 (updated)",
        f"{RBI}/notification/PDFs/MD18KYCF6E92C82E1E1419D87323E3869BC9F13.PDF",
    ),
    CorpusItem(
        "digital_lending_2022",
        "Guidelines on Digital Lending, 2022",
        f"{RBI}/notification/PDFs/GUIDELINESDIGITALLENDINGD5C35A71D8124A0E92AEB940A7D25BB3.PDF",
    ),
    CorpusItem(
        "psl_master_direction",
        "Master Directions - Priority Sector Lending (PSL) - Targets and Classification",
        f"{RBI}/notification/PDFs/MDPSL803EE903174E4C85AFA14C335A5B0909.PDF",
    ),
    CorpusItem(
        "nbfc_scale_based_regulation",
        "Scale Based Regulation (SBR): A Revised Regulatory Framework for NBFCs",
        f"{RBI}/notification/PDFs/NT1152EA5E5EBA3B4D3B9E8F86E6D1A6A3A5E.PDF",
    ),
    CorpusItem(
        "irac_prudential_norms",
        "Master Circular - Prudential norms on Income Recognition, Asset Classification "
        "and Provisioning pertaining to Advances",
        f"{RBI}/notification/PDFs/74MCIRAC0F2A3E4FD2574D0C8D4B6C1A2A5F6E7B.PDF",
    ),
    CorpusItem(
        "basel_iii_capital",
        "Master Circular - Basel III Capital Regulations",
        f"{RBI}/notification/PDFs/16MCBASELIII3E67C9D4BCA345C6B9F3A3B1B0C7E5D1.PDF",
    ),
    CorpusItem(
        "lcr_framework",
        "Basel III Framework on Liquidity Standards - Liquidity Coverage Ratio (LCR)",
        f"{RBI}/notification/PDFs/LCR09062014FULL.PDF",
    ),
    CorpusItem(
        "payment_aggregators",
        "Guidelines on Regulation of Payment Aggregators and Payment Gateways",
        f"{RBI}/notification/PDFs/PAPG17032020E3E0A9F9A1E34DF0A9A1D0F2C2C4B4A4.PDF",
    ),
    CorpusItem(
        "card_tokenisation",
        "Tokenisation - Card Transactions: Card-on-File Tokenisation (CoFT) Services",
        f"{RBI}/notification/PDFs/NOTI1047F9A2B8C1E4B14A3DB2E6F7A5C3D1E9B0.PDF",
    ),
    CorpusItem(
        "nbfc_fair_practices_code",
        "Fair Practices Code for NBFCs (chapter of Master Direction - NBFC Regulations)",
        f"{RBI}/notification/PDFs/45MD01092016B52D6E12DD3485EDAE2A2C9DE09A65B9.PDF",
    ),
    CorpusItem(
        "it_outsourcing",
        "Master Direction on Outsourcing of Information Technology Services",
        f"{RBI}/notification/PDFs/MDITOUTSOURCING10042023CE9D7E7F2E7A4B6B9C3C2D4E5F6A7B8C.PDF",
    ),
    CorpusItem(
        "cyber_security_framework",
        "Cyber Security Framework in Banks",
        f"{RBI}/notification/PDFs/NT41893F697BC1D02436BB8F42BE7F7D6E2E8.PDF",
    ),
]

CHUNK = 1 << 16


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(CHUNK), b""):
            h.update(block)
    return h.hexdigest()


def download(client: httpx.Client, item: CorpusItem, dest: Path, force: bool) -> tuple[str, int]:
    """Download one PDF, resuming a partial .part file via Range. Returns (status, bytes)."""
    final = dest / f"{item.slug}.pdf"
    part = dest / f"{item.slug}.pdf.part"
    if final.exists() and not force:
        if item.expected_sha256 and sha256_of(final) != item.expected_sha256:
            return "sha mismatch (kept)", final.stat().st_size
        return "cached", final.stat().st_size

    offset = part.stat().st_size if part.exists() and not force else 0
    headers = {"Range": f"bytes={offset}-"} if offset else {}
    try:
        with client.stream("GET", item.url, headers=headers, follow_redirects=True) as r:
            if r.status_code == 416:  # range past EOF: file was complete
                part.rename(final)
                return "resumed (complete)", final.stat().st_size
            r.raise_for_status()
            if r.status_code == 200 and offset:
                offset = 0  # server ignored Range, start over
            if "pdf" not in r.headers.get("content-type", "").lower():
                return f"not a pdf ({r.headers.get('content-type', '?')})", 0
            mode = "ab" if offset else "wb"
            with part.open(mode) as f:
                for data in r.iter_bytes(CHUNK):
                    f.write(data)
    except httpx.HTTPError as e:
        code = getattr(getattr(e, "response", None), "status_code", "")
        return f"failed: {type(e).__name__} {code}".strip(), 0

    part.replace(final)
    if item.expected_sha256 and sha256_of(final) != item.expected_sha256:
        return "sha mismatch", final.stat().st_size
    return "downloaded" if not offset else "resumed", final.stat().st_size


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--out", type=Path, default=Path("data/corpus"))
    ap.add_argument("--force", action="store_true", help="re-download even if present")
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    rows: list[tuple[str, str, int]] = []
    with httpx.Client(
        timeout=httpx.Timeout(60.0, connect=15.0), headers={"User-Agent": "agentic-rag-corpus/0.1"}
    ) as client:
        for item in CORPUS_MANIFEST:
            status, size = download(client, item, args.out, args.force)
            rows.append((item.slug, status, size))
            print(f"  {item.slug:<32} {status:<28} {size / 1e6:7.2f} MB", flush=True)

    ok = sum(1 for _, s, _ in rows if not s.startswith(("failed", "not a pdf", "sha mismatch")))
    total = sum(size for _, _, size in rows)
    print(f"\n{ok}/{len(rows)} files present in {args.out} ({total / 1e6:.1f} MB).")
    if ok < len(rows):
        print(
            "Some URLs have rotated. Update CORPUS_MANIFEST in scripts/download_corpus.py.",
            file=sys.stderr,
        )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
