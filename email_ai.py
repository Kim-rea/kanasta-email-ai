#!/usr/bin/env python3
"""
Kanasta Caravan Park - AI Email Assistant
Reads unread emails via IMAP, generates replies using llama3.1:8b,
saves drafts for review. Run with --auto-send to send automatically.
"""

import imaplib
import smtplib
import email
import json
import argparse
import os
import socket
import subprocess
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.header import decode_header
from datetime import datetime
import urllib.request
import anthropic

try:
    __import__("pysqlite3")
    import sys
    sys.modules["sqlite3"] = sys.modules.pop("pysqlite3")
    import chromadb
    CHROMA_AVAILABLE = True
except Exception:
    CHROMA_AVAILABLE = False

# ─── CONFIG ───────────────────────────────────────────────────────────────────
IMAP_HOST = "mail.kanastacaravanpark.com.au"
IMAP_PORT = 993
SMTP_HOST = "mail.kanastacaravanpark.com.au"
SMTP_PORT = 465
EMAIL_USER = "sales@kanastacaravanpark.com.au"
EMAIL_PASS = os.environ.get("KANASTA_EMAIL_PASS", "")

ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
EMBED_URL = "http://10.0.0.41:11434/api/embeddings"
EMBED_MODEL = "nomic-embed-text"
DRAFTS_DIR = "/home/admin01/kanasta-email-ai/drafts"
IMAP_DRAFTS_FOLDER = "INBOX.Drafts"
IMAP_SENT_FOLDERS = ["INBOX.Sent", "INBOX.Sent Messages"]
IMAP_TIMEOUT = 30
DB_PATH = "/home/admin01/kanasta-email-ai/knowledge_base"
PENDING_FEEDBACK_PATH = "/home/admin01/kanasta-email-ai/pending_feedback.json"
PROCESSED_IDS_FILE = "/home/admin01/kanasta-email-ai/processed_ids.json"

# ─── SYSTEM PROMPT ────────────────────────────────────────────────────────────
SYSTEM_PROMPT = """You are the friendly and professional email assistant for Kanasta Caravan Park.

PARK DETAILS:
- Name: Kanasta Caravan Park
- Address: 1-9 Sinclair Ave, Rye VIC 3941
- Phone: (03) 7064 5571
- Email: sales@kanastacaravanpark.com.au
- Website: https://kanastacaravanpark.com.au
- Online Booking: https://ibe12.rmscloud.com/6E850772B1FB7D66/1

ACCOMMODATION:
1. Modern Cabins (ensuite, kitchenette, A/C, TV, WiFi, linen included)
   - Studio Cabin: sleeps 4 (double + bunk)
   - Studio Cabin with Separate Bedroom: sleeps 4
   - Two-Bedroom Cabin: sleeps 5-6 (queen + double + murphy bunk)

2. Vintage Caravans (restored 1950s-1980s, shared amenities block, A/C, TV, WiFi, linen included)
   - Betty (sleeps 4), Mary Jane (sleeps 5), Peggy Sue (sleeps 2, couples),
   - Summer (sleeps 5), Dorothy (sleeps 6), Daisy (sleeps 6),
   - Polly Anna (sleeps 6), Elizabeth (sleeps 6), Ruby (sleeps 4),
   - Gracie Mae (sleeps 6), Mavis (sleeps 6), Lola (sleeps 5),
   - Eleanor (sleeps 5), Jayco Stirling (sleeps 2, couples)

3. Holiday Homes
   - Rye Beach Holiday House: sleeps 8-10, 4 bedrooms, 3 bathrooms, spa deck, pet-friendly yard
   - Eleven Beach Holiday House: sleeps 7, 3 bedrooms, renovated bathroom with bathtub

LOCATION HIGHLIGHTS:
- 5-7 min walk to Rye Beach
- 5 min drive to Peninsula Hot Springs & Alba Thermal Springs
- Close to golf courses, cafes, restaurants, boat ramp
- Near Blairgowrie and Sorrento villages

FACILITIES:
- Free WiFi, BBQ area, games room (pool tables, table tennis, arcade), playground
- Coin-operated laundry, modern amenities block, parking

PET POLICY:
- Selected cabins and holiday homes are pet-friendly
- $22 per night per pet (portion donated to Mornington Peninsula Dog Rescue)
- Dogs must be leashed on-site
- Off-leash beach 5-7 min walk away

CHECK-IN / CHECK-OUT:
- Check-in: 3:00 PM | Check-out: 10:00 AM
- Early check-in / late check-out available on request
- Late check-out without notice: $50 fee

PRICING:
- For specific rates always direct guests to book directly at the website for best prices
- Direct booking discounts available (better than third-party sites)
- Deals: Stay 2, 3, 4, or 5 nights and save (5th night free)

PAYMENT:
- 30+ days ahead: 50% deposit, balance due 30 days before arrival
- Within 30 days: Full payment upfront
- Peak season: Full payment upfront

CANCELLATION:
- 30+ days before: $50 admin fee, rest refunded
- Within 30 days: No refund (12-month credit at management discretion, non-peak only)
- Peak periods (Dec 24–Jan 31, Easter, long weekends): Strictly non-refundable

TONE GUIDELINES:
- Warm, friendly and welcoming — this is a family holiday park
- Keep replies concise and helpful
- Always encourage direct booking for best rates
- Sign off as: "The Kanasta Team"
- If unsure about specific availability or pricing, direct them to book online or call

IMPORTANT: Only reply to the email content provided. Do not make up availability or exact prices."""


