from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

import fitz

parser = argparse.ArgumentParser(
    description="Extract the CertyIQ AZ-104 PDF into normalized JSONL."
)
parser.add_argument("pdf", type=Path)
parser.add_argument("--output", type=Path, default=Path("data/imported_questions.jsonl"))
args = parser.parse_args()
PDF = args.pdf
OUT = args.output

STALE_PATTERNS = {
    "azure_ad_name": re.compile(r"Azure Active Directory|Azure AD", re.I),
    "azurerm_module": re.compile(r"AzureRm|New-AzureRm|Get-AzureRm|Set-AzureRm", re.I),
    "mfa_server_provider": re.compile(
        r"Multi-Factor Authentication provider|MFA Server|Per Authentication|Per Enabled User", re.I
    ),
    "mma_agent": re.compile(r"Microsoft Monitoring Agent|MMA agent|Log Analytics agent", re.I),
    "classic": re.compile(r"Azure classic|classic deployment|Service Manager", re.I),
    "windows_legacy": re.compile(r"Windows Server 2012|Windows Server 2016", re.I),
}


def clean(s: str) -> str:
    s = s.replace("\u00ad", "").replace("\ufffe", "").replace("\u2011", "-")
    s = re.sub(r"\s+\n", "\n", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def domain_for(text: str):
    t = text.lower()
    scores = {
        "identities_governance": 0,
        "storage": 0,
        "compute": 0,
        "networking": 0,
        "monitoring_backup": 0,
    }
    kws = {
        "identities_governance": [
            "entra",
            "azure active directory",
            "azure ad",
            "rbac",
            "role assignment",
            "management group",
            "subscription",
            "resource group",
            "policy",
            "tag",
            "lock",
            "cost management",
            "budget",
            "user",
            "group",
            "license",
            "sspr",
        ],
        "storage": [
            "storage account",
            "blob",
            "file share",
            "azure files",
            "sas",
            "access key",
            "azcopy",
            "storage explorer",
            "redundancy",
            "grs",
            "lrs",
            "zrs",
            "archive tier",
            "lifecycle",
            "soft delete",
            "object replication",
        ],
        "compute": [
            "virtual machine",
            " vm ",
            "vm1",
            "vm2",
            "availability set",
            "availability zone",
            "scale set",
            "app service",
            "container instance",
            "container app",
            "container registry",
            "arm template",
            "bicep",
            "disk",
            "cloud-init",
        ],
        "networking": [
            "virtual network",
            "vnet",
            "subnet",
            "network security group",
            "nsg",
            "bastion",
            "load balancer",
            "private endpoint",
            "service endpoint",
            "dns",
            "peering",
            "route table",
            "network watcher",
            "public ip",
        ],
        "monitoring_backup": [
            "azure monitor",
            "log analytics",
            "alert",
            "action group",
            "backup",
            "recovery services vault",
            "backup vault",
            "site recovery",
            "failover",
            "metrics",
            "logs",
            "connection monitor",
            "insights",
        ],
    }
    for d, words in kws.items():
        for w in words:
            scores[d] += t.count(w)
    return max(scores, key=scores.get), scores


def parse_question(num: int, raw: str, pages: list[int]):
    raw = clean(raw)
    # Remove footer/logo residue
    raw = re.sub(r"\n?CertyIQ\s*$", "", raw, flags=re.I).strip()
    answer_m = re.search(r"(?im)^Answer:\s*(.*)$", raw)
    if answer_m:
        body = raw[: answer_m.start()].strip()
        after = raw[answer_m.end() :].strip()
        first = answer_m.group(1).strip()
    else:
        body = raw
        after = ""
        first = ""
    expl_m = re.search(r"(?im)^Explanation:\s*", after)
    if expl_m:
        # text before Explanation can continue answer (images often leave blank)
        ans_extra = after[: expl_m.start()].strip()
        answer_text = " ".join(x for x in [first, ans_extra] if x).strip()
        explanation = after[expl_m.end() :].strip()
    else:
        answer_text = first
        explanation = after
    # split references from explanation
    refs = re.findall(r"https?://[^\s<>]+", raw)
    explanation = re.sub(r"(?im)^Reference:\s*.*$", "", explanation).strip()
    lines = body.splitlines()
    options = []
    prompt_lines = []
    for line in lines:
        m = re.match(r"^\s*([A-H])\.\s*(.+)$", line.strip())
        if m:
            options.append({"key": m.group(1), "text": m.group(2).strip()})
        else:
            prompt_lines.append(line)
    prompt = "\n".join(prompt_lines).strip()
    answer_letters = []
    for x in re.findall(r"\b([A-H])\b", answer_text):
        if x not in answer_letters:
            answer_letters.append(x)
    upper = raw.upper()
    if "DRAG DROP" in upper or "SELECT AND PLACE" in upper:
        qtype = "drag_drop"
    elif "HOTSPOT" in upper or "HOT AREA" in upper:
        qtype = "hotspot"
    elif len(answer_letters) > 1:
        qtype = "multiple"
    elif options and set(o["text"].lower().strip(". ") for o in options) <= {"yes", "no"}:
        qtype = "true_false"
    else:
        qtype = "single"
    visual = qtype in {"hotspot", "drag_drop"} or any(
        k in body.lower()
        for k in [
            "shown in the following table",
            "shown in the exhibit",
            "click the",
            "following diagram",
            "following image",
        ]
    )
    stale = [name for name, pat in STALE_PATTERNS.items() if pat.search(raw)]
    status = (
        "legacy"
        if any(
            x in stale for x in ["azurerm_module", "mfa_server_provider", "mma_agent", "classic"]
        )
        else ("needs_review" if stale or visual or not answer_letters else "candidate")
    )
    domain, scores = domain_for(raw)
    fingerprint = hashlib.sha256(re.sub(r"\W+", "", prompt.lower()).encode()).hexdigest()[:20]
    return {
        "source_id": f"certyiq-{num}",
        "source_question_number": num,
        "prompt": prompt,
        "options": options,
        "correct_answers": answer_letters,
        "answer_text": answer_text,
        "explanation": explanation,
        "references": refs,
        "question_type": qtype,
        "domain": domain,
        "domain_scores": scores,
        "status": status,
        "stale_flags": stale,
        "requires_visual": visual,
        "source_pages": pages,
        "fingerprint": fingerprint,
    }


doc = fitz.open(PDF)
markers = []
for pi, page in enumerate(doc):
    for b in page.get_text("blocks"):
        m = re.search(r"Question:\s*(\d+)", b[4])
        if m:
            markers.append({"num": int(m.group(1)), "page": pi, "y0": b[1], "y1": b[3]})
markers.sort(key=lambda x: x["num"])
questions = []
for i, m in enumerate(markers):
    nxt = markers[i + 1] if i + 1 < len(markers) else {"page": len(doc) - 1, "y0": 99999}
    chunks = []
    pages = []
    for pi in range(m["page"], nxt["page"] + 1):
        page = doc[pi]
        pages.append(pi + 1)
        for b in sorted(page.get_text("blocks"), key=lambda x: (x[1], x[0])):
            y0, y1, text = b[1], b[3], b[4]
            if pi == m["page"] and y0 < m["y1"] - 0.5:
                continue
            if pi == nxt["page"] and y0 >= nxt["y0"] - 0.5:
                continue
            if re.search(r"Question:\s*\d+", text):
                continue
            if text.strip() == "CertyIQ":
                continue
            chunks.append(text.strip())
    q = parse_question(m["num"], "\n".join(chunks), pages)
    questions.append(q)
doc.close()
OUT.parent.mkdir(parents=True, exist_ok=True)
with OUT.open("w", encoding="utf-8") as f:
    for q in questions:
        f.write(json.dumps(q, ensure_ascii=False) + "\n")
print("wrote", len(questions), OUT)

print("types", Counter(q["question_type"] for q in questions))
print("status", Counter(q["status"] for q in questions))
print("domains", Counter(q["domain"] for q in questions))
print(
    "visual",
    sum(q["requires_visual"] for q in questions),
    "no answer",
    sum(not q["correct_answers"] for q in questions),
    "no options",
    sum(not q["options"] for q in questions),
)
