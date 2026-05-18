#!/usr/bin/env python3
"""Remove duplicate drafts from INBOX.Drafts, keeping only the most recent per subject+recipient."""
import imaplib
import email
import socket
from email.header import decode_header
from collections import defaultdict

IMAP_HOST = "mail.kanastacaravanpark.com.au"
IMAP_PORT = 993
EMAIL_USER = "sales@kanastacaravanpark.com.au"
import os
EMAIL_PASS = os.environ.get("KANASTA_EMAIL_PASS", "")
DRAFTS_FOLDER = "INBOX.Drafts"


def decode_str(s):
    if not s:
        return ""
    decoded, encoding = decode_header(s)[0]
    if isinstance(decoded, bytes):
        return decoded.decode(encoding or "utf-8", errors="replace")
    return str(decoded)


socket.setdefaulttimeout(30)
imap = imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT)
imap.login(EMAIL_USER, EMAIL_PASS)
imap.select(f'"{DRAFTS_FOLDER}"')

_, nums = imap.search(None, "ALL")
all_nums = nums[0].split()
print(f"Total drafts: {len(all_nums)}")

# Group message numbers by (subject, to) key — keep the highest (most recent) num per group
groups = defaultdict(list)
for num in all_nums:
    _, data = imap.fetch(num, "(BODY.PEEK[HEADER.FIELDS (SUBJECT TO DATE)])")
    msg = email.message_from_bytes(data[0][1])
    subject = decode_str(msg.get("Subject", ""))
    to = decode_str(msg.get("To", ""))
    key = (subject.strip(), to.strip())
    groups[key].append(num)

to_delete = []
for key, nums_list in groups.items():
    if len(nums_list) > 1:
        # Keep last (highest sequence = most recently appended), delete the rest
        keep = nums_list[-1]
        dupes = nums_list[:-1]
        to_delete.extend(dupes)
        print(f"  Keep 1 of {len(nums_list)}: {key[0][:60]}")

print(f"\nDeleting {len(to_delete)} duplicate drafts...")

# Delete in batches of 100
batch_size = 100
for i in range(0, len(to_delete), batch_size):
    batch = to_delete[i:i + batch_size]
    msgset = b",".join(batch)
    imap.store(msgset, "+FLAGS", "\\Deleted")

imap.expunge()
imap.logout()
print(f"Done. Removed {len(to_delete)} duplicates.")