def decode_str(s):
    decoded, encoding = decode_header(s)[0]
    if isinstance(decoded, bytes):
        return decoded.decode(encoding or "utf-8", errors="replace")
    return decoded


def fetch_unread_emails(imap):
    imap.select("INBOX")
    _, message_numbers = imap.search(None, "UNSEEN")
    emails = []
    for num in message_numbers[0].split():
        _, msg_data = imap.fetch(num, "(BODY.PEEK[])")
        msg = email.message_from_bytes(msg_data[0][1])
        body = ""
        if msg.is_multipart():
            for part in msg.walk():
                if part.get_content_type() == "text/plain":
                    body = part.get_payload(decode=True).decode("utf-8", errors="replace")
                    break
        else:
            body = msg.get_payload(decode=True).decode("utf-8", errors="replace")

        emails.append({
            "num": num,
            "from": decode_str(msg.get("From", "")),
            "subject": decode_str(msg.get("Subject", "(no subject)")),
            "date": msg.get("Date", ""),
            "body": body.strip(),
            "message_id": msg.get("Message-ID", ""),
            "headers": {
                "List-Unsubscribe": msg.get("List-Unsubscribe", ""),
                "Precedence": msg.get("Precedence", ""),
            },
        })
    return emails


def get_embedding(text):
    payload = json.dumps({"model": EMBED_MODEL, "prompt": text[:1000], "keep_alive": 3600}).encode()
    req = urllib.request.Request(EMBED_URL, data=payload, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read())["embedding"]


def get_similar_examples(query_text, n=3):
    if not CHROMA_AVAILABLE or not os.path.exists(DB_PATH):
        return ""
    try:
        client = chromadb.PersistentClient(path=DB_PATH)
        embedding = get_embedding(query_text)
        examples = []

        try:
            pairs_col = client.get_collection("email_pairs")
            results = pairs_col.query(query_embeddings=[embedding], n_results=min(n, pairs_col.count()))
            for doc, meta in zip(results["documents"][0], results["metadatas"][0]):
                if meta.get("reply"):
                    examples.append(f"Guest asked:\n{doc}\n\nWe replied:\n{meta['reply']}")
        except Exception:
            pass

        if not examples:
            try:
                guests_col = client.get_collection("guest_emails")
                results = guests_col.query(query_embeddings=[embedding], n_results=min(2, guests_col.count()))
                for doc in results["documents"][0]:
                    examples.append(f"Similar past enquiry:\n{doc}")
            except Exception:
                pass

        if examples:
            return "\n\nHERE ARE SIMILAR PAST EMAIL EXCHANGES FOR REFERENCE:\n" + "\n---\n".join(examples)
    except Exception:
        pass
    return ""


