#!/usr/bin/env python3
"""
Kanasta Caravan Park - Knowledge Base Builder
Downloads all emails from the inbox, finds enquiry+reply pairs,
and stores them in ChromaDB for RAG-powered email replies.
"""

import imaplib
import email
import os
import json
import re
import urllib.request
from email.header import decode_header
from datetime import datetime

__import__("pysqlite3")
import sys
sys.modules["sqlite3"] = sys.modules.pop("pysqlite3")
import chromadb

IMAP_HOST = "mail.kanastacaravanpark.com.au"
IMAP_PORT = 993
EMAIL_USER = "sales@kanastacaravanpark.com.au"
EMAIL_PASS = os.environ.get("KANASTA_EMAIL_PASS", "")
OLLAMA_URL = "http://localhost:11434/api/embeddings"
EMBED_MODEL = "nomic-embed-text"
DB_PATH = "/home/admin01/kanasta-email-ai/knowledge_base"

# Folders to scan for past exchanges
SCAN_FOLDERS = [
    "INBOX",
    "INBOX.QUESTIONS QUOTES QUERIES GOOD FOR MAIL OUT",
    "INBOX.QUESTIONS QUOTES QUERIES GOOD FOR MAIL OUT.COMPLETED",
    "INBOX.FILE ALL THE BOOKINGS WE GET HERE PLEASE",
    "INBOX.All bookings in",
    "INBOX.NICE GUESTS AND FEEDBACK",
    "INBOX.Sent Messages",
    "INBOX.Sent",
    "INBOX.GROUP BOOKINGS AND ONES WHO MIGHT STAY",
]


def decode_str(s):
    if not s:
        return ""
    parts = decode_header(s)
    result = []
    for decoded, encoding in parts:
        if isinstance(decoded, bytes):
            result.append(decoded.decode(encoding or "utf-8", errors="replace"))
        else:
            result.append(str(decoded))
    return " ".join(result)


def get_body(msg):
    body = ""
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == "text/plain":
                payload = part.get_payload(decode=True)
                if payload:
                    body = payload.decode("utf-8", errors="replace")
                    break
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            body = payload.decode("utf-8", errors="replace")
    # Strip quoted reply chains (lines starting with >)
    lines = [l for l in body.splitlines() if not l.startswith(">")]
    return "\n".join(lines).strip()[:2000]


def clean_text(text):
    text = re.sub(r'\s+', ' ', text)
    return text.strip()


def get_embedding(text):
    payload = json.dumps({"model": EMBED_MODEL, "prompt": text[:1000]}).encode()
    req = urllib.request.Request(OLLAMA_URL, data=payload, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        result = json.loads(resp.read())
    return result["embedding"]


def fetch_emails_from_folder(imap, folder):
    try:
        result, _ = imap.select(f'"{folder}"', readonly=True)
        if result != "OK":
            return []
    except Exception:
        return []

    _, message_numbers = imap.search(None, "ALL")
    if not message_numbers[0]:
        return []

    emails = []
    nums = message_numbers[0].split()
    # Limit to last 500 per folder
    nums = nums[-500:]
    print(f"  {folder}: {len(nums)} emails")

    for num in nums:
        try:
            _, msg_data = imap.fetch(num, "(RFC822)")
            msg = email.message_from_bytes(msg_data[0][1])
            body = get_body(msg)
            if len(body) < 20:
                continue
            emails.append({
                "from": decode_str(msg.get("From", "")),
                "subject": decode_str(msg.get("Subject", "")),
                "date": msg.get("Date", ""),
                "body": body,
                "message_id": msg.get("Message-ID", ""),
                "in_reply_to": msg.get("In-Reply-To", ""),
                "folder": folder,
            })
        except Exception:
            continue
    return emails


def is_guest_email(em):
    sender = em["from"].lower()
    return "kanastacaravanpark" not in sender and "noreply" not in sender and "mailer" not in sender


def is_staff_reply(em):
    sender = em["from"].lower()
    return "kanastacaravanpark" in sender


def main():
    if not EMAIL_PASS:
        print("ERROR: Set KANASTA_EMAIL_PASS environment variable")
        return

    print("Connecting to mail server...")
    import socket
    socket.setdefaulttimeout(30)
    imap = imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT)
    imap.login(EMAIL_USER, EMAIL_PASS)
    print("Connected. Scanning folders...\n")

    all_emails = []
    for folder in SCAN_FOLDERS:
        emails = fetch_emails_from_folder(imap, folder)
        all_emails.extend(emails)

    imap.logout()
    print(f"\nTotal emails collected: {len(all_emails)}")

    # Build a lookup by message-id for threading
    by_message_id = {e["message_id"]: e for e in all_emails if e["message_id"]}

    # Find guest enquiry + staff reply pairs
    pairs = []
    for em in all_emails:
        if is_staff_reply(em) and em["in_reply_to"] and em["in_reply_to"] in by_message_id:
            original = by_message_id[em["in_reply_to"]]
            if is_guest_email(original):
                pairs.append({
                    "enquiry": clean_text(original["body"]),
                    "reply": clean_text(em["body"]),
                    "subject": decode_str(original["subject"]),
                    "date": original["date"],
                })

    # Also add standalone guest emails from enquiry folders as training context
    standalone = []
    for em in all_emails:
        if is_guest_email(em) and len(em["body"]) > 50:
            standalone.append({
                "enquiry": clean_text(em["body"]),
                "reply": "",
                "subject": em["subject"],
                "date": em["date"],
            })

    print(f"Found {len(pairs)} enquiry+reply pairs")
    print(f"Found {len(standalone)} standalone guest emails")
    print(f"\nBuilding vector database at {DB_PATH}...")

    client = chromadb.PersistentClient(path=DB_PATH)

    # Reset collections
    for col_name in ["email_pairs", "guest_emails"]:
        try:
            client.delete_collection(col_name)
        except Exception:
            pass

    pairs_col = client.create_collection("email_pairs")
    guests_col = client.create_collection("guest_emails")

    # Store pairs with embeddings
    if pairs:
        print(f"Embedding {len(pairs)} pairs...")
        for i, pair in enumerate(pairs):
            try:
                embedding = get_embedding(pair["enquiry"])
                pairs_col.add(
                    ids=[f"pair_{i}"],
                    embeddings=[embedding],
                    documents=[pair["enquiry"]],
                    metadatas=[{"reply": pair["reply"][:1000], "subject": pair["subject"], "date": pair["date"]}],
                )
                if (i + 1) % 10 == 0:
                    print(f"  {i+1}/{len(pairs)} pairs embedded")
            except Exception as e:
                continue
        print(f"  Done - {pairs_col.count()} pairs stored")

    # Store standalone guest emails
    if standalone:
        print(f"Embedding {len(standalone)} guest emails...")
        for i, em in enumerate(standalone[:200]):  # cap at 200
            try:
                embedding = get_embedding(em["enquiry"])
                guests_col.add(
                    ids=[f"guest_{i}"],
                    embeddings=[embedding],
                    documents=[em["enquiry"]],
                    metadatas=[{"subject": em["subject"], "date": em["date"]}],
                )
                if (i + 1) % 20 == 0:
                    print(f"  {i+1} guest emails embedded")
            except Exception as e:
                continue
        print(f"  Done - {guests_col.count()} guest emails stored")

    print(f"\nKnowledge base built successfully at {DB_PATH}")
    print(f"  Pairs with replies: {pairs_col.count()}")
    print(f"  Guest enquiries:    {guests_col.count()}")


if __name__ == "__main__":
    main()