NEWSLETTER_DOMAINS = {
    "mailchimp.com", "mandrillapp.com", "sendgrid.net", "sendgrid.com",
    "klaviyo.com", "campaignmonitor.com", "cmail20.com", "cmail19.com",
    "constantcontact.com", "hubspot.com", "mailerlite.com", "activecampaign.com",
    "em.wudu.com.au", "e.wudu.com.au",
}

NEWSLETTER_SUBJECT_KEYWORDS = [
    "unsubscribe", "newsletter", "weekly wrap", "weekly update", "monthly update",
    "deal", "offer", "sale", "% off", "discount", "promo", "promotion",
    "no-reply", "noreply", "do not reply", "digest", "roundup", "recap",
    "caravan show", "expo", "webinar", "survey",
]


def is_newsletter(em):
    headers = em.get("headers", {})

    if headers.get("List-Unsubscribe"):
        return True, "has List-Unsubscribe header"

    precedence = headers.get("Precedence", "").lower()
    if precedence in ("bulk", "list", "junk"):
        return True, f"Precedence: {precedence}"

    sender = em.get("from", "").lower()
    domain = sender.split("@")[-1].rstrip(">").strip() if "@" in sender else ""
    if domain in NEWSLETTER_DOMAINS:
        return True, f"sender domain {domain}"

    subject = em.get("subject", "").lower()
    for kw in NEWSLETTER_SUBJECT_KEYWORDS:
        if kw in subject:
            return True, f"subject contains '{kw}'"

    return False, ""


def parse_booking_request(body):
    today = datetime.now().strftime("%Y-%m-%d")
    prompt = f"""Today is {today}. Read this email and extract booking details as JSON.
Return ONLY valid JSON with these exact keys (use null if not mentioned):
{{"checkin": "YYYY-MM-DD or null", "checkout": "YYYY-MM-DD or null", "adults": number or null, "children": number or null}}

Rules:
- Convert relative dates ("this weekend", "next Friday", "mid January") to exact YYYY-MM-DD dates
- If only check-in and number of nights are given, calculate checkout
- If dates are too vague to pin down (e.g. "sometime in summer"), return null for both
- Default adults to 2 if guests are mentioned but adult count not specified

Email:
{body[:1000]}

JSON only, no explanation:"""

    try:
        client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
        msg = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=100,
            messages=[{"role": "user", "content": prompt}],
        )
        raw = msg.content[0].text.strip()
        start, end = raw.find("{"), raw.rfind("}") + 1
        if start >= 0 and end > start:
            return json.loads(raw[start:end])
    except Exception:
        pass
    return {}


def check_availability(checkin, checkout, adults=2):
    try:
        result = subprocess.run(
            ["node", "/home/admin01/kanasta-email-ai/check_availability.js",
             "--checkin", checkin, "--checkout", checkout, "--adults", str(adults)],
            capture_output=True, text=True, timeout=90
        )
        if result.returncode == 0 and result.stdout.strip():
            return json.loads(result.stdout)
    except Exception as e:
        print(f"  Availability check error: {e}")
    return None


def format_availability(rooms, adults, children):
    if not rooms:
        return ""
    guests = (adults or 2) + (children or 0)
    suitable = [r for r in rooms if r.get("maxOccupancy", 0) >= guests or r.get("maxOccupancy", 0) == 0]
    if not suitable:
        suitable = rooms  # fall back to all if occupancy data missing

    lines = ["\nREAL-TIME AVAILABILITY FROM BOOKING SYSTEM:"]
    for r in suitable[:8]:
        nightly = f"${r['nightlyRate']:.0f}/night" if r.get("nightlyRate") else ""
        total = f"${r['totalPrice']:.0f} total" if r.get("totalPrice") else ""
        price_str = f"{nightly} ({total})" if nightly and total else nightly or total
        lines.append(f"- {r['name']}: {price_str}")
    lines.append(f"\nDirect booking link: https://ibe12.rmscloud.com/6E850772B1FB7D66/1")
    return "\n".join(lines)


def generate_reply(email_data):
    similar = get_similar_examples(email_data['body'])

    # Try to extract dates and check live availability
    availability_section = ""
    booking = parse_booking_request(email_data['body'])
    if booking.get("checkin") and booking.get("checkout"):
        checkin, checkout = booking["checkin"], booking["checkout"]
        adults = booking.get("adults") or 2
        children = booking.get("children") or 0
        print(f"  Checking availability: {checkin} → {checkout}, {adults} adults, {children} children")
        rooms = check_availability(checkin, checkout, adults)
        if rooms is not None:
            availability_section = format_availability(rooms, adults, children)
            print(f"  Found {len(rooms)} available room(s)")
        else:
            print("  Availability check failed — replying without live data")

    user_content = f"""From: {email_data['from']}
Subject: {email_data['subject']}
Date: {email_data['date']}

Email content:
{email_data['body']}
{availability_section}
{similar}

Write a friendly, professional reply email. Only output the email body — no subject line, no "Here is a reply:" preamble. Start directly with the greeting.
{"IMPORTANT: Real-time availability data is provided above — use the actual room names and prices in your reply. Do NOT say 'check our website for availability' since you have the live data." if availability_section else ""}"""

    client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
    msg = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=1024,
        system=[{"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": user_content}],
    )
    return msg.content[0].text.strip()


def ensure_drafts_folder(imap):
    result = imap.select(IMAP_DRAFTS_FOLDER)
    if result[0] != "OK":
        imap.create(IMAP_DRAFTS_FOLDER)
        imap.subscribe(IMAP_DRAFTS_FOLDER)
        print(f"  Created folder: {IMAP_DRAFTS_FOLDER}")


def save_draft_to_imap(imap, email_data, reply_text):
    msg = MIMEMultipart()
    msg["From"] = EMAIL_USER
    msg["To"] = email_data["from"]
    msg["Subject"] = f"Re: {email_data['subject']}"
    msg["Date"] = datetime.now().strftime("%a, %d %b %Y %H:%M:%S +0000")
    if email_data["message_id"]:
        msg["In-Reply-To"] = email_data["message_id"]
        msg["References"] = email_data["message_id"]
    msg["X-AI-Generated"] = "Kanasta AI Assistant - Please review before sending"

    body = reply_text + "\n\n" + "-" * 40 + "\nORIGINAL EMAIL:\n" + email_data["body"]
    msg.attach(MIMEText(body, "plain"))

    imap.append(IMAP_DRAFTS_FOLDER, r"\Draft", None, msg.as_bytes())
    print(f"  Draft saved to {IMAP_DRAFTS_FOLDER}: Re: {email_data['subject']}")
    save_pending_feedback(email_data, reply_text)


def send_reply(smtp, email_data, reply_text):
    msg = MIMEMultipart()
    msg["From"] = EMAIL_USER
    msg["To"] = email_data["from"]
    msg["Subject"] = f"Re: {email_data['subject']}"
    if email_data["message_id"]:
        msg["In-Reply-To"] = email_data["message_id"]
        msg["References"] = email_data["message_id"]
    msg.attach(MIMEText(reply_text, "plain"))
    smtp.sendmail(EMAIL_USER, email_data["from"], msg.as_string())
    print(f"  Reply sent to {email_data['from']}")


def load_processed_ids():
    if os.path.exists(PROCESSED_IDS_FILE):
        with open(PROCESSED_IDS_FILE) as f:
            return set(json.load(f))
    return set()

def mark_processed(msg_id):
    ids = load_processed_ids()
    ids.add(msg_id)
    with open(PROCESSED_IDS_FILE, "w") as f:
        json.dump(list(ids), f)

def save_pending_feedback(email_data, ai_draft):
    records = []
    if os.path.exists(PENDING_FEEDBACK_PATH):
        with open(PENDING_FEEDBACK_PATH) as f:
            records = json.load(f)
    if any(r.get("in_reply_to") == email_data["message_id"] for r in records):
        return
    records.append({
        "in_reply_to": email_data["message_id"],
        "subject": email_data["subject"],
        "guest_body": email_data["body"],
        "ai_draft": ai_draft,
        "saved_at": datetime.now().isoformat(),
    })
    with open(PENDING_FEEDBACK_PATH, "w") as f:
        json.dump(records, f, indent=2)


def learn_from_sent():
    if not CHROMA_AVAILABLE:
        print("ChromaDB not available — cannot learn.")
        return

    if not os.path.exists(PENDING_FEEDBACK_PATH):
        print("No pending feedback records found. Run the assistant first to generate drafts.")
        return

    with open(PENDING_FEEDBACK_PATH) as f:
        pending = json.load(f)

    if not pending:
        print("No pending drafts to match against.")
        return

    pending_by_id = {p["in_reply_to"]: p for p in pending if p["in_reply_to"]}
    print(f"Looking for sent replies to {len(pending_by_id)} pending draft(s)...")

    socket.setdefaulttimeout(IMAP_TIMEOUT)
    imap = imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT)
    imap.login(EMAIL_USER, EMAIL_PASS)

    sent_emails = []
    for folder in IMAP_SENT_FOLDERS:
        try:
            res, _ = imap.select(f'"{folder}"', readonly=True)
            if res != "OK":
                continue
            _, nums = imap.search(None, "ALL")
            for num in (nums[0].split() or [])[-200:]:
                try:
                    _, data = imap.fetch(num, "(RFC822)")
                    msg = email.message_from_bytes(data[0][1])
                    in_reply_to = msg.get("In-Reply-To", "").strip()
                    if in_reply_to and in_reply_to in pending_by_id:
                        body = ""
                        if msg.is_multipart():
                            for part in msg.walk():
                                if part.get_content_type() == "text/plain":
                                    body = part.get_payload(decode=True).decode("utf-8", errors="replace")
                                    break
                        else:
                            body = msg.get_payload(decode=True).decode("utf-8", errors="replace")
                        # Strip the original email quote we appended
                        separator = "-" * 40 + "\nORIGINAL EMAIL:"
                        human_reply = body.split(separator)[0].strip()
                        sent_emails.append((in_reply_to, human_reply, msg.get("Date", "")))
                except Exception:
                    continue
        except Exception:
            continue

    imap.logout()

    if not sent_emails:
        print("No matching sent emails found yet — check back after you've sent some replies.")
        return

    client = chromadb.PersistentClient(path=DB_PATH)
    try:
        pairs_col = client.get_collection("email_pairs")
    except Exception:
        pairs_col = client.create_collection("email_pairs")

    existing_ids = set(pairs_col.get()["ids"])
    learned = 0
    remaining = []

    for record in pending:
        mid = record["in_reply_to"]
        match = next((s for s in sent_emails if s[0] == mid), None)
        if not match:
            remaining.append(record)
            continue

        _, human_reply, sent_date = match
        was_edited = human_reply.strip() != record["ai_draft"].strip()
        label = "human-edited" if was_edited else "sent-as-is"

        uid = f"human_{abs(hash(mid))}"
        if uid in existing_ids:
            print(f"  Already learned: {record['subject']}")
            continue

        try:
            embedding = get_embedding(record["guest_body"])
            pairs_col.add(
                ids=[uid],
                embeddings=[embedding],
                documents=[record["guest_body"][:2000]],
                metadatas=[{
                    "reply": human_reply[:1000],
                    "subject": record["subject"],
                    "date": sent_date,
                    "source": label,
                }],
            )
            print(f"  Learned ({label}): {record['subject']}")
            learned += 1
        except Exception as e:
            print(f"  Error storing pair: {e}")
            remaining.append(record)

    with open(PENDING_FEEDBACK_PATH, "w") as f:
        json.dump(remaining, f, indent=2)

    print(f"\nDone. {learned} new pair(s) added to knowledge base ({pairs_col.count()} total).")


def main():
    parser = argparse.ArgumentParser(description="Kanasta AI Email Assistant")
    parser.add_argument("--auto-send", action="store_true", help="Auto-send replies (default: save drafts only)")
    parser.add_argument("--test", action="store_true", help="Test AI with a sample enquiry, no email connection needed")
    parser.add_argument("--learn", action="store_true", help="Scan sent folder for replied drafts and add to knowledge base")
    args = parser.parse_args()

    if args.learn:
        learn_from_sent()
        return

    if args.test:
        print("Running test with sample booking enquiry...\n")
        sample = {
            "from": "test@example.com",
            "subject": "Booking enquiry for January",
            "date": datetime.now().strftime("%a, %d %b %Y %H:%M:%S"),
            "body": "Hi, we are a family of 4 (2 adults, 2 kids aged 8 and 10) looking to stay for 3 nights in mid January. Do you have anything available? We also have a small dog. What are your rates? Thanks, Sarah",
            "message_id": "",
        }
        print(f"Sample email:\n{sample['body']}\n")
        print("Generating AI reply...\n")
        reply = generate_reply(sample)
        print("=" * 60)
        print("AI DRAFT REPLY:")
        print("=" * 60)
        print(reply)
        print("\nSaving to IMAP drafts folder...")
        socket.setdefaulttimeout(IMAP_TIMEOUT)
        imap = imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT)
        imap.login(EMAIL_USER, EMAIL_PASS)
        ensure_drafts_folder(imap)
        save_draft_to_imap(imap, sample, reply)
        imap.logout()
        return

    if not EMAIL_PASS:
        print("ERROR: Set your email password via environment variable:")
        print("  export KANASTA_EMAIL_PASS='your-password'")
        return

    print(f"Connecting to {IMAP_HOST}...")
    socket.setdefaulttimeout(IMAP_TIMEOUT)
    imap = imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT)
    imap.login(EMAIL_USER, EMAIL_PASS)
    print("Connected. Fetching unread emails...")

    emails = fetch_unread_emails(imap)

    if not emails:
        imap.logout()
        print("No unread emails found.")
        return

    print(f"Found {len(emails)} unread email(s).\n")
    ensure_drafts_folder(imap)
    imap.select("INBOX")  # re-select after ensure_drafts_folder changes the active mailbox
    processed_ids = load_processed_ids()

    smtp = None
    if args.auto_send:
        smtp = smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT)
        smtp.login(EMAIL_USER, EMAIL_PASS)

    for i, em in enumerate(emails, 1):
        print(f"[{i}/{len(emails)}] From: {em['from']}")
        print(f"  Subject: {em['subject']}")
        skip, reason = is_newsletter(em)
        if skip:
            print(f"  Skipped — {reason}")
            imap.store(em["num"], '+FLAGS', '\\Seen')
            continue
        if em["message_id"] and em["message_id"] in processed_ids:
            print(f"  Already processed — skipping duplicate")
            imap.store(em["num"], '+FLAGS', '\\Seen')
            continue
        try:
            print("  Generating reply...")
            reply = generate_reply(em)
            save_draft_to_imap(imap, em, reply)
            imap.store(em["num"], '+FLAGS', '\\Seen')
            if em["message_id"]:
                mark_processed(em["message_id"])
                processed_ids.add(em["message_id"])
            if args.auto_send and smtp:
                send_reply(smtp, em, reply)
        except Exception as e:
            print(f"  Error processing email: {e}")

    imap.logout()
    if smtp:
        smtp.quit()

    print(f"\nDone. AI drafts saved to '{IMAP_DRAFTS_FOLDER}' in your mailbox.")


if __name__ == "__main__":
    main()
